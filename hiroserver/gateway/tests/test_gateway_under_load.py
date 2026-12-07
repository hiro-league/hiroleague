"""The gateway under load, on real sockets (Ground B, phase 2: phones keep working).

A real gateway listens on a free port of 127.0.0.1; a real core and real phones sign in to it with Ed25519 keys, as
they do live. What these tests hold depends on the operating system's sockets and timing, so they run in the core's
suite, which the test lab runs on every system:

- connections that come and go by the hundred leave nothing behind, and the core hears each phone's last word right;
- frames up to the size a long voice note needs cross both ways, and one too big closes only its own socket;
- a burst of pairing tries from one machine never holds more than its cap, and every try frees its place however
  it ends;
- a phone removed while connected is cut off, and told why when it comes back.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import random
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import pytest
import websockets
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from hiro_channel_sdk.constants import (
    AUTH_ROLE_DESKTOP,
    AUTH_ROLE_DEVICE,
    GATEWAY_MAX_MESSAGE_BYTES,
    WS_CLOSE_AUTH_FAILED,
    WS_CLOSE_PAIRING_BUSY,
)
from hiro_commons.attestation import create_device_attestation
from hiro_commons.keys import generate_private_key, public_key_to_b64
from hiro_commons.signing import sign_nonce

from hirogateway import relay
from hirogateway.auth import GatewayAuthManager
from hirogateway.constants import MAX_PENDING_PAIRINGS_PER_PLACE

CORE_ID = "server"
# A websocket closed for a frame past its limit (RFC 6455, "message too big").
CLOSE_TOO_BIG = 1009


@pytest.fixture
def core_key(monkeypatch: pytest.MonkeyPatch) -> Ed25519PrivateKey:
    """A fresh gateway state for each test: the relay keeps its book-keeping in the module."""
    key = generate_private_key()
    monkeypatch.setattr(relay, "_auth_manager", GatewayAuthManager(desktop_public_key_b64=public_key_to_b64(key.public_key())))
    monkeypatch.setattr(relay, "_registry", {})
    monkeypatch.setattr(relay, "_device_roles", {})
    monkeypatch.setattr(relay, "_device_names", {})
    monkeypatch.setattr(relay, "_allowed_devices", None)
    monkeypatch.setattr(relay, "_desktop_ws", None)
    monkeypatch.setattr(relay, "_pairing_pending", {})
    monkeypatch.setattr(relay, "_instance_path", None)
    # Each test runs its own event loop: locks made on an earlier one can't be shared.
    monkeypatch.setattr(relay, "_registry_lock", asyncio.Lock())
    monkeypatch.setattr(relay, "_pairing_lock", asyncio.Lock())
    return key


@contextlib.asynccontextmanager
async def _gateway() -> AsyncIterator[str]:
    """The gateway as `hirogate start` serves it, on a free port."""
    async with websockets.serve(relay.handle_connection, "127.0.0.1", 0, max_size=GATEWAY_MAX_MESSAGE_BYTES) as server:
        port = next(iter(server.sockets)).getsockname()[1]
        yield f"ws://127.0.0.1:{port}"


@dataclass
class _Core:
    """The core's connection: it signs in with the core's key and keeps every frame the gateway sends it."""

    ws: websockets.ClientConnection
    frames: list[dict] = field(default_factory=list)
    reader: asyncio.Task | None = None

    def events_of(self, device_id: str) -> list[dict]:
        return [f for f in self.frames if f.get("type", "").startswith("device_") and f.get("device_id") == device_id]

    def messages_from(self, device_id: str) -> list[dict]:
        return [f for f in self.frames if f.get("sender_device_id") == device_id]

    async def read(self) -> None:
        with contextlib.suppress(websockets.ConnectionClosed):
            async for raw in self.ws:
                self.frames.append(json.loads(raw))

    async def send(self, frame: dict) -> None:
        await self.ws.send(json.dumps(frame))

    async def close(self) -> None:
        await self.ws.close()
        if self.reader is not None:
            await self.reader


async def _connect_core(url: str, key: Ed25519PrivateKey) -> _Core:
    ws = await websockets.connect(url, max_size=GATEWAY_MAX_MESSAGE_BYTES)
    challenge = json.loads(await ws.recv())
    await ws.send(json.dumps({
        "type": "auth_response", "auth_mode": AUTH_ROLE_DESKTOP, "device_id": CORE_ID,
        "nonce_signature": sign_nonce(key, challenge["nonce"]),
    }))
    assert json.loads(await ws.recv())["type"] == "auth_ok"
    core = _Core(ws)
    core.reader = asyncio.create_task(core.read())
    return core


@dataclass
class _Phone:
    """A paired phone: its own key, and the pass the core signed for it."""

    device_id: str
    key: Ed25519PrivateKey
    attestation: dict

    @classmethod
    def paired(cls, core_key: Ed25519PrivateKey, device_id: str) -> _Phone:
        key = generate_private_key()
        attestation = create_device_attestation(
            core_key, device_id=device_id, device_public_key_b64=public_key_to_b64(key.public_key()),
        )
        return cls(device_id, key, attestation)

    async def sign_in(self, url: str) -> tuple[websockets.ClientConnection, dict]:
        """Opens a connection and signs in; returns it with the gateway's answer (auth_ok, or auth_failed)."""
        ws = await websockets.connect(url, max_size=GATEWAY_MAX_MESSAGE_BYTES)
        challenge = json.loads(await ws.recv())
        await ws.send(json.dumps({
            "type": "auth_response", "auth_mode": AUTH_ROLE_DEVICE, "device_name": self.device_id,
            "attestation": {"blob": self.attestation["blob"], "desktop_signature": self.attestation["desktop_signature"]},
            "nonce_signature": sign_nonce(self.key, challenge["nonce"]),
        }))
        return ws, json.loads(await ws.recv())


