"""RequestHandler — method registry for request/response messages.

Dispatches inbound UnifiedMessages with message_type "request" to registered
method handlers and **returns** the response UnifiedMessage so the caller
(CommunicationManager) can enqueue it. Returning the response — instead of
calling back into the manager via a back-reference — breaks the previous
``Comm ↔ Request`` cycle.

Request content format (content_type "json"):
    {"method": "channels.list", "params": {}}

Response content format (content_type "json"):
    {"status": "ok", "data": {...}}
    {"status": "error", "error": {"code": "method_not_found", "message": "..."}}
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

from hiro_channel_sdk.approvals import OWNER_ONLY
from hiro_channel_sdk.constants import CONTENT_TYPE_JSON
from hiro_channel_sdk.models import UnifiedMessage
from hiro_commons.log import Logger

from ..domain import callers
from ..domain.callers import Caller
from . import app_asks
from .envelope_factory import EnvelopeFactory

if TYPE_CHECKING:
    from .resource_versioning import ResourceVersionStore
    from .server_context import ServerContext

log = Logger.get("REQUEST")

EmitOutbound = Callable[[UnifiedMessage], Awaitable[None]]

# Who sent a request. Each method says which callers may use it, so an extension
# that is signed in can't read chat history just because it is connected.
CALLER_DEVICE = "device"        # the phone app, through a channel (the devices plugin)
CALLER_EXTENSION = "extension"  # an app signed in on the extension socket
CALLER_CHANNEL = "channel"      # a channel plugin's own request (none open to it yet)
DEVICES_ONLY: frozenset[str] = frozenset({CALLER_DEVICE})
EXTENSIONS_ONLY: frozenset[str] = frozenset({CALLER_EXTENSION})
ALL_CALLERS: frozenset[str] = frozenset({CALLER_DEVICE, CALLER_EXTENSION})


# What a device's request needs (Permissions phase 3): a core permission (feature, action) its person's roles hold,
# for their own things or everyone's; ANY_DEVICE for what every paired device of a known person may ask (its problems,
# the core's name). A method that names none answers the owner's devices only.
DeviceRight = tuple[str, str] | None
ANY_DEVICE: DeviceRight = None
__all__ = ["OWNER_ONLY"]  # the SDK's one owner-only right (approvals.OWNER_ONLY), read here by request_methods.py


class RequestRefused(Exception):
    """Raised by a handler to answer with an error the caller can act on.

    ``code`` is a short machine code (e.g. ``invalid_params``, ``whatsapp_not_connected``);
    ``message`` is meant for people.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class RequestContext:
    """Context passed to method handlers."""

    def __init__(
        self,
        ctx: ServerContext,
        msg: UnifiedMessage,
        *,
        resource_versions: ResourceVersionStore | None = None,
        emit_outbound: EmitOutbound | None = None,
    ) -> None:
        self.workspace_path = ctx.workspace_path
        self.msg = msg
        self.server_ctx = ctx
        self.resource_versions = resource_versions
        self.emit_outbound = emit_outbound
        # Who the request is for (Ground B phase 11, domain/callers.py), set before the handler runs: a device's
        # person (handlers answer for this person only), an app on its own, or a person through an app
        self.caller: Caller | None = None

    def own_user(self) -> int | None:
        """The chat user a device's request is scoped to; None for an app's (it reads no conversation)."""
        return self.caller.user_id if self.caller is not None and self.caller.user_id is not None else None


MethodHandler = Callable[[dict[str, Any], RequestContext], Awaitable[dict[str, Any] | None]]


