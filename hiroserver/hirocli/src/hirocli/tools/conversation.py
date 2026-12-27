"""Conversation channel and message history tools."""

from __future__ import annotations

import asyncio
import base64
import sqlite3
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hiro_channel_sdk.constants import EVENT_TYPE_MESSAGE_EMOJI, MESSAGE_TYPE_EVENT, MESSAGE_TYPE_MESSAGE
from hiro_channel_sdk.models import ContentItem, EventPayload, MessageRouting, UnifiedMessage
from hiro_commons.constants.domain import MANDATORY_CHANNEL_NAME
from hiro_commons.sqlite import busy

from ..domain.blob_store import DEFAULT_CHUNK_SIZE, blob_id_for_bytes, chunk_count_for_size
from ..domain.conversation_channel import (
    clear_channel_messages,
    create_channel,
    delete_channel,
    update_channel,
    wire_chat_channel_id,
    _get_channel_by_id,
    _get_channel_by_name,
    _get_default_channel,
)
from ..domain.message_marks import REPLY_TO_KEY, find
from ..domain.server_info import build_channel_list_entries
from ..domain.workspace import resolve_workspace
from .base import Tool, ToolParam
from .rights import BY_RECORD, THEIRS, Acting, ToolRight


def _resolve_path(workspace: str | None) -> Path:
    entry, _ = resolve_workspace(workspace)
    return Path(entry.path)


def _channel_users(workspace_path: Path, channel_id: int | None) -> list[int]:
    """Whose a conversation is (Permissions phase 4): the chat user it belongs to; none for one that doesn't exist."""
    channel = _get_channel_by_id(workspace_path, int(channel_id)) if channel_id is not None else None
    return [channel.user_id] if channel is not None else []


def _own_only(acting: Acting | None, tool: Tool) -> bool:
    """Whether Hiro's turn reaches only its person's own conversations: a grant for their own things."""
    return acting is not None and tool.right is not None and acting.reach(tool.right) == "own"


def _resolve_channel(
    workspace_path: Path,
    *,
    channel_id: int | None = None,
    channel_name: str | None = None,
    user_id: int | None = None,
) -> dict[str, Any] | None:
    if channel_id is None and channel_name is None:
        raise ValueError("channel_id or channel_name is required")
    if channel_name is not None and user_id is None:
        raise ValueError("user_id is required when resolving a channel by name")

    channel = None
    if channel_id is not None:
        channel = _get_channel_by_id(workspace_path, channel_id)
    elif channel_name is not None:
        channel = _get_channel_by_name(workspace_path, channel_name, user_id=user_id)

    if channel is None:
        channel = _get_default_channel(workspace_path, user_id=user_id)

    return channel.model_dump() if channel else None


@dataclass
class ConversationChannelListResult:
    channels: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ConversationChannelGetResult:
    channel: dict[str, Any] | None = None


@dataclass
class ConversationChannelCreateResult:
    channel: dict[str, Any]


@dataclass
class ConversationChannelUpdateResult:
    channel: dict[str, Any]


@dataclass
class ConversationChannelDeleteResult:
    deleted_channel_id: int


@dataclass
class ConversationChannelClearMessagesResult:
    channel_id: int
    last_deleted: int


@dataclass
class MessageHistoryResult:
    messages: list[dict[str, Any]] = field(default_factory=list)
    channel_id: int = 0


@dataclass
class MessageSendResult:
    """Return value from injecting a synthetic inbound user ``UnifiedMessage``."""

    message_id: str
    channel_id: int


# Sentinel sender_id stamped on synthetic admin/CLI messages. ``routing.channel``
# is the delivery sink (``MANDATORY_CHANNEL_NAME``); ``routing.metadata.origin``
# preserves the source label for downstream filtering.
SYNTHETIC_ADMIN_SENDER_ID = "admin"
SYNTHETIC_ADMIN_ORIGIN = "admin"
# What the sender reads when the core couldn't take their message in (its database was busy past its wait)
_NOT_TAKEN_IN = "Not sent: Hiro couldn't take the message in just now. Try again in a moment."


