"""Conversation channels and message history operations for the admin API."""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import sqlite3
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Any

from hiro_commons.log import Logger
from hiro_commons.sqlite import opened

from hirocli.admin.shared.result import Result
from hirocli.domain.conversation_channel import (
    min_channel_id,
    notify_conversation_channel_changed,
)
from hirocli.domain.conversation_channel_photo import (
    read_channel_thumbnail_bytes,
    write_channel_thumbnail_from_file,
)
from hirocli.domain.data_store import chat_user_of, data_db_path, ensure_data_db
from hirocli.domain.files_resolver import resolve_ref
from hirocli.domain.message_attachments import attachment_ref
from hirocli.domain.message_store import (
    _attachment_row_to_dict,
    _history_row,
    _row_to_dict,
    _sync_history,
)
from hirocli.domain.people import list_people
from hirocli.domain.people_photos import photo_version
from hirocli.domain.talkers import chat_user_people, owner_person
from hirocli.domain.workspace import resolve_workspace
from hirocli.domain.workspace_server_client import CoreRefusal, CoreUnreachable, post_invoke_sync
from hirocli.services.skills.marks import with_marks
from hirocli.tools.conversation import (
    ConversationChannelClearMessagesTool,
    ConversationChannelCreateTool,
    ConversationChannelDeleteTool,
    ConversationChannelListTool,
    ConversationChannelUpdateTool,
)

if TYPE_CHECKING:
    from hirocli.runtime.server_context import ServerContext

_MAX_INLINE_PHOTO_BYTES = 2_000_000
_MAX_MESSAGE_PK_RESYNC = 16
# A chat send waits for the message to be taken in (as the control port's call did)
_SEND_TIMEOUT_S = 120.0

_ONLY_THE_OWNER = "Only the owner can chat in another workspace from this admin."

_log = Logger.get("ADMIN.CHANNELS")


def _in_process(server: ServerContext, name: str, params: dict[str, Any]) -> dict[str, Any]:
    """Run a chat tool on the core's loop from the admin's worker thread, as the admin's signed-in person: the
    core's own tool, no round trip through its control port (whose check point refuses a named writer)."""
    tool = server.tool_registry.get(name)  # type: ignore[union-attr]  # checked by the caller
    future = asyncio.run_coroutine_threadsafe(tool.execute_async(**params), server.loop)  # type: ignore[attr-defined]
    try:
        result = future.result(timeout=_SEND_TIMEOUT_S)
    except TimeoutError:
        future.cancel()
        raise
    return dataclasses.asdict(result)


def _is_here(server: ServerContext | None, workspace_path: Path) -> bool:
    """Whether a workspace is the running core's own."""
    return (server is not None and server.tool_registry is not None
            and workspace_path.resolve() == server.workspace_path.resolve())


