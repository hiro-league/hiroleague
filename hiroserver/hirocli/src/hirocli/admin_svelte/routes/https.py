"""Https on the house names: Settings → General → Https (the owner's), and Set up this device, which a phone opens by
http before anyone signed in on it (the https design, §8 "What the core answers about https").

Each route runs its tool (tools/https.py) on the hosting server's names service: the front door is the machine's one,
never the workspace the admin is looking at.
"""

from __future__ import annotations

import base64
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from hirocli.domain.https_certificates import DEVICE_FILE_TYPE
from hirocli.tools.https import HttpsCertificateTool, HttpsError, HttpsRemoveTool, HttpsSetTool, HttpsStatusTool

https_router = APIRouter()


class HttpsOut(BaseModel):
    on: bool
    address: str  # the core's at https, on or off
    expires: str | None  # when Hiro's certificate ends (ISO); None: there is none
    fingerprint: str | None  # its SHA-256, as a device shows it
    problem: str  # why https isn't on as asked, or isn't answering, in words; "" = nothing wrong


class DeviceSetupOut(BaseModel):
    on: bool
    address: str  # the core's at https: what "Check this device" opens


class HttpsBody(BaseModel):
    on: bool


async def _run(request: Request, tool: Any, **asked: Any) -> Any:
    tool.attach_runtime(request.app.state.ctx)
    try:
        return await tool.execute_async(**asked)
    except HttpsError as exc:  # its words are for people
        raise HTTPException(503, str(exc)) from exc


@https_router.get("/https")
async def get_https(request: Request) -> HttpsOut:
    return HttpsOut.model_validate((await _run(request, HttpsStatusTool())).__dict__)


@https_router.post("/https")
async def set_https(body: HttpsBody, request: Request) -> HttpsOut:
    """On or off. What stops https from turning on comes back in ``problem``, with ``on`` as it really is."""
    return HttpsOut.model_validate((await _run(request, HttpsSetTool(), on=body.on)).__dict__)


@https_router.delete("/https")
async def remove_https(request: Request) -> HttpsOut:
    return HttpsOut.model_validate((await _run(request, HttpsRemoveTool())).__dict__)


@https_router.get("/set-up-device")
async def device_setup(request: Request, response: Response) -> DeviceSetupOut:
    # "Check this device" asks this at https from the page at http, another origin to a browser, and must read the
    # answer to know Hiro gave it. Any page may: it is what anybody on this network gets, and no sign-in goes with it.
    response.headers["Access-Control-Allow-Origin"] = "*"
    now = await _run(request, HttpsStatusTool())
    return DeviceSetupOut(on=now.on, address=now.address)


@https_router.get("/set-up-device/certificate", response_class=Response)
async def device_certificate(request: Request) -> Response:
    """The file a device downloads and trusts: the certificate alone, no key."""
    file = await _run(request, HttpsCertificateTool())
    if file.certificate is None:
        raise HTTPException(404, "Https is off, so there is no certificate to download.")
    return Response(base64.b64decode(file.certificate), media_type=DEVICE_FILE_TYPE, headers={
        "Content-Disposition": f'attachment; filename="{file.name}"', "Cache-Control": "no-store"})
