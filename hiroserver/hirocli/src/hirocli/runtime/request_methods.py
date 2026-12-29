"""Request method handlers — registered with RequestHandler at startup.

Each handler is an async function:
    async def handler(params: dict, ctx: RequestContext) -> dict[str, Any] | None

``None`` means the handler already emitted all outbound envelopes (e.g. ``files.get``).

Handlers delegate to Tools where practical so the same code path serves
CLI, Agent, HTTP, Admin UI, and WebSocket requests.
"""

from __future__ import annotations

import asyncio
from time import perf_counter
from typing import Any, Final

from hiro_channel_sdk.constants import CORE_REPO, METHOD_CORE_INFO
from hiro_commons.log import Logger

from ..domain.blob_store import (
    DEFAULT_CHUNK_SIZE,
    blob_id_for_file,
    chunk_count_for_size,
)
from ..domain.character import resolve_character_photo_file_for_http
from ..domain.files_resolver import resolve_blob_id_with_kind
from ..domain.message_marks import emojis_lately
from ..domain.pairing import revoke_approved_device
from ..tools.character import CharacterListTool
from ..tools.conversation import (
    ConversationChannelClearMessagesTool,
    ConversationChannelListTool,
    MessageHistoryTool,
)
from ..tools.files import FilesHeadTool
from ..tools.policy import PolicyGetTool
from .ai_for_extensions import AI_REQUEST_HANDLERS
from .search_for_extensions import SEARCH_REQUEST_HANDLERS
from .voice_for_extensions import VOICE_REQUEST_HANDLERS
from .sign_in_for_extensions import SIGN_IN_REQUEST_HANDLERS
from .app_pictures import PICTURE_REQUEST_HANDLERS
from .site_names import SITE_NAMES_REQUEST_HANDLERS
from .extensions_for_extensions import EXTENSIONS_REQUEST_HANDLERS
from .asks_between_extensions import ASK_REQUEST_HANDLERS
from .device_problems import DEVICE_PROBLEM_HANDLERS
from .emojis import persons_emoji
from .logs_for_extensions import LOGS_REQUEST_HANDLERS
from .uses_for_extensions import USES_REQUEST_HANDLERS
from .envelope_factory import EnvelopeFactory
from .notify import NOTIFY_REQUEST_HANDLERS
from .people_for_extensions import PEOPLE_REQUEST_HANDLERS
from .problems import of_hiro
from .request_handler import (
    ALL_CALLERS,
    ANY_DEVICE,
    DEVICES_ONLY,
    OWNER_ONLY,
    DeviceRight,
    RequestContext,
    RequestHandler,
    RequestRefused,
)
from .stream_sender import send_file_as_stream
from .whatsapp_for_extensions import WHATSAPP_REQUEST_HANDLERS

log = Logger.get("REQUEST")


# The most messages one messages.history answers: the app asks for 50 a page, and a request with no limit read a
# whole conversation in one go (Ground B phase 2).
HISTORY_PAGE_MAX = 200


def _own_conversation(ctx: RequestContext, channel_id: int) -> None:
    """A device asks only about its person's conversations (Permissions phase 3): another's answers as not found."""
    from ..domain.conversation_channel import _get_channel_by_id

    own = ctx.own_user()
    if own is None:
        return
    channel = _get_channel_by_id(ctx.workspace_path, channel_id)
    if channel is None or channel.user_id != own:
        raise RequestRefused("not_found", f"No conversation {channel_id}.")


