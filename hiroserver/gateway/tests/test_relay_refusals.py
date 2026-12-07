"""What the gateway refuses, and how it says so (Ground B, phase 2: phones keep working).

- A phone's pass is renewed by the core while it is used, so the gateway no longer refuses a pass past its signed end
  date: the core's list of paired devices decides.
- A refused phone is told why (``auth_failed``) before its socket closes, so the app stops retrying.
- Pairing tries held open at once are capped: a burst of connections was a burst of guesses.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from hiro_channel_sdk.constants import WS_CLOSE_PAIRING_BUSY
from hiro_commons.attestation import create_device_attestation
from hiro_commons.keys import generate_private_key, public_key_to_b64
from hiro_commons.nonces import generate_nonce
from hiro_commons.signing import sign_nonce

from hirogateway import relay
from hirogateway.auth import GatewayAuthManager
from hirogateway.constants import MAX_PENDING_PAIRINGS, MAX_PENDING_PAIRINGS_PER_PLACE


class _Socket:
    def __init__(self, address: str = "192.168.1.20") -> None:
        self.sent: list[dict] = []
        self.closed: tuple[int, str] | None = None
        self.remote_address = (address, 50000)

    async def send(self, text: str) -> None:
        self.sent.append(json.loads(text))

    async def close(self, code: int = 1000, reason: str = "") -> None:
        self.closed = (code, reason)

    async def wait_closed(self) -> None:
        return None  # the device leaves at once


def test_a_pass_past_its_signed_end_still_signs_in() -> None:
    """The core renews a phone's pass in its own list; the signed date in the phone's copy no longer refuses it."""
    core_key, device_key = generate_private_key(), generate_private_key()
    attestation = create_device_attestation(
        core_key, device_id="phone-1", device_public_key_b64=public_key_to_b64(device_key.public_key()), expires_days=-5,
    )
    nonce = generate_nonce()
    manager = GatewayAuthManager(desktop_public_key_b64=public_key_to_b64(core_key.public_key()))

    result = manager.verify_device_auth(
        nonce_hex=nonce,
        attestation_blob=attestation["blob"],
        desktop_signature_b64=attestation["desktop_signature"],
        nonce_signature_b64=sign_nonce(device_key, nonce),
    )

    assert result.ok and result.device_id == "phone-1"


def test_a_pass_the_core_never_signed_is_still_refused() -> None:
    core_key, other_key, device_key = generate_private_key(), generate_private_key(), generate_private_key()
    attestation = create_device_attestation(
        other_key, device_id="phone-1", device_public_key_b64=public_key_to_b64(device_key.public_key()),
    )
    nonce = generate_nonce()
    manager = GatewayAuthManager(desktop_public_key_b64=public_key_to_b64(core_key.public_key()))

    result = manager.verify_device_auth(
        nonce_hex=nonce,
        attestation_blob=attestation["blob"],
        desktop_signature_b64=attestation["desktop_signature"],
        nonce_signature_b64=sign_nonce(device_key, nonce),
    )

    assert not result.ok


def test_a_refused_device_is_told_why() -> None:
    ws = _Socket()
    asyncio.run(relay._refuse_device(ws, "device no longer paired"))  # type: ignore[arg-type]
    assert ws.sent == [{"type": "auth_failed", "reason": "device no longer paired"}]


@pytest.fixture
def desktop(monkeypatch: pytest.MonkeyPatch) -> _Socket:
    core = _Socket()
    monkeypatch.setattr(relay, "_desktop_ws", core)
    monkeypatch.setattr(relay, "_pairing_pending", {})
    return core


def test_pairing_tries_past_the_cap_are_refused(desktop: _Socket, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tries from many machines stop at the gateway's cap."""
    monkeypatch.setattr(
        relay, "_pairing_pending", {f"r{i}": _Socket(f"192.168.1.{100 + i}") for i in range(MAX_PENDING_PAIRINGS)},
    )
    late = _Socket("192.168.1.99")

    asyncio.run(relay._forward_pairing_request(late, {"pairing_code": "123456", "device_public_key": "k"}))  # type: ignore[arg-type]

    assert late.closed is not None and late.closed[0] == WS_CLOSE_PAIRING_BUSY
    assert desktop.sent == []  # never reached the core


def test_one_machine_holding_tries_open_leaves_room_for_the_others(
    desktop: _Socket, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A machine's tries stop at its own cap; a phone elsewhere still pairs (it reaches the core)."""
    monkeypatch.setattr(
        relay, "_pairing_pending", {f"r{i}": _Socket("192.168.1.66") for i in range(MAX_PENDING_PAIRINGS_PER_PLACE)},
    )
    same_machine, phone = _Socket("192.168.1.66"), _Socket("192.168.1.30")

    asyncio.run(relay._forward_pairing_request(same_machine, {"pairing_code": "123456", "device_public_key": "k"}))  # type: ignore[arg-type]
    asyncio.run(relay._forward_pairing_request(phone, {"pairing_code": "123456", "device_public_key": "k"}))  # type: ignore[arg-type]

    assert same_machine.closed is not None and same_machine.closed[0] == WS_CLOSE_PAIRING_BUSY
    assert phone.closed is None and [f["type"] for f in desktop.sent] == ["pairing_request"]


@pytest.mark.parametrize(("seen", "place"), [
    ("::ffff:192.168.1.20", "192.168.1.20"),
    ("::1", "127.0.0.1"),
    ("127.0.0.1", "127.0.0.1"),
    ("fe80::1%eth0", "fe80::1"),
    ("not-an-address", "not-an-address"),
])
def test_one_machine_is_one_place_however_it_connects(seen: str, place: str) -> None:
    """A phone's IPv4 seen through IPv6, or this computer's two loopbacks, are one place: two would warn of a copy."""
    assert relay._place(seen) == place


def test_a_finished_try_frees_its_place(desktop: _Socket) -> None:
    """A try that ends without the core's answer (the device left) no longer counts: one left behind would have held
    a place for good, and enough of them would have stopped pairing."""
    asyncio.run(relay._forward_pairing_request(_Socket(), {"pairing_code": "123456", "device_public_key": "k"}))  # type: ignore[arg-type]

    assert [f["type"] for f in desktop.sent] == ["pairing_request"]
    assert relay._pairing_pending == {}
