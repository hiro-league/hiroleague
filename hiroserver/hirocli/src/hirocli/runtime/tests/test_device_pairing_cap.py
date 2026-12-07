"""A device's pairing code dies after five wrong tries, as an app's does (Row 1 Ground, "The small fixes").

The code is 6 digits and lives 5 minutes; without a cap a program on the network could try every code in that time.
"""

from __future__ import annotations

import asyncio
import base64
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from hiro_commons.constants.domain import MAX_WRONG_PAIRING_CODES
from hirocli.domain.pairing import create_pairing_session, load_pairing_session, save_pairing_session
from hirocli.runtime.device_passes import DevicePasses
from hirocli.runtime.infra_event_handlers import InfraEventHandlers


class _Channel:
    """Stands in for the extension manager: keeps what the core answers the devices channel."""

    def __init__(self) -> None:
        self.answers: list[dict[str, Any]] = []

    async def send_event_to_channel(self, _channel: str, _event: str, data: dict[str, Any]) -> None:
        self.answers.append(data)


def _handlers(workspace: Path) -> tuple[InfraEventHandlers, _Channel]:
    ctx = SimpleNamespace(
        workspace_path=workspace,
        desktop_private_key=Ed25519PrivateKey.generate(),
        config=SimpleNamespace(attestation_expires_days=30),
        device_passes=DevicePasses(workspace, 30),
    )
    handlers = InfraEventHandlers(ctx)  # type: ignore[arg-type]
    channel = _Channel()
    handlers._extensions = channel  # type: ignore[assignment]

    async def no_gateway() -> None:
        return None

    handlers.send_allowed_devices = no_gateway  # type: ignore[method-assign]
    return handlers, channel


def _device_key() -> str:
    raw = Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(raw).decode()


async def _try(handlers: InfraEventHandlers, channel: _Channel, code: str) -> dict[str, Any]:
    await handlers.handle_pairing_request(
        "devices", "pairing_request",
        {"request_id": f"r{len(channel.answers)}", "pairing_code": code, "device_public_key": _device_key()},
    )
    return channel.answers[-1]


def _wrong(code: str) -> str:
    return "0" * len(code) if code != "0" * len(code) else "1" * len(code)


@pytest.mark.asyncio
async def test_the_sixth_try_fails_even_with_the_right_code(tmp_path: Path) -> None:
    session = create_pairing_session()
    save_pairing_session(tmp_path, session)
    handlers, channel = _handlers(tmp_path)

    for _ in range(MAX_WRONG_PAIRING_CODES):
        answer = await _try(handlers, channel, _wrong(session.code))
        assert (answer["status"], answer["reason"]) == ("rejected", "pairing_code_invalid_or_expired")

    assert MAX_WRONG_PAIRING_CODES == 5
    assert load_pairing_session(tmp_path) is None  # the code died
    answer = await _try(handlers, channel, session.code)
    assert (answer["status"], answer["reason"]) == ("rejected", "no_active_pairing_session")


@pytest.mark.asyncio
async def test_fewer_wrong_tries_still_pair_and_a_new_code_starts_afresh(tmp_path: Path) -> None:
    first = create_pairing_session()
    save_pairing_session(tmp_path, first)
    handlers, channel = _handlers(tmp_path)
    for _ in range(MAX_WRONG_PAIRING_CODES - 1):
        await _try(handlers, channel, _wrong(first.code))

    # A new code from the admin: its count starts at zero, so four more wrong tries leave it alive.
    # The count follows the code's creation time, and Windows' clock moves in 15.6 ms steps: made a second later, so
    # a fast run doesn't give both codes the same time (the check failed so under parallel load).
    second = create_pairing_session()
    second = second.model_copy(update={"created_at": first.created_at + timedelta(seconds=1)})
    save_pairing_session(tmp_path, second)
    for _ in range(MAX_WRONG_PAIRING_CODES - 1):
        await _try(handlers, channel, _wrong(second.code))
    assert load_pairing_session(tmp_path) is not None

    answer = await _try(handlers, channel, second.code)
    assert answer["status"] == "approved" and answer["device_id"]
    assert load_pairing_session(tmp_path) is None  # used once


