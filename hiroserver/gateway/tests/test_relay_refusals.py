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
from hirogateway.constants import MAX_PENDING_PAIRINGS


class _Socket:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.closed: tuple[int, str] | None = None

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
    monkeypatch.setattr(relay, "_pairing_pending", {f"r{i}": _Socket() for i in range(MAX_PENDING_PAIRINGS)})
    late = _Socket()

    asyncio.run(relay._forward_pairing_request(late, {"pairing_code": "123456", "device_public_key": "k"}))  # type: ignore[arg-type]

    assert late.closed is not None and late.closed[0] == WS_CLOSE_PAIRING_BUSY
    assert desktop.sent == []  # never reached the core


def test_a_finished_try_frees_its_place(desktop: _Socket) -> None:
    """A try that ends without the core's answer (the device left) no longer counts: one left behind would have held
    a place for good, and enough of them would have stopped pairing."""
    asyncio.run(relay._forward_pairing_request(_Socket(), {"pairing_code": "123456", "device_public_key": "k"}))  # type: ignore[arg-type]

    assert [f["type"] for f in desktop.sent] == ["pairing_request"]
    assert relay._pairing_pending == {}