class MessageSendTool(Tool):
    """Enqueue a person's message via ``InboundPipeline.receive`` (live server only): the owner's, or the admin's
    signed-in person's (Permissions phase 3), into a conversation of their own."""

    runtime = True
    name = "message_send"
    description = (
        "Send a text or audio message into one of the owner's own conversation channels. "
        "Requires the Hiro workspace server to be running (in-process ToolRegistry runtime)."
    )
    params = {
        "channel_id": ToolParam(int, "Conversation channel id"),
        "text": ToolParam(str, "UTF-8 body; use exactly one of text, audio_path, audio_base64", required=False),
        "audio_path": ToolParam(str, "Server-local audio file path (CLI)", required=False),
        "audio_base64": ToolParam(str, "Base64-encoded audio bytes (browser / admin UI)", required=False),
        "audio_mime_type": ToolParam(str, "e.g. audio/webm, audio/m4a (required with audio)", required=False),
        "audio_duration_ms": ToolParam(int, "Recorded duration in ms (required with audio)", required=False),
        "use_knowledge": ToolParam(bool, "Augment the reply with workspace knowledge (default true)", required=False),
        "disable_tools": ToolParam(bool, "Disable agent tools for this turn (default false)", required=False),
        "reply_to": ToolParam(str, "The id of an earlier message of the conversation this one replies to", required=False),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
        "person_id": ToolParam(str, "The person writing: the admin's signed-in person (default: the owner)", required=False),
    }
    # Permissions phase 3: whoever calls it names the writer, so Hiro never gets it. Only the admin names one, in-process
    # (its signed-in person); the control port refuses a writer, so the command line writes as the owner.
    surfaces = frozenset({"cli", "http"})
    writer_param = "person_id"

    def attach_runtime(self, ctx: Any) -> None:
        # Reason: runtime-scoped tools need the server's CommunicationManager; set on register.
        self._runtime = ctx

    def execute(self, **kwargs: Any) -> MessageSendResult:
        raise RuntimeError(
            "message_send is async-only — use POST /invoke on the Hiro server "
            "or ToolRegistry.invoke_async(); offline CLI forwards via HTTP.",
        )

    async def execute_async(
        self,
        channel_id: int,
        workspace: str | None = None,
        *,
        text: str | None = None,
        audio_path: str | None = None,
        audio_base64: str | None = None,
        audio_mime_type: str | None = None,
        audio_duration_ms: int | None = None,
        use_knowledge: bool = True,
        disable_tools: bool = False,
        reply_to: str | None = None,
        person_id: str = "",
    ) -> MessageSendResult:
        """``person_id`` is the writer, handed in by the admin in-process (its signed-in person); "" is the call's
        caller (Ground B phase 11): the owner at this machine writes as the owner, through the control port, which
        refuses a writer; a call that names nobody is refused. Hiro never has this tool, so nobody speaks as someone
        else through it."""
        rt = getattr(self, "_runtime", None)
        if rt is None:
            raise RuntimeError(
                "message_send has no runtime context — register tools with ToolRegistry(runtime=…).",
            )

        # The running server's workspace only: a single Hiro process owns one DB + CommManager pair. Another named in
        # ``workspace`` is refused before this runs, by the control port's check point (port_policy); the admin runs
        # it in-process only for its own workspace.
        resolved_workspace_path = rt.comm_manager.ctx.workspace_path.resolve()

        channel_row = _get_channel_by_id(resolved_workspace_path, channel_id)
        if channel_row is None:
            raise ValueError(f"Conversation channel id {channel_id} not found.")

        text_ok = bool(text and str(text).strip())
        path_ok = bool(audio_path and str(audio_path).strip())
        b64_ok = bool(audio_base64 and str(audio_base64).strip())
        if int(text_ok) + int(path_ok) + int(b64_ok) != 1:
            raise ValueError("Provide exactly one of: text, audio_path, or audio_base64.")

        if path_ok or b64_ok:
            if not audio_mime_type or not str(audio_mime_type).strip():
                raise ValueError("audio_mime_type is required for audio messages.")
            if audio_duration_ms is None or int(audio_duration_ms) < 0:
                raise ValueError("audio_duration_ms is required and must be non-negative for audio messages.")

        if text_ok:
            items = [ContentItem(content_type="text", body=str(text).strip())]
        else:
            if path_ok:
                p = await asyncio.to_thread(lambda: Path(str(audio_path).strip()).expanduser().resolve())
                if not await asyncio.to_thread(p.is_file):
                    raise ValueError(f"Audio file not found: {p}")
                raw = await asyncio.to_thread(p.read_bytes)
            else:
                try:
                    raw = base64.b64decode(str(audio_base64).strip(), validate=False)
                except Exception as exc:
                    raise ValueError("Invalid audio_base64 payload.") from exc
            if not raw:
                raise ValueError("Audio payload is empty.")
            bid = blob_id_for_bytes(raw)
            chunk_size = DEFAULT_CHUNK_SIZE
            chunk_count = chunk_count_for_size(len(raw), chunk_size)
            body_b64 = base64.b64encode(raw).decode("ascii")
            items = [
                ContentItem(
                    content_type="audio",
                    body=body_b64,
                    metadata={
                        "duration_ms": int(audio_duration_ms),
                        "mime_type": str(audio_mime_type).strip(),
                        "blob_id": bid,
                        "size": len(raw),
                        "chunk_size": chunk_size,
                        "chunk_count": chunk_count,
                    },
                ),
            ]

        meta: dict[str, Any] = {
            # The mirror and the agent's reply pass this through untouched to the device app
            "chat_channel_id": wire_chat_channel_id(channel_id),
            # Source label so logs / future filters can tell admin/CLI sends apart
            # from device-originated traffic. Delivery sink is ``routing.channel``.
            "origin": SYNTHETIC_ADMIN_ORIGIN,
        }
        # Default-on per-message toggle: set explicitly only on opt-out so the wire carries the
        # intent; absent metadata is treated as enabled by ``routing_uses_knowledge``.
        if not use_knowledge:
            meta["use_knowledge"] = False
        # Default-off per-message opt-out: set explicitly only when disabling so the wire carries the
        # intent; absent metadata is treated as tools-enabled by ``routing_tools_enabled``.
        if disable_tools:
            meta["disable_tools"] = True
        if reply_to:
            meta[REPLY_TO_KEY] = reply_to  # the core's inbound check puts the message's own words beside it

        msg_id = str(uuid.uuid4())
        envelope = UnifiedMessage(
            message_type=MESSAGE_TYPE_MESSAGE,
            routing=MessageRouting(
                id=msg_id,
                # ``routing.channel`` is read by ``OutboundPipeline`` as the sink
                # name. Use the mandatory devices channel so the ack + agent reply
                # fan out to all paired devices live, just like a real device send.
                channel=MANDATORY_CHANNEL_NAME,
                direction="inbound",
                sender_id=SYNTHETIC_ADMIN_SENDER_ID,
                metadata=meta,
            ),
            content=items,
        )

        # Permissions phase 3: a turn is its writer's, in a conversation of their own. Said here in words; the core's
        # inbound check refuses it again.
        try:
            person_id = await _writer(resolved_workspace_path, envelope, person_id, "Sending a message")
            if reply_to and await asyncio.to_thread(find, resolved_workspace_path, channel_id, reply_to) is None:
                raise ValueError("Not sent: the message it replies to isn't in this chat.")
        except sqlite3.OperationalError as exc:
            if not busy(exc):
                raise
            raise ValueError(_NOT_TAKEN_IN) from exc

        payload = envelope.model_dump(mode="json")
        # The message is saved before receive() returns, so the Admin UI's immediate /messages refresh sees the row.
        if not await rt.comm_manager.receive(payload, person_id=person_id):
            # The core's own check didn't take it in (a database busy past its wait). Before, the sender was told
            # "sent" for a message that was dropped.
            raise ValueError(_NOT_TAKEN_IN)
        return MessageSendResult(message_id=msg_id, channel_id=channel_id)


