"""Device management tools.

Four operations: generate a pairing code (for a person), list approved devices, say whose a device is, revoke one.
Both the CLI (commands/device.py) and the AI agent call these directly.

Ground B phase 11: the rules of whose phone a caller may pair, move or remove (``domain/device_rights.py``) hold here,
on every way in, for the call's caller (``domain/callers.py``): the admin's signed-in person, the owner at this
machine, the owner before setup. A call that names nobody is refused. Removing a phone ends its grant through the one
action (``domain/sign_ins.py``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..domain import callers, sign_ins
from ..domain.config import load_config
from ..domain.device_rights import check_move, check_remove, pairing_person
from ..domain.pairing import (
    create_pairing_session,
    load_approved_devices,
    save_pairing_session,
    set_device_person,
)
from ..domain.people import get_person, list_people
from ..domain.talkers import is_owner
from ..domain.workspace import resolve_workspace
from .base import Tool, ToolParam
from .rights import ToolRight


def _resolve_path(workspace: str | None) -> Path:
    entry, _ = resolve_workspace(workspace)
    return Path(entry.path)


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------


@dataclass
class DeviceAddResult:
    code: str
    expires_at: str
    gateway_url: str = ""

    @property
    def qr_payload(self) -> str:
        """JSON string to embed in the pairing QR code."""
        return json.dumps(
            {"gateway_url": self.gateway_url, "code": self.code, "expires_at": self.expires_at},
            separators=(",", ":"),
        )


@dataclass
class DeviceAssignResult:
    device_id: str
    person_id: str
    person_name: str


def _whose(workspace_path: Path, person_id: str | None) -> str:
    """Whose a device paired now will be (Permissions phase 3, Ground B phase 11): the person named, if the caller may
    pair for them; else the caller's own (the owner at this machine's: the owner; before setup: nobody yet). A fix: a
    call that named nobody paired the phone to the owner."""
    caller = callers.require("Pairing a phone")
    wanted = pairing_person(caller.person_id, caller.owner_grade, person_id)
    if not wanted:
        wanted = callers.person_of(workspace_path, caller, "Pairing a phone")
    if wanted and get_person(workspace_path, wanted) is None:
        raise ValueError(f"Nobody in the family list has the id {wanted}.")
    return wanted


def phone_is_an_owners(workspace_path: Path, device_id: str) -> bool:
    """Whether a paired phone is an owner's. A phone with no person is the owner's (paired before setup); an unknown
    phone is nobody's, so the tool says it isn't there."""
    device = next((d for d in load_approved_devices(workspace_path) if d.device_id == device_id), None)
    if device is None:
        return False
    if not device.person_id:
        return True
    person = get_person(workspace_path, device.person_id)
    return person is not None and is_owner(person)


@dataclass
class DeviceListResult:
    devices: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class DeviceRevokeResult:
    removed: bool
    device_id: str


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


class DeviceAddTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "device_add"
    description = "Generate a short-lived pairing code to onboard a new mobile device"
    params = {
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
        "ttl_seconds": ToolParam(int, "Pairing code lifetime in seconds", required=False),
        "code_length": ToolParam(int, "Pairing code length in digits", required=False),
        "person_id": ToolParam(str, "Whose the device will be (default: the owner)", required=False),
    }

    def execute(
        self,
        workspace: str | None = None,
        ttl_seconds: int | None = None,
        code_length: int | None = None,
        person_id: str | None = None,
    ) -> DeviceAddResult:
        workspace_path = _resolve_path(workspace)
        config = load_config(workspace_path)
        session = create_pairing_session(
            code_length=code_length or config.pairing_code_length,
            ttl_seconds=ttl_seconds or config.pairing_code_ttl_seconds,
            person_id=_whose(workspace_path, person_id),
        )
        save_pairing_session(workspace_path, session)
        return DeviceAddResult(
            code=session.code,
            expires_at=session.expires_at.isoformat().replace("+00:00", "Z"),
            gateway_url=config.gateway_url,
        )


class DeviceListTool(Tool):
    name = "device_list"
    right = ToolRight("devices", "see")
    description = "List all approved paired mobile devices"
    params = {
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, workspace: str | None = None) -> DeviceListResult:
        workspace_path = _resolve_path(workspace)
        devices = load_approved_devices(workspace_path)
        names = {p.person_id: p.name for p in list_people(workspace_path)}
        return DeviceListResult(
            devices=[
                {
                    "device_id": d.device_id,
                    "device_name": d.device_name,
                    "paired_at": d.paired_at.isoformat().replace("+00:00", "Z"),
                    "expires_at": (
                        d.expires_at.isoformat().replace("+00:00", "Z")
                        if d.expires_at
                        else None
                    ),
                    # Permissions phase 3: whose it is, by name too (the Devices page needs no right to People)
                    "person_id": d.person_id,
                    "person_name": names.get(d.person_id, ""),
                    # When it last spoke to the core; its pass was renewed then (Ground B phase 2)
                    "last_seen_at": (
                        d.last_seen_at.isoformat().replace("+00:00", "Z")
                        if d.last_seen_at
                        else None
                    ),
                }
                for d in devices
            ]
        )


class DeviceAssignTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "device_assign"
    description = "Say whose a paired device is: it then shows and writes only that person's conversations"
    params = {
        "device_id": ToolParam(str, "Device ID"),
        "person_id": ToolParam(str, "The person it belongs to"),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, device_id: str, person_id: str, workspace: str | None = None) -> DeviceAssignResult:
        workspace_path = _resolve_path(workspace)
        caller = callers.require("Giving a phone to someone")
        check_move(caller.person_id, caller.owner_grade,
                   phone_is_an_owners=phone_is_an_owners(workspace_path, device_id), to_person=person_id)
        person = get_person(workspace_path, person_id)
        if person is None:
            raise ValueError(f"Nobody in the family list has the id {person_id}.")
        if not set_device_person(workspace_path, device_id, person.person_id):
            raise ValueError(f"No paired device {device_id}.")
        return DeviceAssignResult(device_id=device_id, person_id=person.person_id, person_name=person.name)


class DeviceRevokeTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "device_revoke"
    description = "Revoke a previously approved paired device"
    params = {
        "device_id": ToolParam(str, "Device ID to revoke"),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, device_id: str, workspace: str | None = None) -> DeviceRevokeResult:
        workspace_path = _resolve_path(workspace)
        caller = callers.require("Removing a phone")
        check_remove(caller.owner_grade, phone_is_an_owners=phone_is_an_owners(workspace_path, device_id))
        # Its grant ends through the one action; the gateway hears the list without it and closes it now
        removed = sign_ins.end(workspace_path, device_id=device_id).phones > 0
        return DeviceRevokeResult(removed=removed, device_id=device_id)