class RequestHandler:
    """Dispatches request messages to registered method handlers.

    Usage::

        handler = RequestHandler(ctx)
        handler.register("channels.list", channels_list_handler)
        # CommunicationManager awaits handler.handle(msg) and enqueues the result.

    Method handlers are async functions::

        async def my_handler(params: dict, ctx: RequestContext) -> dict[str, Any] | None
    """

    def __init__(
        self,
        ctx: ServerContext,
        resource_versions: ResourceVersionStore | None = None,
    ) -> None:
        self._ctx = ctx
        self._resource_versions = resource_versions
        self._methods: dict[str, MethodHandler] = {}
        self._callers: dict[str, frozenset[str]] = {}
        self._device_rights: dict[str, DeviceRight] = {}

    def register(
        self,
        method: str,
        handler: MethodHandler,
        *,
        callers: frozenset[str] = DEVICES_ONLY,
        device_right: DeviceRight = OWNER_ONLY,
    ) -> None:
        """Register an async handler for the given method name, who may call it, and what a device's person needs."""
        self._methods[method] = handler
        self._callers[method] = callers
        self._device_rights[method] = device_right
        log.fineinfo(f"✅ Registered request method: {method}", callers=sorted(callers))

    async def handle(
        self,
        msg: UnifiedMessage,
        *,
        emit_outbound: EmitOutbound,
        caller: str,
    ) -> UnifiedMessage | None:
        """Dispatch a request message and return the response envelope, if any.

        Handlers may emit additional envelopes via ``RequestContext.emit_outbound`` and
        return ``None`` (e.g. ``files.get`` ack + stream + terminal already emitted).
        A method the caller may not use answers ``method_not_found`` (not "forbidden",
        so a caller can't probe which methods exist for others). ``caller`` is the kind that sent it, named by the
        way it came in (no default: Ground B phase 11); the request then runs as one caller (``ctx.caller``, and
        ``domain/callers.py``'s current caller), or is refused.
        """
        method, params = _parse_request(msg)
        log.fineinfo(
            "Handling request",
            msg_id=msg.routing.id,
            request_id=msg.request_id,
            method=method or "<unparseable>",
        )

        if method is None:
            return EnvelopeFactory.response(
                msg,
                status="error",
                payload={"code": "invalid_request", "message": "Cannot parse request body"},
            )

        handler = self._methods.get(method)
        if handler is not None and caller not in self._callers.get(method, DEVICES_ONLY):
            log.warning("Request method not open to this caller", method=method, caller=caller)
            handler = None
        if handler is None:
            log.warning("Unknown request method", method=method)
            return EnvelopeFactory.response(
                msg,
                status="error",
                payload={"code": "method_not_found", "message": f"Unknown method: {method}"},
            )

        try:
            ctx = RequestContext(
                self._ctx,
                msg,
                resource_versions=self._resource_versions,
                emit_outbound=emit_outbound,
            )
            if caller == CALLER_DEVICE:
                ctx.caller = await asyncio.to_thread(
                    device_caller, self._ctx.workspace_path, msg.routing.sender_id or "",
                    self._device_rights.get(method, OWNER_ONLY),
                )
            elif caller == CALLER_EXTENSION:
                # Permissions phase 8: held to what the app is approved for, or to the person its proof names
                ctx.caller = await asyncio.to_thread(
                    app_asks.check, self._ctx.workspace_path, msg.routing.sender_id or "", method, params,
                )
            if ctx.caller is None:  # a kind of caller no method answers: never run as nobody, nor as the owner
                raise RequestRefused("not_allowed", "This request names nobody HiroLeague answers.")
            with callers.acting(ctx.caller):
                result = await handler(params, ctx)
            if result is None:
                return None
            return EnvelopeFactory.response(msg, status="ok", payload=result)
        except app_asks.AppRefused as exc:
            # Said once per app, item and connect: a worker asking every round doesn't fill the problems list
            sender = msg.routing.sender_id or ""
            if app_asks.said_once(sender, exc):
                log.warning(f"⚠️ App ask refused — {method} · {exc.code}", error=exc.message, extension_id=sender)
            else:
                log.debug(f"App ask refused again — {method} · {exc.code}", extension_id=sender)
            return EnvelopeFactory.response(
                msg,
                status="error",
                payload={"code": exc.code, "message": exc.message, "data": exc.data},
            )
        except RequestRefused as exc:
            # An expected "no" (e.g. WhatsApp isn't linked): the caller gets the code
            # and message; logged as a warning, not as a crash with a traceback.
            log.warning(f"⚠️ Request refused — {method} · {exc.code}", error=exc.message)
            return EnvelopeFactory.response(
                msg,
                status="error",
                payload={"code": exc.code, "message": exc.message},
            )
        except Exception as exc:
            log.error(
                "Request handler error",
                method=method,
                error=str(exc),
                exc_info=True,
            )
            return EnvelopeFactory.response(
                msg,
                status="error",
                payload={"code": "internal_error", "message": str(exc)},
            )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_request(msg: UnifiedMessage) -> tuple[str | None, dict[str, Any]]:
    """Extract method and params from the first JSON content item."""
    for item in msg.content:
        if item.content_type == CONTENT_TYPE_JSON:
            try:
                body = json.loads(item.body)
                method = body.get("method")
                params = body.get("params") or {}
                if isinstance(method, str) and isinstance(params, dict):
                    return method, params
            except (json.JSONDecodeError, AttributeError):
                pass
    return None, {}