def _message(text: str) -> str:
    return json.dumps({"payload": {
        "version": "0.1", "message_type": "message",
        "routing": {"id": "m-" + text[:8], "channel": "devices", "direction": "inbound"},
        "content": [{"content_type": "text", "body": text}],
    }})


async def _until(check, timeout: float = 5.0) -> None:
    """Waits until ``check()`` holds: the gateway tells the core over a real socket, a moment later."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not check():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("timed out waiting for the gateway")
        await asyncio.sleep(0.01)


def _connected_in_the_cores_eyes(events: list[dict]) -> bool:
    """What the core would believe from the events it got, in order (as `infra_event_handlers` keeps them)."""
    connected = False
    for event in events:
        connected = event["type"] != "device_disconnected"
    return connected


def test_connections_coming_and_going_by_the_hundred_leave_nothing_behind(core_key: Ed25519PrivateKey) -> None:
    """Phones that connect several times at once (tabs, a reconnect before the old socket closed) and drop at random
    leave no connection in the gateway's book, and the core's last word for each phone is that it is gone."""
    phones = [_Phone.paired(core_key, f"phone-{i}") for i in range(30)]
    rng = random.Random(7)  # the same storm on every run and every system

    async def connect_and_drop(phone: _Phone, url: str) -> None:
        await asyncio.sleep(rng.random() / 50)
        ws, answer = await phone.sign_in(url)
        assert answer["type"] == "auth_ok"
        await asyncio.sleep(rng.random() / 50)
        await ws.close()

    async def scenario() -> None:
        async with _gateway() as url:
            core = await _connect_core(url, core_key)
            for _ in range(3):  # three waves: each phone up to four sockets at once, ninety sockets per wave
                await asyncio.gather(*(connect_and_drop(p, url) for p in phones for _ in range(rng.randint(1, 4))))
            await _until(lambda: set(relay._registry) == {CORE_ID})
            await _until(lambda: all(core.events_of(p.device_id) and not _connected_in_the_cores_eyes(core.events_of(p.device_id)) for p in phones))
            await core.close()

    asyncio.run(scenario())

    assert set(relay._device_roles) == set()  # the core's own entry went with its socket


def test_a_phone_that_connects_and_drops_at_once_is_never_left_connected(core_key: Ed25519PrivateKey) -> None:
    """The tightest race: the socket closes while the gateway still tells the core it connected. The core must hear
    "connected" before "disconnected", or the admin shows a phone connected that is gone."""
    phone = _Phone.paired(core_key, "phone-1")

    async def scenario() -> None:
        async with _gateway() as url:
            core = await _connect_core(url, core_key)
            for _ in range(60):
                ws, answer = await phone.sign_in(url)
                assert answer["type"] == "auth_ok"
                await ws.close()
            await _until(lambda: phone.device_id not in relay._registry)
            await _until(lambda: len([e for e in core.events_of(phone.device_id) if e["type"] == "device_disconnected"]) == 60)
            events = core.events_of(phone.device_id)
            await core.close()
        kinds = [e["type"] for e in events]
        # Strictly alternating: every connect is followed by its disconnect, never the other way round.
        assert kinds == ["device_connected", "device_disconnected"] * 60

    asyncio.run(scenario())


def test_a_long_voice_note_crosses_both_ways_and_one_too_big_closes_only_its_socket(core_key: Ed25519PrivateKey) -> None:
    """A 3-minute note and a long spoken reply are a few MB once in base64: they fit. A frame past the limit closes
    the socket that sent it, and the gateway goes on serving everyone else."""
    near_limit = GATEWAY_MAX_MESSAGE_BYTES - 64 * 1024
    big_text = "a" * near_limit
    sender, bystander = _Phone.paired(core_key, "phone-big"), _Phone.paired(core_key, "phone-small")

    async def scenario() -> None:
        async with _gateway() as url:
            core = await _connect_core(url, core_key)
            ws, _ = await sender.sign_in(url)
            other, _ = await bystander.sign_in(url)

            # Phone to core: the frame arrives whole.
            await ws.send(_message(big_text))
            await _until(lambda: core.messages_from(sender.device_id), timeout=20)
            assert core.messages_from(sender.device_id)[0]["payload"]["content"][0]["body"] == big_text

            # Core to phone: a reply of the same size reaches it.
            await core.send({"target_device_id": sender.device_id, "payload": json.loads(_message(big_text))["payload"]})
            received = json.loads(await asyncio.wait_for(ws.recv(), timeout=20))
            assert len(received["payload"]["content"][0]["body"]) == near_limit

            # Past the limit: only that socket closes.
            await ws.send("b" * (GATEWAY_MAX_MESSAGE_BYTES + 1024))
            with pytest.raises(websockets.ConnectionClosed) as closed:
                await asyncio.wait_for(ws.recv(), timeout=20)
            assert closed.value.rcvd is not None and closed.value.rcvd.code == CLOSE_TOO_BIG

            await other.send(_message("still here"))
            await _until(lambda: core.messages_from(bystander.device_id))
            await other.close()
            await core.close()

    asyncio.run(scenario())


def test_a_burst_of_pairing_tries_never_holds_more_than_the_cap(core_key: Ed25519PrivateKey, monkeypatch: pytest.MonkeyPatch) -> None:
    """Twenty-five pairing tries at once from one machine while the core thinks: its cap's worth wait, the rest are
    told to try later; every try that ends (the phone leaves, or the core answers) frees its place, and a later try
    gets in."""
    monkeypatch.setattr(relay, "PAIRING_WAIT_SECONDS", 10)

    async def try_pairing(url: str) -> tuple[websockets.ClientConnection, dict | None, int | None]:
        ws = await websockets.connect(url)
        await ws.recv()  # the challenge
        await ws.send(json.dumps({"type": "pairing_request", "pairing_code": "123456", "device_public_key": "k"}))
        try:
            return ws, json.loads(await asyncio.wait_for(ws.recv(), timeout=5)), None
        except websockets.ConnectionClosed as exc:
            return ws, None, exc.rcvd.code if exc.rcvd else None

    async def scenario() -> None:
        async with _gateway() as url:
            core = await _connect_core(url, core_key)
            tries = await asyncio.gather(*(try_pairing(url) for _ in range(25)))
            waiting = [ws for ws, frame, _ in tries if frame and frame["type"] == "pairing_pending"]
            refused = [code for _, frame, code in tries if frame is None]
            assert len(waiting) == MAX_PENDING_PAIRINGS_PER_PLACE
            assert refused == [WS_CLOSE_PAIRING_BUSY] * (25 - MAX_PENDING_PAIRINGS_PER_PLACE)
            assert len(relay._pairing_pending) == MAX_PENDING_PAIRINGS_PER_PLACE

            # One leaves, the core answers the other: both places come free.
            await asyncio.gather(*(ws.close() for ws in waiting[:1]))
            asked = [f for f in core.frames if f.get("type") == "pairing_request"]
            for request in asked:
                await core.send({"type": "pairing_response", "request_id": request["request_id"], "status": "rejected"})
            await _until(lambda: relay._pairing_pending == {})

            ws, frame, _ = await try_pairing(url)
            assert frame is not None and frame["type"] == "pairing_pending"
            await ws.close()
            await _until(lambda: relay._pairing_pending == {})
            await core.close()

    asyncio.run(scenario())


def test_a_phone_removed_while_connected_is_cut_off_and_told_why_when_it_returns(core_key: Ed25519PrivateKey) -> None:
    phone, kept = _Phone.paired(core_key, "phone-removed"), _Phone.paired(core_key, "phone-kept")

    async def scenario() -> None:
        async with _gateway() as url:
            core = await _connect_core(url, core_key)
            await core.send({"type": "allowed_devices", "device_ids": [phone.device_id, kept.device_id]})
            ws, _ = await phone.sign_in(url)
            other, _ = await kept.sign_in(url)

            await core.send({"type": "allowed_devices", "device_ids": [kept.device_id]})
            told = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
            assert told == {"type": "auth_failed", "reason": "device no longer paired"}
            with pytest.raises(websockets.ConnectionClosed) as closed:
                await asyncio.wait_for(ws.recv(), timeout=5)
            assert closed.value.rcvd is not None and closed.value.rcvd.code == WS_CLOSE_AUTH_FAILED

            again, answer = await phone.sign_in(url)
            assert answer == {"type": "auth_failed", "reason": "device no longer paired"}
            with pytest.raises(websockets.ConnectionClosed):
                await asyncio.wait_for(again.recv(), timeout=5)

            await other.send(_message("unaffected"))
            await _until(lambda: core.messages_from(kept.device_id))
            await other.close()
            await core.close()

    asyncio.run(scenario())


def test_a_core_that_connects_late_hears_of_every_phone_already_on(core_key: Ed25519PrivateKey) -> None:
    """The core restarts while phones stay connected to the gateway: when it signs in again it hears each of them,
    with its connections, as if each connected now."""
    phones = [_Phone.paired(core_key, f"phone-{i}") for i in range(5)]

    async def scenario() -> None:
        async with _gateway() as url:
            sockets = [(await p.sign_in(url))[0] for p in phones]
            sockets.append((await phones[0].sign_in(url))[0])  # a second tab of the first phone
            core = await _connect_core(url, core_key)
            await _until(lambda: all(core.events_of(p.device_id) for p in phones))
            first = core.events_of(phones[0].device_id)
            assert [e["type"] for e in first] == ["device_connected"]
            assert first[0]["connections"] == 2 and first[0]["addresses"] == ["127.0.0.1"]
            for ws in sockets:
                await ws.close()
            await core.close()

    asyncio.run(scenario())
