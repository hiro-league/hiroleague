"""The phone app's version at sign-in (Ground B phase 3): the app says its own, the gateway answers with the core's and
the oldest app it talks to, refuses an older app with "update the app", and tells HiroServer which app each device
runs. Before, neither side said a version."""

from __future__ import annotations

import asyncio
import json

import pytest
from hiro_channel_sdk.constants import OLDEST_DEVICE_APP, WS_CLOSE_AUTH_FAILED
from hiro_commons.attestation import create_device_attestation
from hiro_commons.keys import generate_private_key, public_key_to_b64
from hiro_commons.signing import sign_nonce

from hirogateway import __version__, relay
from hirogateway.auth import GatewayAuthManager


class _Phone:
    """A phone's socket: answers the challenge with a signed auth_response, then leaves at once."""

    def __init__(self, device_key, attestation: dict, app_version: str | None) -> None:
        self._key = device_key
        self._attestation = attestation
        self._app_version = app_version
        self.sent: list[dict] = []
        self.closed: tuple[int, str] | None = None
        self.remote_address = ("192.168.1.20", 50000)

    async def send(self, text: str) -> None:
        self.sent.append(json.loads(text))

    async def recv(self) -> str:
        nonce = self.sent[0]["nonce"]
        frame = {"type": "auth_response", "auth_mode": "device", "attestation": self._attestation,
                 "nonce_signature": sign_nonce(self._key, nonce), "device_name": "Phone"}
        if self._app_version is not None:
            frame["app_version"] = self._app_version
        return json.dumps(frame)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        self.closed = (code, reason)

    def __aiter__(self):
        return self

    async def __anext__(self) -> str:
        raise StopAsyncIteration


class _Core:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send(self, text: str) -> None:
        self.sent.append(json.loads(text))


@pytest.fixture
def signed_in(monkeypatch: pytest.MonkeyPatch):
    core_key, device_key = generate_private_key(), generate_private_key()
    attestation = create_device_attestation(
        core_key, device_id="phone-1", device_public_key_b64=public_key_to_b64(device_key.public_key()),
    )
    relay.configure_auth(GatewayAuthManager(desktop_public_key_b64=public_key_to_b64(core_key.public_key())))
    core = _Core()
    for name, value in (("_desktop_ws", core), ("_allowed_devices", None), ("_registry", {}), ("_device_roles", {}),
                        ("_device_names", {}), ("_device_apps", {})):
        monkeypatch.setattr(relay, name, value)

    def phone(app_version: str | None) -> tuple[_Phone, _Core]:
        p = _Phone(device_key, {"blob": attestation["blob"], "desktop_signature": attestation["desktop_signature"]},
                   app_version)
        asyncio.run(relay.handle_connection(p))  # type: ignore[arg-type]
        return p, core

    return phone


def test_an_app_learns_the_cores_version_and_the_core_the_apps(signed_in) -> None:
    phone, core = signed_in("0.1.0+1")

    ok = phone.sent[1]
    assert ok == {"type": "auth_ok", "device_id": "phone-1", "core_version": __version__, "oldest_app": OLDEST_DEVICE_APP}
    connected = next(f for f in core.sent if f["type"] == "device_connected")
    assert connected["app_version"] == "0.1.0+1"


def test_an_app_that_says_no_version_is_the_one_before_versions(signed_in) -> None:
    phone, core = signed_in(None)

    assert phone.sent[1]["type"] == "auth_ok"
    assert next(f for f in core.sent if f["type"] == "device_connected")["app_version"] == "0.1.0"


def test_an_app_older_than_the_oldest_is_told_to_update(signed_in, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(relay, "OLDEST_DEVICE_APP", "0.2.0")

    phone, core = signed_in("0.1.4")

    assert phone.sent[1] == {"type": "auth_failed", "reason": "update the app", "code": "update_app"}
    assert phone.closed == (WS_CLOSE_AUTH_FAILED, "update the app")
    assert core.sent == []  # never connected


def test_a_refusal_with_no_code_still_means_pair_again() -> None:
    phone = _Phone(None, {}, None)
    asyncio.run(relay._refuse_device(phone, "device no longer paired"))  # type: ignore[arg-type]
    assert phone.sent == [{"type": "auth_failed", "reason": "device no longer paired"}]
