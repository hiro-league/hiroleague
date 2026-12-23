"""A link's card, kept with its message as a piece of its content (Hiro Harness, "The web").

It is one attachment of the message, as a reply's voice is: its title, its line and its link in the row's details, its
small picture as the row's file. So every reader of the chat finds it whenever the chat is opened, and it goes when
the message goes. A card with no picture has a row and no file.

Until its card came, or wasn't made, a message says until when it may (:data:`UNTIL_KEY`): the admin's open chat reads
such a message again.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_channel_sdk.constants import CONTENT_TYPE_LINK_CARD
from hiro_commons.timestamps import utc_iso

from .blob_store import blob_id_for_bytes
from .data_store import writing
from .media_store import save_media_file
from .message_attachments import attachment_item, get_attachment, insert_attachment, media_file_path

if TYPE_CHECKING:
    from ..services.web.card import Card

# A message's first place is its reply's voice
SLOT = 1
UNTIL_KEY = "link_card_until"

_PICTURE_TYPE = "image/jpeg"


def awaited(until: datetime) -> dict[str, str]:
    """What a message whose card is being made says in its details."""
    return {UNTIL_KEY: utc_iso(until)}


def keep(workspace_path: Path, card: Card, *, row_id: int, external_id: str, conversation_id: int) -> dict[str, Any] | None:
    """Keep the card with its message, which waits for it no longer; the piece of content it is, or None when the
    message is gone meanwhile (blocking)."""
    said: dict[str, Any] = {"url": card.url, "title": card.title, "line": card.line}
    row: dict[str, Any] = {"slot_index": SLOT, "content_type": CONTENT_TYPE_LINK_CARD, "size": 0, "blob_id": "",
                           "media_type": "", "metadata": said}
    media_path = ""
    if (picture := card.picture) is not None:
        media_path = save_media_file(workspace_path, conversation_id, row_id, picture.jpeg, "jpg", slot_index=SLOT)
        said.update(width=picture.width, height=picture.height)
        row.update(size=len(picture.jpeg), blob_id=blob_id_for_bytes(picture.jpeg), media_type=_PICTURE_TYPE)
    with writing(workspace_path) as conn:
        there = conn.execute("SELECT 1 FROM messages WHERE id = ?", (row_id,)).fetchone() is not None
        if there:
            insert_attachment(workspace_path, message_pk=row_id, media_path=media_path, conn=conn, **row)
            _no_longer_awaited(conn, row_id)
    if not there:
        if media_path:
            media_file_path(workspace_path, media_path).unlink(missing_ok=True)
        return None
    return attachment_item(external_id, row)


def no_card(workspace_path: Path, row_id: int) -> None:
    """The message gets no card: it waits for it no longer (blocking)."""
    with writing(workspace_path) as conn:
        _no_longer_awaited(conn, row_id)


def _no_longer_awaited(conn: Any, row_id: int) -> None:
    conn.execute("UPDATE messages SET metadata = json_remove(metadata, ?) WHERE id = ? AND json_valid(metadata)",
                 (f"$.{UNTIL_KEY}", row_id))


def content_of(workspace_path: Path, row_id: int, external_id: str) -> dict[str, Any] | None:
    """The card kept with a message, as a piece of its content; None when it has none (blocking)."""
    row = _kept(workspace_path, row_id)
    return attachment_item(external_id, row) if row else None


def with_picture(workspace_path: Path, row_id: int) -> dict[str, Any] | None:
    """The card kept with a message with its picture inside, for a channel that sends it as part of the message; None
    when it has none (blocking)."""
    row = _kept(workspace_path, row_id)
    if row is None:
        return None
    card = dict(row["metadata"])
    if row["media_path"]:
        picture = media_file_path(workspace_path, row["media_path"]).read_bytes()
        card["picture_b64"] = base64.b64encode(picture).decode("ascii")
    return card


def _kept(workspace_path: Path, row_id: int) -> Mapping[str, Any] | None:
    row = get_attachment(workspace_path, message_pk=row_id, slot_index=SLOT)
    return row if row is not None and row["content_type"] == CONTENT_TYPE_LINK_CARD else None