@pytest.mark.asyncio
async def test_too_many_wrong_codes_say_so_in_the_log(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    session = create_pairing_session()
    save_pairing_session(tmp_path, session)
    handlers, channel = _handlers(tmp_path)
    with caplog.at_level("WARNING"):
        for _ in range(MAX_WRONG_PAIRING_CODES):
            await _try(handlers, channel, _wrong(session.code))
    dropped = [r for r in caplog.records if "Too many wrong device pairing codes" in r.getMessage()]
    assert len(dropped) == 1 and dropped[0].levelname == "WARNING"


@pytest.mark.asyncio
async def test_guesses_sent_at_once_get_no_more_than_five(tmp_path: Path) -> None:
    """Each try runs in its own task: before the lock, tries sent at once each saw the code alive and counted from the
    same place, getting far more than five guesses (Ground B phase 2)."""
    session = create_pairing_session()
    save_pairing_session(tmp_path, session)
    handlers, channel = _handlers(tmp_path)
    wrong = _wrong(session.code)

    await asyncio.gather(*(
        handlers.handle_pairing_request(
            "devices", "pairing_request",
            {"request_id": f"burst{i}", "pairing_code": wrong, "device_public_key": _device_key()},
        )
        for i in range(30)
    ))

    reasons = [a["reason"] for a in channel.answers]
    assert reasons.count("pairing_code_invalid_or_expired") == MAX_WRONG_PAIRING_CODES
    assert reasons.count("no_active_pairing_session") == 30 - MAX_WRONG_PAIRING_CODES
    assert load_pairing_session(tmp_path) is None


@pytest.mark.asyncio
async def test_two_right_guesses_at_once_pair_one_device(tmp_path: Path) -> None:
    session = create_pairing_session()
    save_pairing_session(tmp_path, session)
    handlers, channel = _handlers(tmp_path)

    await asyncio.gather(*(
        handlers.handle_pairing_request(
            "devices", "pairing_request",
            {"request_id": f"right{i}", "pairing_code": session.code, "device_public_key": _device_key()},
        )
        for i in range(2)
    ))

    assert sorted(a["status"] for a in channel.answers) == ["approved", "rejected"]


class _Gateway(_Channel):
    """Also keeps which event each frame was, in order."""

    def __init__(self) -> None:
        super().__init__()
        self.events: list[tuple[str, dict[str, Any]]] = []

    async def send_event_to_channel(self, _channel: str, event: str, data: dict[str, Any]) -> None:
        self.events.append((event, data))
        await super().send_event_to_channel(_channel, event, data)


@pytest.mark.asyncio
async def test_a_phone_just_paired_is_on_the_gateways_list_before_its_answer(tmp_path: Path) -> None:
    """The phone signs in with its new pass a moment after the answer: the gateway must already list it. The list
    comes from the passes kept in memory, read again before it is sent."""
    session = create_pairing_session()
    save_pairing_session(tmp_path, session)
    handlers, _ = _handlers(tmp_path)
    del handlers.send_allowed_devices  # the real one this time
    gateway = _Gateway()
    handlers._extensions = gateway  # type: ignore[assignment]
    await handlers._ctx.device_passes.live_ids()  # the copy is read before the phone exists

    await handlers.handle_pairing_request(
        "devices", "pairing_request", {"request_id": "r1", "pairing_code": session.code, "device_public_key": _device_key()},
    )

    kinds = [event for event, _ in gateway.events]
    assert kinds == ["allowed_devices", "pairing_response"]
    phone = gateway.events[1][1]["device_id"]
    assert gateway.events[0][1]["device_ids"] == [phone]


@pytest.mark.asyncio
async def test_the_gateways_events_from_another_channel_are_refused(tmp_path: Path) -> None:
    """Another channel plugin (a community one) can't keep a device's pass alive, show it connected, or try codes."""
    handlers, _ = _handlers(tmp_path)
    seen: list[str] = []
    handlers._ctx.device_passes.seen = seen.append  # type: ignore[method-assign]
    handlers._ctx.device_links = {}  # type: ignore[attr-defined]

    class _Manager:
        def __init__(self) -> None:
            self.routes: dict[str, Any] = {}

        def register_event_handler(self, event: str, handler: Any, _kinds: Any) -> None:
            self.routes[event] = handler

        def name_of(self, extension_id: str) -> str:
            return {"id-devices": "devices", "id-other": "community-chat"}[extension_id]

    manager = _Manager()
    handlers.register_all(manager)  # type: ignore[arg-type]
    handlers._extensions = manager  # type: ignore[assignment]

    await manager.routes["device_connected"]("id-other", "device_connected", {"device_id": "phone-1"})
    assert seen == []
    await manager.routes["device_connected"]("id-devices", "device_connected", {"device_id": "phone-1"})
    assert seen == ["phone-1"]