@dataclass
class MessageReactResult:
    emojis: dict[str, str] = field(default_factory=dict)


class MessageReactTool(Tool):
    """Put a person's emoji on a message of their own conversation (live server only): the owner's, or the admin's
    signed-in person's, held to the same rule as a message of theirs."""

    runtime = True
    name = "message_react"
    description = (
        "Put an emoji on a message in one of the owner's own conversation channels, or take it off. "
        "Requires the Hiro workspace server to be running (in-process ToolRegistry runtime)."
    )
    params = {
        "channel_id": ToolParam(int, "Conversation channel id"),
        "message_id": ToolParam(str, "The message's id, as message_send answered it or message_history lists it"),
        "emoji": ToolParam(str, 'One emoji, which replaces the one there; "" takes it off', required=False),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
        "person_id": ToolParam(str, "Whose emoji it is: the admin's signed-in person (default: the owner)", required=False),
    }
    # As message_send: whoever calls it names the writer, so Hiro never gets it
    surfaces = frozenset({"cli", "http"})
    writer_param = "person_id"

    def attach_runtime(self, ctx: Any) -> None:
        self._runtime = ctx

    def execute(self, **kwargs: Any) -> MessageReactResult:
        raise RuntimeError("message_react is async-only — use POST /invoke on the Hiro server.")

    async def execute_async(self, channel_id: int, message_id: str, emoji: str = "", workspace: str | None = None, *,
                            person_id: str = "") -> MessageReactResult:
        from ..runtime.emojis import persons_emoji  # lazy: tools stay below runtime

        rt = getattr(self, "_runtime", None)
        if rt is None:
            raise RuntimeError("message_react has no runtime context — register tools with ToolRegistry(runtime=…).")
        path = rt.comm_manager.ctx.workspace_path.resolve()
        if await asyncio.to_thread(_get_channel_by_id, path, channel_id) is None:
            raise ValueError(f"Conversation channel id {channel_id} not found.")
        named = UnifiedMessage(message_type=MESSAGE_TYPE_EVENT, event=EventPayload(
            type=EVENT_TYPE_MESSAGE_EMOJI, ref_id=message_id), routing=MessageRouting(
            channel=MANDATORY_CHANNEL_NAME, direction="inbound", sender_id=SYNTHETIC_ADMIN_SENDER_ID,
            metadata={"chat_channel_id": wire_chat_channel_id(channel_id)}))
        try:
            await _writer(path, named, person_id, "Reacting to a message")
            emojis = await persons_emoji(rt.comm_manager.ctx, channel_id, message_id, emoji)
        except sqlite3.OperationalError as exc:
            if not busy(exc):
                raise
            raise ValueError("Not saved: Hiro is busy right now. Try again in a moment.") from exc
        return MessageReactResult(emojis=emojis)


