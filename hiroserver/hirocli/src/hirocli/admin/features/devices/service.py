"""Device pairing and approved-device operations for the admin API."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hirocli.domain.device_rights import DeviceRefused, check_move, check_remove, pairing_person
from hirocli.domain.pairing import load_approved_devices
from hirocli.domain.people import get_person
from hirocli.domain.talkers import is_owner
from hirocli.domain.workspace import resolve_workspace
from hirocli.tools.device import DeviceAddTool, DeviceAssignTool, DeviceListTool, DeviceRevokeTool

from hirocli.admin.shared.result import Result
from hiro_commons.log import Logger

log = Logger.get("ADMIN.DEVICES")


@dataclass(frozen=True)
class DevicePairingData:
    """Plain data for the pairing dialog (QR + labels)."""

    code: str
    expires_at: str
    gateway_url: str
    qr_payload: str


@dataclass(frozen=True)
class Asker:
    """Who asks, in the admin: their person and whether they are an owner (domain/device_rights.py)."""

    person_id: str
    owner: bool


def phone_is_an_owners(workspace_id: str, device_id: str) -> bool:
    """Whether a paired phone is an owner's. A phone with no person is the owner's (paired before phase 3); an unknown
    phone is nobody's, so the tool says it isn't there."""
    path = Path(resolve_workspace(workspace_id)[0].path)
    device = next((d for d in load_approved_devices(path) if d.device_id == device_id), None)
    if device is None:
        return False
    if not device.person_id:
        return True
    person = get_person(path, device.person_id)
    return person is not None and is_owner(person)


def with_links(device: dict[str, Any], links: dict[str, Any] | None) -> dict[str, Any]:
    """A device's row with its live connections through the gateway (none when it isn't connected). ``elsewhere``
    says its connections come from more than one address: a copy of its key may be in use (Ground B phase 2)."""
    connections = int(links.get("connections") or 0) if links else 0
    addresses = list(links.get("addresses") or []) if links else []
    return {**device, "connections": connections, "addresses": addresses, "elsewhere": len(addresses) > 1}


class DeviceService:
    """Facade over device tools."""

    def list_devices(self, workspace_id: str | None) -> Result[list[dict[str, Any]]]:
        if not workspace_id:
            return Result.failure("No workspace selected.")
        try:
            result = DeviceListTool().execute(workspace=workspace_id)
        except Exception as exc:
            log.warning("⚠️ Devices list failed — HiroAdmin · devices", workspace_id=workspace_id, error=str(exc), exc_info=True)
            return Result.failure(str(exc))
        return Result.success(list(result.devices))

    def assign_device(self, device_id: str, person_id: str, workspace_id: str | None, asker: Asker) -> Result[str]:
        """Say whose a paired device is (Permissions phase 3): only an owner gives a phone to someone else."""
        if not workspace_id:
            return Result.failure("No workspace selected.")
        try:
            check_move(asker.person_id, asker.owner, phone_is_an_owners=phone_is_an_owners(workspace_id, device_id),
                       to_person=person_id)
        except DeviceRefused as exc:
            log.warning(f"⚠️ Devices: moving a phone refused — {exc}", device_id=device_id, asker=asker.person_id)
            return Result.failure(str(exc))
        try:
            done = DeviceAssignTool().execute(device_id=device_id, person_id=person_id, workspace=workspace_id)
        except ValueError as exc:
            # The tool's words for a person: no such device or person
            return Result.failure(str(exc))
        log.info(f"Devices: {done.device_id} is now {done.person_name}'s", device_id=done.device_id, person_id=done.person_id)
        return Result.success(f"It is now {done.person_name}'s device.")

    def generate_pairing_code(
        self, workspace_id: str | None, asker: Asker, person_id: str | None = None
    ) -> Result[DevicePairingData]:
        """A pairing code always names its person: the asker themself, or anyone an owner names (Ground B)."""
        if not workspace_id:
            return Result.failure("No workspace selected.")
        try:
            whose = pairing_person(asker.person_id, asker.owner, person_id)
        except DeviceRefused as exc:
            log.warning(f"⚠️ Devices: pairing code refused — {exc}", asker=asker.person_id, person_id=person_id)
            return Result.failure(str(exc))
        try:
            raw = DeviceAddTool().execute(workspace=workspace_id, person_id=whose)
        except Exception as exc:
            log.warning("⚠️ Device pairing code failed — HiroAdmin · devices", workspace_id=workspace_id, error=str(exc), exc_info=True)
            return Result.failure(str(exc))
        return Result.success(
            DevicePairingData(
                code=raw.code,
                expires_at=raw.expires_at,
                gateway_url=raw.gateway_url or "",
                qr_payload=raw.qr_payload,
            )
        )

    def revoke_device(self, device_id: str, workspace_id: str | None, asker: Asker) -> Result[str]:
        if not workspace_id:
            return Result.failure("No workspace selected.")
        if not device_id:
            return Result.failure("Device ID is required.")
        try:
            check_remove(asker.owner, phone_is_an_owners=phone_is_an_owners(workspace_id, device_id))
        except DeviceRefused as exc:
            log.warning(f"⚠️ Devices: removing a phone refused — {exc}", device_id=device_id, asker=asker.person_id)
            return Result.failure(str(exc))
        try:
            result = DeviceRevokeTool().execute(device_id=device_id, workspace=workspace_id)
        except Exception as exc:
            log.warning(
                "⚠️ Device revoke failed — HiroAdmin · devices",
                device_id=device_id,
                workspace_id=workspace_id,
                error=str(exc),
                exc_info=True,
            )
            return Result.failure(str(exc))
        if not result.removed:
            return Result.failure(f"Device '{device_id}' was not found or already revoked.")
        return Result.success("Device revoked.")