def gate(system: str, code: str, *, write: bool = True, fakes: bool = False) -> str:
    """Refuse a request for an outside system this place may not reach that way (hiro_commons.switchboard: a test
    environment's AI, voices or WhatsApp off, or fake where the handler has no stand-in), with the method's own
    error code and words that name the system and the place. Else the system's mode: a handler with a stand-in
    (`fakes`) answers from it when the mode is "fake". In live and env0 everything is real."""
    from hiro_commons import switchboard

    try:
        return switchboard.check(system, write=write, fakes=fakes)
    except switchboard.Refused as exc:
        raise RequestRefused(code, str(exc)) from exc


_APP_TITLES: dict[str, str] = {}


async def _app_title(ctx: RequestContext, name: str) -> str:
    """An app's title as its install names it ("CodeHiro"); an app the core didn't install goes by its name."""
    if name not in _APP_TITLES:
        from ..domain.installs import get_install

        try:
            install = await asyncio.to_thread(get_install, ctx.workspace_path, name)
        except Exception:  # noqa: BLE001 — only a label: the app's name serves
            log.debug("An app's title wasn't read — its name serves", app=name, exc_info=True)
            install = None
        _APP_TITLES[name] = install.title if install is not None and install.title else name
    return _APP_TITLES[name]


@asynccontextmanager
async def long_work(ctx: RequestContext, app: str, kind: str, what: str, *, busy: str, name: str | None = None,
                    limit_s: float | None = None) -> AsyncIterator[None]:
    """An app's long ask, signed in as running now for as long as it runs (Ground B, phase 12). While the core stops a
    new one is refused with the method's ``busy`` code, which the kit asks again on; one that belongs to work already
    running (the same story: a turn that asked the app) still passes."""
    from .running_work import Stopping

    work = ctx.server_ctx.running_work
    try:
        work.admit()
    except Stopping as exc:
        log.info(f"⏹️ Refused while stopping — {app} · {what}", app=app)
        raise RequestRefused(busy, str(exc)) from exc
    with work.track(await _app_title(ctx, app), kind, what, name=name, limit_s=limit_s):
        yield


def device_caller(workspace_path: Any, device_id: str, right: DeviceRight) -> Caller:
    """The caller of a device's request: its person, if their roles hold what the method needs; else
    :class:`RequestRefused` (Permissions phase 3, Ground B phase 11). The one check decides (``callers.reach``): the
    owner holds every right, a right for their own things is enough (a device is answered for its own person only),
    and a feature the owner switched off answers nobody. A phone that names nobody is the owner before setup's while
    the family list is empty, and refused once it isn't."""
    from dataclasses import replace

    from ..domain.talkers import device_owner

    person, user_id = device_owner(workspace_path, device_id)
    if user_id is None:
        raise RequestRefused("not_allowed", "This device belongs to nobody in the family list.")
    if person is None:
        setup = callers.before_setup(workspace_path)
        if setup is None:  # the family list came between the two reads: nobody's phone now
            raise RequestRefused("not_allowed", "This device belongs to nobody in the family list.")
        return replace(setup, user_id=user_id)
    caller = callers.of_person(workspace_path, person, user_id=user_id)
    if right is ANY_DEVICE:
        return caller
    feature, action = right
    if not callers.allowed(caller, workspace_path, feature, action):
        if right == OWNER_ONLY:
            raise RequestRefused("not_allowed", "Only the owner's devices can ask this.")
        raise RequestRefused("not_allowed", f"{person.name}'s roles don't include {feature}: {action}.")
    return caller