async def _writer(workspace_path: Path, envelope: UnifiedMessage, person_id: str, doing: str) -> str:
    """Who writes ``envelope``, checked in words: the person named, or the call's own caller for none (Ground B phase
    11: never an owner filled in for a call that names nobody). They may talk to Hiro, and the conversation is theirs."""
    from ..domain.callers import NoCaller, person_of, require
    from ..runtime.chat_writer import NotAllowed, conversation_for, writer_of  # lazy: tools stay below runtime

    if not person_id:
        try:
            person_id = person_of(workspace_path, require(doing), doing)
        except NoCaller as exc:
            raise ValueError(f"Not sent: {exc.words}") from exc
    try:
        writer = await asyncio.to_thread(writer_of, workspace_path, envelope, person_id=person_id)
        await asyncio.to_thread(conversation_for, workspace_path, envelope, writer)
    except NotAllowed as exc:
        raise ValueError(f"Not sent: {exc.reason}.") from exc
    return person_id


class ConversationChannelListTool(Tool):
    name = "conversation_channel_list"
    right = ToolRight("conversations", "see", THEIRS)
    description = "List all conversation channels (active conversations) and their metadata"
    params = {
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(
        self,
        workspace: str | None = None,
        *,
        workspace_path: Path | None = None,
        acting: Acting | None = None,
    ) -> ConversationChannelListResult:
        resolved_workspace_path = workspace_path or _resolve_path(workspace)
        channels = build_channel_list_entries(resolved_workspace_path)
        if _own_only(acting, self):
            # Hiro lists a person's own conversations only, unless their right reaches everyone's
            assert acting is not None
            channels = [ch for ch in channels if ch.user_id == acting.user_id]
        return ConversationChannelListResult(
            channels=[ch.model_dump(mode="json") for ch in channels],
        )


class ConversationChannelGetTool(Tool):
    name = "conversation_channel_get"
    right = ToolRight("conversations", "see", THEIRS)
    description = "Get a conversation channel by id or by user-scoped name; falls back to that user's General channel if not found"
    params = {
        "channel_id": ToolParam(int, "Channel integer id", required=False),
        "channel_name": ToolParam(str, "Channel name", required=False),
        "user_id": ToolParam(int, "Owning user id; required when channel_name is provided", required=False),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(
        self,
        channel_id: int | None = None,
        channel_name: str | None = None,
        workspace: str | None = None,
        *,
        workspace_path: Path | None = None,
        user_id: int | None = None,
        acting: Acting | None = None,
    ) -> ConversationChannelGetResult:
        resolved_workspace_path = workspace_path or _resolve_path(workspace)
        own_only = _own_only(acting, self)
        if acting is not None and (own_only or user_id is None):
            # Hiro looks among its person's conversations: theirs is the General it falls back to
            user_id = acting.user_id
        channel = _resolve_channel(
            resolved_workspace_path,
            channel_id=channel_id,
            channel_name=channel_name,
            user_id=user_id,
        )
        if own_only and channel is not None and acting is not None and channel.get("user_id") != acting.user_id:
            channel = None  # another person's conversation answers as a missing one
        return ConversationChannelGetResult(channel=channel)


class ConversationChannelCreateTool(Tool):
    name = "conversation_channel_create"
    right = ToolRight("conversations", "change", THEIRS)
    description = (
        "Create a direct conversation channel for the person you talk to, with the selected character slug"
    )
    params = {
        "channel_name": ToolParam(str, "Channel name"),
        "character_id": ToolParam(str, "Character id (slug) for this conversation"),
        "channel_description": ToolParam(str, "Optional description", required=False),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(
        self,
        channel_name: str,
        character_id: str,
        channel_description: str = "",
        workspace: str | None = None,
        *,
        workspace_path: Path | None = None,
        acting: Acting | None = None,
    ) -> ConversationChannelCreateResult:
        resolved_workspace_path = workspace_path or _resolve_path(workspace)
        if acting is not None:
            user_id = acting.user_id
        else:
            from ..domain.callers import chat_user_of

            # Ground B phase 11: the admin's signed-in person makes their own; the owner at this machine, the owner's
            user_id = chat_user_of(resolved_workspace_path, "Making a conversation")[0]
        channel = create_channel(
            resolved_workspace_path,
            name=channel_name,
            character_id=character_id,
            # Hiro's turn makes it for its person; any other call, for its caller
            user_id=user_id,
            description=(channel_description or "").strip(),
        )
        return ConversationChannelCreateResult(channel=channel.model_dump())


class ConversationChannelUpdateTool(Tool):
    name = "conversation_channel_update"
    right = ToolRight("conversations", "change", BY_RECORD)
    description = (
        "Update an existing conversation channel name, optional description text, "
        "or character slug — type stays direct and it stays its person's"
    )
    params = {
        "channel_id": ToolParam(int, "Channel integer id"),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
        "channel_name": ToolParam(str, "Channel display name", required=False),
        "channel_description": ToolParam(str, "Channel description/subtitle text", required=False),
        "character_id": ToolParam(str, "Character id (slug)", required=False),
    }

    def record_users(self, workspace_path: Path, channel_id: int | None = None, **_: Any) -> list[int]:
        return _channel_users(workspace_path, channel_id)

    def execute(
        self,
        channel_id: int,
        workspace: str | None = None,
        *,
        workspace_path: Path | None = None,
        channel_name: str | None = None,
        channel_description: str | None = None,
        character_id: str | None = None,
    ) -> ConversationChannelUpdateResult:
        if channel_name is None and channel_description is None and character_id is None:
            raise ValueError(
                "At least one of channel_name, channel_description, or character_id must be provided."
            )
        resolved = workspace_path or _resolve_path(workspace)
        channel = update_channel(
            resolved,
            channel_id,
            name=channel_name,
            description=channel_description,
            character_id=character_id,
        )
        return ConversationChannelUpdateResult(channel=channel.model_dump())


class ConversationChannelDeleteTool(Tool):
    name = "conversation_channel_delete"
    right = ToolRight("conversations", "change", BY_RECORD)
    description = "Delete a conversation channel and all messages in it"
    params = {
        "channel_id": ToolParam(int, "Channel integer id"),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def record_users(self, workspace_path: Path, channel_id: int | None = None, **_: Any) -> list[int]:
        return _channel_users(workspace_path, channel_id)

    def execute(
        self,
        channel_id: int,
        workspace: str | None = None,
        *,
        workspace_path: Path | None = None,
    ) -> ConversationChannelDeleteResult:
        resolved = workspace_path or _resolve_path(workspace)
        delete_channel(resolved, channel_id)
        return ConversationChannelDeleteResult(deleted_channel_id=channel_id)


class ConversationChannelClearMessagesTool(Tool):
    name = "conversation_channel_clear_messages"
    right = ToolRight("conversations", "change", BY_RECORD)
    description = (
        "Delete all messages and attachments in a conversation channel (channel row unchanged). "
        "Increments last_deleted on the channel for device sync."
    )
    params = {
        "channel_id": ToolParam(int, "Channel integer id"),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def record_users(self, workspace_path: Path, channel_id: int | None = None, **_: Any) -> list[int]:
        return _channel_users(workspace_path, channel_id)

    def execute(
        self,
        channel_id: int,
        workspace: str | None = None,
        *,
        workspace_path: Path | None = None,
    ) -> ConversationChannelClearMessagesResult:
        resolved = workspace_path or _resolve_path(workspace)
        new_epoch = clear_channel_messages(resolved, channel_id)
        return ConversationChannelClearMessagesResult(
            channel_id=channel_id,
            last_deleted=new_epoch,
        )


class MessageHistoryTool(Tool):
    name = "message_history"
    right = ToolRight("conversations", "see", BY_RECORD)
    description = (
        "Retrieve normalized message history for a conversation channel. "
        "Use all_messages=true for no row limit; otherwise limit defaults to 50. "
        "Pass after_id alongside after for stable pagination across rows that "
        "share the same created_at timestamp."
    )
    params = {
        "channel_id": ToolParam(int, "Channel integer id"),
        "after": ToolParam(str, "ISO 8601 timestamp - return only messages after this time", required=False),
        "after_id": ToolParam(
            str,
            "External message id tiebreaker for rows sharing ``after`` timestamp",
            required=False,
        ),
        "limit": ToolParam(int, "Max messages when all_messages is false (default 50)", required=False),
        "all_messages": ToolParam(
            bool,
            "If true, return every message in the channel (ignores limit)",
            required=False,
        ),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def record_users(self, workspace_path: Path, channel_id: int | None = None, **_: Any) -> list[int]:
        return _channel_users(workspace_path, channel_id)

    def execute(
        self,
        channel_id: int,
        after: str | None = None,
        limit: int = 50,
        all_messages: bool = False,
        workspace: str | None = None,
        *,
        workspace_path: Path | None = None,
        after_id: str | None = None,
    ) -> MessageHistoryResult:
        # ``_sync_history`` is synchronous and meant for asyncio.to_thread, but
        # this tool's callers (CLI, Admin UI) are synchronous too — using the
        # private helper directly here keeps the call chain non-async.
        from ..domain.message_store import _sync_history

        resolved_workspace_path = workspace_path or _resolve_path(workspace)
        eff_limit: int | None = None if all_messages else limit
        messages = _sync_history(
            resolved_workspace_path,
            channel_id,
            after=after,
            after_id=after_id,
            limit=eff_limit,
        )
        return MessageHistoryResult(messages=messages, channel_id=channel_id)
