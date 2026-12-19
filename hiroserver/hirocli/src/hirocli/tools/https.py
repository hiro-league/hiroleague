"""Https on the house names, for the owner: its state, on, off, remove, and the file a device downloads (``hiro https``,
Settings → General → Https, Set up this device).

Each change waits for the names service's answer (runtime/site_names.py), which drives the front door: so it needs the
running core, and the answer says whether it worked, and why not in words.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..domain.https_certificates import DEVICE_FILE, HttpsCertificateError
from .base import Tool, ToolParam

_WORKSPACE = ToolParam(str, "Workspace name (default: registry default)", required=False)


class HttpsError(ValueError):
    """Https can't be read or changed as asked; the message is for people."""


@dataclass
class HttpsResult:
    on: bool
    address: str  # the core's at https, on or off
    expires: str | None = None  # when Hiro's certificate ends (ISO); None: there is none
    fingerprint: str | None = None  # its SHA-256, as a device shows it
    problem: str = ""  # why https isn't on as asked, or isn't answering, in words


@dataclass
class HttpsCertificateResult:
    name: str
    certificate: str | None = None  # base64; None while https is off: there is nothing to set up then


class _HttpsTool(Tool):
    """A tool of the running core's names service."""

    runtime = True

    def attach_runtime(self, ctx: Any) -> None:
        # Reason: the names service drives the front door from the running server.
        self._runtime = ctx

    def execute(self, **_kwargs: Any) -> Any:
        raise HttpsError("Hiro isn't running: start it (hiro start), then try again.")

    def _names(self) -> Any:
        rt = getattr(self, "_runtime", None)
        # What the server attaches holds it as comm_manager.ctx; an admin route hands the server itself
        server = getattr(getattr(rt, "comm_manager", None), "ctx", rt)
        names = getattr(server, "site_names", None)
        if names is None:
            raise HttpsError("Hiro is still starting: try again in a moment.")
        return names


def _result(now: Any) -> HttpsResult:
    return HttpsResult(on=now.on, address=now.address, expires=now.expires, fingerprint=now.fingerprint,
                       problem=now.problem)


class HttpsStatusTool(_HttpsTool):
    name = "https_status"
    description = "Say whether the names this machine serves open at https, the address, and Hiro's certificate"
    params = {"workspace": _WORKSPACE}

    def execute(self, workspace: str | None = None) -> HttpsResult:
        return super().execute()

    async def execute_async(self, workspace: str | None = None) -> HttpsResult:
        return _result(await self._names().https_now())


class HttpsSetTool(_HttpsTool):
    name = "https_set"
    description = (
        "Turn https on or off for every name this machine serves; on makes Hiro's certificate when there is none, off "
        "keeps it and sends https links on to http. Http always goes on"
    )
    params = {"on": ToolParam(bool, "True to turn https on, False to turn it off"), "workspace": _WORKSPACE}

    def execute(self, on: bool, workspace: str | None = None) -> HttpsResult:
        return super().execute()

    async def execute_async(self, on: bool, workspace: str | None = None) -> HttpsResult:
        return _result(await self._names().set_https(bool(on)))


class HttpsRemoveTool(_HttpsTool):
    name = "https_remove"
    description = "Close https and delete Hiro's certificate: every device must be set up again to use https later"
    params = {"workspace": _WORKSPACE}

    def execute(self, workspace: str | None = None) -> HttpsResult:
        return super().execute()

    async def execute_async(self, workspace: str | None = None) -> HttpsResult:
        return _result(await self._names().remove_https())


class HttpsCertificateTool(_HttpsTool):
    surfaces = frozenset({"http"})
    name = "https_certificate"
    description = "The certificate file a device downloads to trust this machine's https names (while https is on)"
    params = {"workspace": _WORKSPACE}

    def execute(self, workspace: str | None = None) -> HttpsCertificateResult:
        return super().execute()

    async def execute_async(self, workspace: str | None = None) -> HttpsCertificateResult:
        import base64

        try:
            data = await self._names().device_certificate()
        except HttpsCertificateError as exc:
            raise HttpsError(str(exc)) from exc
        return HttpsCertificateResult(name=DEVICE_FILE,
                                      certificate=base64.b64encode(data).decode("ascii") if data else None)
