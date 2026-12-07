"""An attachment that fails never loses its message (Ground B, phase 6): an error past the row's save failed the
whole save, and the next start reported a message Hiro had answered as missed."""

from __future__ import annotations

import asyncio
import base64
import logging
import sqlite3
from pathlib import Path

import pytest
from hiro_channel_sdk.constants import MESSAGE_TYPE_MESSAGE
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage

from hirocli.domain import blob_store
from hirocli.domain.conversation_channel import _list_channels
from hirocli.domain.data_store import data_db_path, get_default_user_id
from hirocli.domain.message_store import persist_inbound


def _voice_and_text(general: int) -> UnifiedMessage:
    voice = base64.b64encode(bytes(64)).decode()
    return UnifiedMessage(message_type=MESSAGE_TYPE_MESSAGE, routing=MessageRouting(
        id="m1", channel="devices", direction="inbound", sender_id="dev-1",
        metadata={"chat_channel_id": f"server-{general}"}), content=[
            ContentItem(content_type="audio", body=voice, metadata={"mime_type": "audio/m4a"}),
            ContentItem(content_type="audio", body=voice, metadata={"mime_type": "audio/m4a"})])


def _counts(path: Path) -> tuple[int, int]:
    with sqlite3.connect(str(data_db_path(path))) as conn:
        return (conn.execute("SELECT COUNT(*) FROM messages WHERE external_id = 'm1'").fetchone()[0],
                conn.execute("SELECT COUNT(*) FROM message_attachments").fetchone()[0])


def test_an_attachment_that_fails_is_logged_and_the_message_is_kept(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    get_default_user_id(tmp_path)
    general = int(_list_channels(tmp_path)[0].id)
    calls = []
    real = blob_store.blob_id_for_file

    def fails_once(path: Path) -> str:
        calls.append(path)
        if len(calls) == 1:
            raise RuntimeError("the blob store broke")
        return real(path)

    monkeypatch.setattr(blob_store, "blob_id_for_file", fails_once)
    caplog.set_level(logging.ERROR)
    pk = asyncio.run(persist_inbound(tmp_path, _voice_and_text(general)))

    assert pk and _counts(tmp_path) == (1, 1)  # the message and its other attachment
    [line] = [r for r in caplog.records if "not kept" in r.getMessage()]
    assert line.levelno == logging.ERROR and line.exc_info is not None


def test_attachments_whose_save_fails_leave_the_message_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from hirocli.domain import message_attachments

    get_default_user_id(tmp_path)
    general = int(_list_channels(tmp_path)[0].id)

    def locked(*_: object, **__: object) -> int:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(message_attachments, "insert_attachment", locked)
    assert asyncio.run(persist_inbound(tmp_path, _voice_and_text(general)))
    assert _counts(tmp_path) == (1, 0)