def _external_message_id_in_channel(
    workspace_path: Path,
    channel_id: int,
    external_message_id: str,
) -> bool:
    """True when ``external_id`` belongs to ``channel_id`` (admin media authz)."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        row = conn.execute(
            """
            SELECT 1 FROM messages
            WHERE external_id = ? AND channel_id = ?
            LIMIT 1
            """,
            (external_message_id, channel_id),
        ).fetchone()
    return row is not None


def _inline_image_data_url(thumb: bytes) -> str:
    if (
        len(thumb) >= 12
        and thumb.startswith(b"RIFF")
        and thumb[8:12] == b"WEBP"
    ):
        mime = "image/webp"
    else:
        mime = "image/png"
    return f"data:{mime};base64,{base64.b64encode(thumb).decode()}"


def _sync_history_by_pks(
    workspace_path: Path,
    channel_id: int,
    message_pks: list[int],
) -> list[dict[str, Any]]:
    """Hydrate selected message PKs in the normalized history contract."""
    if len(message_pks) > _MAX_MESSAGE_PK_RESYNC:
        raise ValueError(
            f"message_pk resync is limited to {_MAX_MESSAGE_PK_RESYNC} ids."
        )
    unique_pks = sorted({int(pk) for pk in message_pks if int(pk) > 0})
    if not unique_pks:
        return []

    ensure_data_db(workspace_path)
    placeholders = ",".join("?" for _ in unique_pks)
    with opened(str(data_db_path(workspace_path))) as conn:
        conn.row_factory = sqlite3.Row
        message_rows = conn.execute(
            f"""
            SELECT *
            FROM messages
            WHERE channel_id = ? AND id IN ({placeholders})
            ORDER BY created_at ASC, external_id ASC
            """,
            (channel_id, *unique_pks),
        ).fetchall()
        if not message_rows:
            return []

        found_pks = [int(row["id"]) for row in message_rows]
        attachment_placeholders = ",".join("?" for _ in found_pks)
        attachment_rows = conn.execute(
            f"""
            SELECT *
            FROM message_attachments
            WHERE message_pk IN ({attachment_placeholders})
            ORDER BY message_pk ASC, slot_index ASC
            """,
            found_pks,
        ).fetchall()

    attachments_by_message: dict[int, list[dict[str, Any]]] = {
        pk: [] for pk in found_pks
    }
    for row in attachment_rows:
        attachment = _attachment_row_to_dict(row)
        attachments_by_message.setdefault(int(attachment["message_pk"]), []).append(
            attachment
        )

    return [
        _history_row(_row_to_dict(row), attachments_by_message.get(int(row["id"]), []))
        for row in message_rows
    ]


class ChatChannelsService:
    """Facade over conversation tools with explicit workspace id."""

    def _workspace_path(self, workspace_id: str | None) -> Path | None:
        if not workspace_id:
            return None
        entry, _ = resolve_workspace(workspace_id)
        return Path(entry.path)

    def list_channels(self, workspace_id: str | None, *, person_id: str = "") -> Result[list[dict[str, Any]]]:
        """Everyone's chats, the last used first; ``mine`` marks those of ``person_id``, the signed-in person ("" with
        no family list yet: the owner)."""
        if not workspace_id:
            return Result.failure("No workspace selected.")
        try:
            out = ConversationChannelListTool().execute(workspace=workspace_id)
            wp = self._workspace_path(workspace_id)
            if wp is None:
                return Result.failure("Workspace path could not be resolved.")
            anchor = min_channel_id(wp)
            # Each person's own chat is named General: the list says whose each one is
            whose = chat_user_people(wp, (int(row["user_id"]) for row in out.channels))
            owner = owner_person(list_people(wp))
            me = chat_user_of(wp, person_id, owner=owner is not None and owner.person_id == person_id)
            rows: list[dict[str, Any]] = []
            for row in list(out.channels):
                d = dict(row)
                person = whose.get(int(d["user_id"]))
                d["person_id"] = person.person_id if person else ""
                d["person_name"] = person.name if person else ""
                d["person_photo"] = photo_version(wp, person.person_id) if person else ""
                d["mine"] = int(d["user_id"]) == me
                cid = int(d["id"])
                d["is_lowest_id_channel"] = anchor is not None and cid == anchor
                thumb = read_channel_thumbnail_bytes(wp, cid)
                url = None
                if thumb is not None and len(thumb) <= _MAX_INLINE_PHOTO_BYTES:
                    url = _inline_image_data_url(thumb)
                d["photo_data_url"] = url
                rows.append(d)
            return Result.success(rows)
        except Exception as exc:
            _log.warning(
                "⚠️ Conversation channels list failed — HiroAdmin · conversation_channel",
                workspace_id=workspace_id,
                error=str(exc),
                exc_info=True,
            )
            return Result.failure(str(exc))

    def create_channel(
        self,
        workspace_id: str | None,
        *,
        name: str,
        character_id: str,
        description: str = "",
    ) -> Result[dict[str, Any]]:
        if not workspace_id:
            return Result.failure("No workspace selected.")
        if not name.strip():
            return Result.failure("Name is required.")
        try:
            out = ConversationChannelCreateTool().execute(
                channel_name=name.strip(),
                character_id=character_id.strip(),
                channel_description=(description or "").strip(),
                workspace=workspace_id,
            )
        except Exception as exc:
            _log.warning(
                "⚠️ Conversation channel create failed — HiroAdmin · conversation_channel",
                workspace_id=workspace_id,
                error=str(exc),
                exc_info=True,
            )
            return Result.failure(str(exc))
        return Result.success(out.channel)

    def update_channel(
        self,
        workspace_id: str | None,
        channel_id: int,
        *,
        name: str | None = None,
        description: str | None = None,
        character_id: str | None = None,
    ) -> Result[dict[str, Any]]:
        if not workspace_id:
            return Result.failure("No workspace selected.")
        try:
            out = ConversationChannelUpdateTool().execute(
                channel_id,
                workspace=workspace_id,
                channel_name=name,
                channel_description=description,
                character_id=character_id,
            )
        except Exception as exc:
            _log.warning(
                "⚠️ Conversation channel update failed — HiroAdmin · conversation_channel",
                channel_id=channel_id,
                workspace_id=workspace_id,
                error=str(exc),
                exc_info=True,
            )
            return Result.failure(str(exc))
        return Result.success(out.channel)

    def delete_channel(self, workspace_id: str | None, channel_id: int) -> Result[int]:
        if not workspace_id:
            return Result.failure("No workspace selected.")
        try:
            ConversationChannelDeleteTool().execute(channel_id, workspace=workspace_id)
        except Exception as exc:
            _log.warning(
                "⚠️ Conversation channel delete failed — HiroAdmin · conversation_channel",
                channel_id=channel_id,
                workspace_id=workspace_id,
                error=str(exc),
                exc_info=True,
            )
            return Result.failure(str(exc))
        return Result.success(channel_id)

    def clear_messages(self, workspace_id: str | None, channel_id: int) -> Result[dict[str, Any]]:
        """Bulk-delete all messages in the channel (channel row unchanged; bumps ``last_deleted``)."""
        if not workspace_id:
            return Result.failure("No workspace selected.")
        started = perf_counter()
        try:
            out = ConversationChannelClearMessagesTool().execute(
                channel_id, workspace=workspace_id
            )
        except Exception as exc:
            _log.warning(
                "⚠️ Messages clear failed — HiroAdmin · conversation_channel",
                channel_id=channel_id,
                workspace_id=workspace_id,
                error=str(exc),
                exc_info=True,
            )
            return Result.failure(str(exc))
        # Admin HTTP bypasses ``RequestHandler`` — no ``request:channels.clear_messages`` line unless we log here.
        _log.info(
            "✅ Messages cleared — HiroAdmin · conversation_channel",
            channel_id=out.channel_id,
            last_deleted=out.last_deleted,
            workspace_id=workspace_id,
            elapsed_ms=int((perf_counter() - started) * 1000),
        )
        return Result.success(
            {"channel_id": out.channel_id, "last_deleted": out.last_deleted}
        )

    def upload_channel_photo(
        self,
        workspace_id: str | None,
        channel_id: int,
        tmp_image_path: str,
    ) -> Result[None]:
        if not workspace_id:
            return Result.failure("No workspace selected.")
        wp = self._workspace_path(workspace_id)
        if wp is None:
            return Result.failure("Workspace path could not be resolved.")
        path = Path(tmp_image_path).expanduser().resolve()
        try:
            write_channel_thumbnail_from_file(wp, channel_id, path)
        except Exception as exc:
            _log.warning(
                "⚠️ Conversation channel photo upload failed — HiroAdmin · conversation_channel",
                channel_id=channel_id,
                workspace_id=workspace_id,
                error=str(exc),
                exc_info=True,
            )
            return Result.failure(str(exc))
        notify_conversation_channel_changed(wp, channel_id)
        return Result.success(None)

    def list_messages_all(
        self,
        workspace_id: str | None,
        channel_id: int,
        *,
        after: str | None = None,
        after_id: str | None = None,
        limit: int | None = None,
        message_pks: list[int] | None = None,
    ) -> Result[list[dict[str, Any]]]:
        if not workspace_id:
            return Result.failure("No workspace selected.")
        try:
            wp = self._workspace_path(workspace_id)
            if wp is None:
                return Result.failure("Workspace path could not be resolved.")
            # Same normalized ``content[]`` as ``messages.history`` (+ ``message_pk``), not raw ``messages`` rows.
            if message_pks is not None:
                messages = _sync_history_by_pks(wp, channel_id, message_pks)
            else:
                messages = _sync_history(
                    wp,
                    channel_id,
                    after=after,
                    after_id=after_id,
                    limit=limit,
                )
            # What Hiro did with its skills in each: taken up, left, or gone quiet with the conversation
            messages = with_marks(wp, messages)
        except Exception as exc:
            _log.warning(
                "⚠️ Conversation messages list failed — HiroAdmin · conversation_channel",
                workspace_id=workspace_id,
                error=str(exc),
                exc_info=True,
            )
            return Result.failure(str(exc))
        return Result.success(messages)

    def send_chat_message(
        self,
        workspace_id: str | None,
        channel_id: int,
        *,
        text: str | None = None,
        audio_base64: str | None = None,
        audio_mime_type: str | None = None,
        audio_duration_ms: int | None = None,
        use_knowledge: bool = True,
        disable_tools: bool = False,
        reply_to: str | None = None,
        person_id: str = "",
        owner: bool = False,
        server: ServerContext | None = None,
    ) -> Result[dict[str, Any]]:
        """Deliver a synthetic user message through the workspace server's ``InboundPipeline``, written by
        ``person_id`` (the admin's signed-in person; "" = the owner).

        In the admin's own workspace the core runs ``message_send`` in-process (``server``), as that person. Another
        workspace's core is reached through its control port with its token, where a message is written as that
        workspace's owner: so only the owner (``owner``) chats there."""
        if not workspace_id:
            return Result.failure("No workspace selected.")

        wp = self._workspace_path(workspace_id)
        if wp is None:
            return Result.failure("Workspace path could not be resolved.")
        here = _is_here(server, wp)
        if not here and not owner:
            return Result.failure(_ONLY_THE_OWNER)

        text_ok = bool(text and str(text).strip())
        b64_ok = bool(audio_base64 and str(audio_base64).strip())
        if int(text_ok) + int(b64_ok) != 1:
            return Result.failure("Provide exactly one of text or audio_base64.")
        params: dict[str, Any] = {
            "channel_id": channel_id,
            "use_knowledge": use_knowledge,
            "disable_tools": disable_tools,
            "workspace": workspace_id,
        }
        if here:
            params["person_id"] = person_id
        if reply_to:
            params["reply_to"] = reply_to
        if text_ok:
            params["text"] = str(text).strip()
        else:
            if audio_mime_type is None or not str(audio_mime_type).strip():
                return Result.failure("audio_mime_type is required with audio.")
            if audio_duration_ms is None or int(audio_duration_ms) < 0:
                return Result.failure("audio_duration_ms is required with audio.")
            params["audio_base64"] = str(audio_base64).strip()
            params["audio_mime_type"] = str(audio_mime_type).strip()
            params["audio_duration_ms"] = int(audio_duration_ms)

        started = perf_counter()
        try:
            if here:
                out = _in_process(server, "message_send", params)  # type: ignore[arg-type]  # here: server is set
            else:
                out = post_invoke_sync(wp, "message_send", params)
        except Exception as exc:
            _log.warning(
                "⚠️ Chat message send failed — HiroAdmin · message_send proxy",
                channel_id=channel_id,
                workspace_id=workspace_id,
                error=str(exc),
                exc_info=True,
            )
            return Result.failure(str(exc))

        _log.info(
            "✅ Chat message sent — HiroAdmin · message_send proxy",
            channel_id=channel_id,
            message_id=out.get("message_id"),
            workspace_id=workspace_id,
            elapsed_ms=int((perf_counter() - started) * 1000),
        )
        return Result.success(out)

    def put_emoji(self, workspace_id: str | None, channel_id: int, message_id: str, emoji: str, *, person_id: str = "",
                  owner: bool = False, server: ServerContext | None = None) -> Result[dict[str, Any]]:
        """``person_id``'s emoji on a message of their own conversation, "" to take it off: ``message_react``, run as
        ``send_chat_message`` runs its tool."""
        wp = self._workspace_path(workspace_id) if workspace_id else None
        if wp is None:
            return Result.failure("No workspace selected.")
        here = _is_here(server, wp)
        if not here and not owner:
            return Result.failure(_ONLY_THE_OWNER)
        params: dict[str, Any] = {"channel_id": channel_id, "message_id": message_id, "emoji": emoji,
                                  "workspace": workspace_id}
        try:
            if here:
                assert server is not None
                return Result.success(_in_process(server, "message_react", {**params, "person_id": person_id}))
            return Result.success(post_invoke_sync(wp, "message_react", params))
        except (ValueError, CoreRefusal, CoreUnreachable) as exc:  # the tool's own words, or the other core's
            _log.warning("⚠️ An emoji wasn't put on a message", channel_id=channel_id, error=str(exc))
            return Result.failure(str(exc))
        except Exception:
            _log.error("❌ An emoji couldn't be put on a message", channel_id=channel_id, exc_info=True)
            return Result.failure("Something went wrong. The emoji wasn't saved.")

    def resolve_message_attachment_media(
        self,
        workspace_id: str | None,
        channel_id: int,
        external_message_id: str,
        slot_index: int,
    ) -> Result[tuple[str, str]]:
        """Resolve attachment file path and MIME for admin playback.

        Returns ``(absolute_path_str, media_type)`` or failure (not found /
        unresolved).
        """
        if not workspace_id:
            return Result.failure("No workspace selected.")
        wp = self._workspace_path(workspace_id)
        if wp is None:
            return Result.failure("Workspace path could not be resolved.")
        try:
            if not _external_message_id_in_channel(wp, channel_id, external_message_id):
                return Result.failure("Message not found in channel.")
            ref = attachment_ref(external_message_id.strip(), slot_index)
            path, media_type, _blob = resolve_ref(
                wp,
                ref,
                requesting_device_id=None,
            )
        except FileNotFoundError as exc:
            return Result.failure(str(exc))
        except (PermissionError, ValueError, OSError) as exc:
            return Result.failure(str(exc))
        return Result.success((str(path), media_type))