async def handle_channels_list(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    del params
    tool = ConversationChannelListTool()
    # In a thread: the database read would hold up the core's loop (Ground B phase 2)
    result = await asyncio.to_thread(tool.execute, workspace_path=ctx.workspace_path)
    own = ctx.own_user()
    # A device lists its person's conversations only, whatever their reach (Permissions phase 3)
    channels = [c for c in result.channels if own is None or c.get("user_id") == own]
    payload: dict[str, Any] = {"channels": channels}
    versions = ctx.resource_versions
    if versions is not None:
        # Tier 2: monotonic counter shared with resource.changed (see ResourceVersionStore).
        payload["resource_sync_version"] = versions.get("channels")
    log.fineinfo(
        "Resource served — request:channels.list",
        count=len(channels),
        version=payload.get("resource_sync_version"),
    )
    return payload


async def handle_channels_clear_messages(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    channel_id = params.get("channel_id")
    if channel_id is None:
        raise ValueError("channel_id is required")
    await asyncio.to_thread(_own_conversation, ctx, int(channel_id))
    started = perf_counter()
    tool = ConversationChannelClearMessagesTool()
    result = await asyncio.to_thread(tool.execute, channel_id=int(channel_id), workspace_path=ctx.workspace_path)
    log.info(
        "⬇️ Mutation — request:channels.clear_messages",
        channel_id=result.channel_id,
        last_deleted=result.last_deleted,
        elapsed_ms=int((perf_counter() - started) * 1000),
    )
    return {"channel_id": result.channel_id, "last_deleted": result.last_deleted}


async def handle_messages_history(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    channel_id = params.get("channel_id")
    if channel_id is None:
        raise ValueError("channel_id is required")
    await asyncio.to_thread(_own_conversation, ctx, int(channel_id))
    started = perf_counter()
    tool = MessageHistoryTool()
    try:
        limit = max(1, min(int(params.get("limit") or 50), HISTORY_PAGE_MAX))
    except (TypeError, ValueError) as exc:
        raise ValueError("limit must be a number") from exc
    # In a thread: the history read would hold up the core's loop (Ground B phase 2)
    result = await asyncio.to_thread(
        tool.execute,
        channel_id=int(channel_id),
        after=params.get("after"),
        after_id=params.get("after_id"),
        limit=limit,
        workspace_path=ctx.workspace_path,
    )
    # Count items whose body is a logical reference (current case: only
    # ``message_attachment:...``) — non-text-but-inline items don't count as
    # attachments, so naming the field after content_type would mislead
    # anyone reading the log.
    attachment_refs = sum(
        1
        for message in result.messages
        for item in message.get("content", [])
        if isinstance(item.get("body"), str)
        and item["body"].startswith("message_attachment:")
    )
    log.info(
        "⬇️ Resource served — request:messages.history",
        channel_id=channel_id,
        count=len(result.messages),
        attachment_refs=attachment_refs,
        elapsed_ms=int((perf_counter() - started) * 1000),
        after=params.get("after"),
        after_id=params.get("after_id"),
    )
    return {"messages": result.messages}


async def handle_messages_react(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    """A person's emoji on a message of their conversation, from their phone ("" takes it off): the message's emojis
    after it, or why not, in words."""
    channel_id, message_id = params.get("channel_id"), params.get("message_id")
    if channel_id is None or not message_id:
        raise ValueError("channel_id and message_id are required")
    await asyncio.to_thread(_own_conversation, ctx, int(channel_id))
    try:
        emojis = await persons_emoji(ctx.server_ctx, int(channel_id), str(message_id), str(params.get("emoji") or ""))
    except ValueError as exc:  # no such message, or not one emoji: words for a person
        raise RequestRefused("invalid", str(exc)) from exc
    return {"emojis": emojis}


async def handle_messages_emojis(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    """The emojis of a conversation's latest messages, for a phone that was away when they changed: history brings new
    messages only."""
    channel_id = params.get("channel_id")
    if channel_id is None:
        raise ValueError("channel_id is required")
    await asyncio.to_thread(_own_conversation, ctx, int(channel_id))
    return {"emojis": await asyncio.to_thread(emojis_lately, ctx.workspace_path, int(channel_id))}


async def handle_policy_get(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    del params
    tool = PolicyGetTool()
    result = await asyncio.to_thread(tool.execute, workspace_path=ctx.workspace_path)
    payload = dict(result.snapshot)
    versions = ctx.resource_versions
    if versions is not None:
        # Tier 2: policy resource clock — distinct from snapshot.schema ``version``.
        payload["resource_sync_version"] = versions.get("policy")
    log.fineinfo(
        "Resource served — request:policy.get",
        version=payload.get("resource_sync_version"),
    )
    return payload


async def handle_problems_list(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    """What is wrong with Hiro now, the warning on the owner's phone (runtime/problems.py). Another person's phone may
    ask too, and is told nothing: a refusal would be a warning in the logs each time it asks."""
    del params
    if ctx.caller is None or not ctx.caller.owner_grade:
        return {"problems": []}
    found = await of_hiro(ctx.server_ctx, with_critical=True)
    return {"problems": [p.model_dump(include={"id", "title", "fix", "since", "tone"}) for p in found]}


async def handle_characters_list(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    del params
    # In a thread: the list and each photo's id read the disk (Ground B phase 2)
    rows_out = await asyncio.to_thread(_characters_with_photos, ctx)
    payload: dict[str, Any] = {"characters": rows_out}
    versions = ctx.resource_versions
    if versions is not None:
        payload["resource_sync_version"] = versions.get("characters")
    log.fineinfo(
        "Resource served — request:characters.list",
        count=len(rows_out),
        version=payload.get("resource_sync_version"),
    )
    return payload


def _characters_with_photos(ctx: RequestContext) -> list[dict[str, Any]]:
    """The characters, each with its photo's ref, blob id and media type (the photo's hash is remembered while the
    file is unchanged, ``blob_store``)."""
    tool = CharacterListTool()
    result = tool.execute(workspace=ctx.server_ctx.workspace_name)
    rows_out: list[dict[str, Any]] = []
    for row in result.characters:
        r = dict(row)
        cid = r.get("id")
        if isinstance(cid, str) and cid.strip():
            r["photo_ref"] = f"character_photo:{cid.strip()}"
            try:
                path, media_type = resolve_character_photo_file_for_http(ctx.workspace_path, cid.strip())
                r["photo_blob_id"] = blob_id_for_file(path)
                r["photo_media_type"] = media_type
            except FileNotFoundError:
                r["photo_blob_id"] = None
                r["photo_media_type"] = None
        rows_out.append(r)
    return rows_out


async def handle_files_head(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    ref = params.get("ref")
    if not isinstance(ref, str) or not ref.strip():
        raise ValueError("ref is required")
    tool = FilesHeadTool()
    requesting_device_id = getattr(
        getattr(ctx.msg, "routing", None),
        "sender_id",
        None,
    )
    try:
        meta = await asyncio.to_thread(
            tool.execute,
            ref=ref.strip(),
            workspace_path=ctx.workspace_path,
            requesting_device_id=requesting_device_id,
        )
    except FileNotFoundError as exc:
        # Another person's file answers as not found, as a missing one (Permissions phase 3)
        raise RequestRefused("not_found", "No such file.") from exc
    # ``kind`` mirrors files.get — same vocabulary so log filters can group both.
    head_kind = ref.strip().split(":", 1)[0].lower() if ":" in ref else "unknown"
    log.info(
        "⬇️ Resource served — request:files.head",
        blob_id=meta.blob_id,
        size=meta.size,
        chunk_count=meta.chunk_count,
        kind=head_kind,
    )
    return {
        "blob_id": meta.blob_id,
        "size": meta.size,
        "media_type": meta.media_type,
        "chunk_size": meta.chunk_size,
        "chunk_count": meta.chunk_count,
    }


def _human_label_for_file(
    kind: str,
    media_type: str,
    detail: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    """Build a short human label + readable extras for a resolved file.

    Used by ``files.get`` (and the parallel ``files.head`` log) so admin/server
    logs can answer "what file is this?" at a glance instead of just showing a
    sha256 blob id.
    """
    if kind == "character_photo":
        cid = detail.get("character_id")
        label = f"character photo · {cid}" if cid else "character photo"
        return label, {"character_id": cid, "media_type": media_type}
    if kind == "message_attachment":
        if media_type.startswith("audio/"):
            what = "message audio"
        elif media_type.startswith("image/"):
            what = "message image"
        elif media_type.startswith("video/"):
            what = "message video"
        else:
            what = f"message attachment ({media_type})"
        msg_eid = detail.get("message_external_id")
        slot = detail.get("slot_index")
        if msg_eid is not None and slot is not None:
            label = f"{what} · msg={msg_eid}#{slot}"
        else:
            label = what
        extras: dict[str, Any] = {
            "media_type": media_type,
            "message_id": msg_eid,
            "slot_index": slot,
        }
        if detail.get("duration_ms") is not None:
            extras["duration_ms"] = detail["duration_ms"]
        if detail.get("filename"):
            extras["filename"] = detail["filename"]
        return label, extras
    return kind or "file", {"media_type": media_type}


async def handle_files_get(params: dict[str, Any], ctx: RequestContext) -> None:
    blob_id_raw = params.get("blob_id")
    if not isinstance(blob_id_raw, str) or not blob_id_raw.strip():
        raise ValueError("blob_id is required")
    blob_id = blob_id_raw.strip()
    emit = ctx.emit_outbound
    if emit is None:
        raise RuntimeError("emit_outbound is required for files.get")

    requesting_device_id = getattr(
        getattr(ctx.msg, "routing", None),
        "sender_id",
        None,
    )
    try:
        # In a thread: it reads the database and may hash photos (Ground B phase 2)
        path, media_type, kind, detail = await asyncio.to_thread(
            resolve_blob_id_with_kind,
            ctx.workspace_path,
            blob_id,
            requesting_device_id=requesting_device_id,
        )
    except FileNotFoundError as exc:
        # Another person's file answers as not found, as a missing one (Permissions phase 3)
        raise RequestRefused("not_found", "No such file.") from exc
    size = (await asyncio.to_thread(path.stat)).st_size
    chunk_count = chunk_count_for_size(size, DEFAULT_CHUNK_SIZE)
    label, label_extras = _human_label_for_file(kind, media_type, detail)
    # Demoted to fineinfo: the stream_sender completion line below carries
    # the same identity plus elapsed_ms — keep one INFO per files.get.
    log.fineinfo(
        f"⬇️ Resource served — request:files.get · {label}",
        blob_id=blob_id,
        size=size,
        chunk_count=chunk_count,
        kind=kind,
        **label_extras,
    )
    ack = EnvelopeFactory.response(
        ctx.msg,
        status="ok",
        payload={
            "session_id": ctx.msg.request_id,
            "chunk_count": chunk_count,
        },
    )
    await emit(ack)
    await send_file_as_stream(
        origin_request=ctx.msg,
        file_path=path,
        blob_id=blob_id,
        emit=emit,
        chunk_size=DEFAULT_CHUNK_SIZE,
        label=label,
        log_extras=label_extras,
    )
    terminal = EnvelopeFactory.response(
        ctx.msg,
        status="ok",
        payload={"blob_id": blob_id, "size": size},
    )
    await emit(terminal)


async def handle_device_unpair(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    """A phone removes its own pairing (the app's Disconnect): the core stops listing it, and the gateway cuts it off.
    Before, Disconnect cleared only the phone's key and the core still listed the phone (Ground B phase 2). Only the
    device that asks is removed: the gateway proved who it is."""
    del params
    device_id = getattr(getattr(ctx.msg, "routing", None), "sender_id", None) or ""
    if not device_id:
        raise RequestRefused("not_found", "No device to remove.")
    removed = await asyncio.to_thread(revoke_approved_device, ctx.workspace_path, device_id)
    if removed:
        log.info("📴 Device removed itself — it disconnected from the core", device_id=device_id)
    return {"removed": removed}


async def handle_core_info(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    """The core's name and version — an extension's first call (Phase 3's test call)."""
    del params
    from ..domain import core_version

    return {
        "name": "HiroLeague",
        **core_version.said(),  # its version and build, and the release in which the kits last changed
        "workspace": ctx.server_ctx.workspace_name,
        # Phase 7b: the admin's web port, so an extension can link to the core's admin (its Edit links).
        "admin_port": ctx.server_ctx.config.admin_port,
        # The core's own repo (CodeHiro keeps a report for it, as for each extension's).
        "repo": CORE_REPO,
    }


# What a device's person needs for each method (Permissions phase 3); a method left out answers the owner's devices
# only. Conversations and their files are the person's own: a grant for their own things is enough.
_SEE_CONVERSATIONS: DeviceRight = ("conversations", "see")
_TALK: DeviceRight = ("assistant", "talk")
DEVICE_RIGHTS: Final[dict[str, DeviceRight]] = {
    "channels.list": _SEE_CONVERSATIONS,
    "messages.history": _SEE_CONVERSATIONS,
    "messages.emojis": _SEE_CONVERSATIONS,
    "messages.react": _TALK,
    "files.head": _SEE_CONVERSATIONS,
    "files.get": _SEE_CONVERSATIONS,
    "channels.clear_messages": ("conversations", "change"),
    "characters.list": _TALK,
    "policy.get": _TALK,
    METHOD_CORE_INFO: ANY_DEVICE,
    "logs.report": ANY_DEVICE,  # the device app's own problems
    "problems.list": ANY_DEVICE,  # answered with what is wrong for the owner only
    "device.unpair": ANY_DEVICE,  # a device removes its own pairing
}

# (method, handler, who may call it). The app's methods stay devices only: a
# signed-in extension doesn't get chat history or files by being connected.
_REGISTERED_HANDLERS: Final[tuple[tuple[str, Any, frozenset[str]], ...]] = (
    ("channels.list", handle_channels_list, DEVICES_ONLY),
    ("channels.clear_messages", handle_channels_clear_messages, DEVICES_ONLY),
    ("characters.list", handle_characters_list, DEVICES_ONLY),
    ("files.head", handle_files_head, DEVICES_ONLY),
    ("files.get", handle_files_get, DEVICES_ONLY),
    ("messages.history", handle_messages_history, DEVICES_ONLY),
    ("messages.emojis", handle_messages_emojis, DEVICES_ONLY),
    ("messages.react", handle_messages_react, DEVICES_ONLY),
    ("policy.get", handle_policy_get, DEVICES_ONLY),
    ("problems.list", handle_problems_list, DEVICES_ONLY),
    ("device.unpair", handle_device_unpair, DEVICES_ONLY),
    (METHOD_CORE_INFO, handle_core_info, ALL_CALLERS),
    # Phase 4: an extension's WhatsApp messages go out through the core (extensions only).
    *WHATSAPP_REQUEST_HANDLERS,
    # Phase 5: an extension asks Hiro to tell people something (extensions only).
    *NOTIFY_REQUEST_HANDLERS,
    # Phase 6: the family list lives in the core; extensions read and change it (extensions only).
    *PEOPLE_REQUEST_HANDLERS,
    # Phase 7a: extensions ask the core's AI on its AI profiles (extensions only).
    *AI_REQUEST_HANDLERS,
    *VOICE_REQUEST_HANDLERS,  # Phase 7b: voice.speak / voice.profiles
    *SEARCH_REQUEST_HANDLERS,  # ai.embed / ai.rerank / memory.settings
    *USES_REQUEST_HANDLERS,  # Phase 7b: ai.uses.set / voice.uses.set (an extension picks its own uses' profiles)
    *PICTURE_REQUEST_HANDLERS,  # sites.picture: an app's own picture, for the grid in another app
    *SIGN_IN_REQUEST_HANDLERS,  # Phase 8: auth.code (an extension redeems the one-time sign-in code)
    *SITE_NAMES_REQUEST_HANDLERS,  # sites.claim: an app's LAN name, set up by the core
    *EXTENSIONS_REQUEST_HANDLERS,  # extensions.list: every paired extension and its repo (CodeHiro)
    *ASK_REQUEST_HANDLERS,  # Phase 9b: extensions.ask (one extension asks another, through the core)
    *LOGS_REQUEST_HANDLERS,  # logs.send: an app's log lines into the core's log store (the logging plan, phase 5)
    *DEVICE_PROBLEM_HANDLERS,  # logs.report: the device app's problems into the log store (the logging plan, phase 8)
)

REGISTERED_REQUEST_METHOD_NAMES: frozenset[str] = frozenset(
    name for name, _, _ in _REGISTERED_HANDLERS
)


def register_request_methods(handler: RequestHandler) -> None:
    """Register all data-plane request methods."""
    for name, fn, callers in _REGISTERED_HANDLERS:
        handler.register(name, fn, callers=callers, device_right=DEVICE_RIGHTS.get(name, OWNER_ONLY))
    log.info("✅ Registered all request methods")

