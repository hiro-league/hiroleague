"""ChatChannelsService tests with mocked tools."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from hirocli.admin.features.chat_channels.service import (
    ChatChannelsService,
    _sync_history_by_pks,
)
from hirocli.domain import skill_uses
from hirocli.domain.conversation_channel import create_channel
from hirocli.domain.data_store import ensure_data_db
from hirocli.domain.message_store import save_message
from hirocli.domain.people import Person


def test_list_no_workspace() -> None:
    r = ChatChannelsService().list_channels(None)
    assert not r.ok and r.error


def test_list_success() -> None:
    mock_out = MagicMock()
    mock_out.channels = [{"id": 1, "name": "General", "user_id": 1}]
    with (
        patch("hirocli.admin.features.chat_channels.service.ConversationChannelListTool") as T,
        patch("hirocli.admin.features.chat_channels.service.min_channel_id", return_value=1),
        patch(
            "hirocli.admin.features.chat_channels.service.read_channel_thumbnail_bytes",
            return_value=None,
        ),
        patch("hirocli.admin.features.chat_channels.service.chat_user_people",
              return_value={1: Person(person_id="p-sam", name="Sam", role_id="adult")}),
        patch("hirocli.admin.features.chat_channels.service.photo_version", return_value="18a"),
        patch("hirocli.admin.features.chat_channels.service.list_people", return_value=[]),
        patch("hirocli.admin.features.chat_channels.service.chat_user_of", return_value=1),
        patch.object(ChatChannelsService, "_workspace_path", lambda self, _ws: Path(".")),
    ):
        T.return_value.execute.return_value = mock_out
        r = ChatChannelsService().list_channels("ws-1")
    assert r.ok
    assert r.data == [
        {
            "id": 1,
            "name": "General",
            "user_id": 1,
            "person_id": "p-sam",
            "person_name": "Sam",
            "person_photo": "18a",
            "mine": True,
            "is_lowest_id_channel": True,
            "photo_data_url": None,
        }
    ]


def test_messages_all_uses_sync_history_for_admin_ui(tmp_path: Path) -> None:
    with (
        patch.object(ChatChannelsService, "_workspace_path", lambda self, _ws: tmp_path),
        patch("hirocli.admin.features.chat_channels.service._sync_history") as hist,
    ):
        hist.return_value = [
            {"id": "ext-1", "message_pk": 7, "content": [], "channel_id": 3},
        ]
        r = ChatChannelsService().list_messages_all("ws-1", 3)
    assert r.ok and r.data == [
        {"id": "ext-1", "message_pk": 7, "content": [], "channel_id": 3},
    ]
    hist.assert_called_once_with(tmp_path, 3, after=None, after_id=None, limit=None)


def test_messages_tail_uses_sync_history_cursor(tmp_path: Path) -> None:
    with (
        patch.object(ChatChannelsService, "_workspace_path", lambda self, _ws: tmp_path),
        patch("hirocli.admin.features.chat_channels.service._sync_history") as hist,
    ):
        hist.return_value = []
        r = ChatChannelsService().list_messages_all(
            "ws-1",
            3,
            after="2026-05-11T10:00:00Z",
            after_id="ext-1",
            limit=50,
        )
    assert r.ok and r.data == []
    hist.assert_called_once_with(
        tmp_path,
        3,
        after="2026-05-11T10:00:00Z",
        after_id="ext-1",
        limit=50,
    )


@pytest.mark.asyncio
async def test_messages_carry_what_hiro_did_with_its_skills(tmp_path: Path) -> None:
    ensure_data_db(tmp_path)
    chat = create_channel(tmp_path, name="Skills", character_id="hiro", user_id=1).id
    await save_message(tmp_path, external_id="m-1", channel_id=chat, sender_type="user", sender_id="x",
                       content_type="text", body="hello")
    reply = await save_message(tmp_path, external_id="r-1", channel_id=chat, sender_type="agent", sender_id="hiro",
                               content_type="text", body="hi", metadata={"in_reply_to": "m-1"})
    skill_uses.write_reply(tmp_path, character_id="hiro", message_id="m-1", read=["about_you"], left={})
    took_up = [{"skill": "About you", "did": "took_up", "why": "", "where": ""}]
    with patch.object(ChatChannelsService, "_workspace_path", lambda self, _ws: tmp_path):
        whole = ChatChannelsService().list_messages_all("ws-1", chat).data
        one = ChatChannelsService().list_messages_all("ws-1", chat, message_pks=[reply]).data
    assert [(m.get("metadata") or {}).get("skills") for m in whole] == [None, took_up]
    assert [(m.get("metadata") or {}).get("skills") for m in one] == [took_up]  # a reply read alone, as the page refreshes it


def test_messages_by_pk_uses_scoped_hydrator(tmp_path: Path) -> None:
    with (
        patch.object(ChatChannelsService, "_workspace_path", lambda self, _ws: tmp_path),
        patch("hirocli.admin.features.chat_channels.service._sync_history_by_pks") as by_pks,
    ):
        by_pks.return_value = [
            {"id": "ext-2", "message_pk": 8, "content": [], "channel_id": 3},
        ]
        r = ChatChannelsService().list_messages_all("ws-1", 3, message_pks=[8])
    assert r.ok and r.data == [
        {"id": "ext-2", "message_pk": 8, "content": [], "channel_id": 3},
    ]
    by_pks.assert_called_once_with(tmp_path, 3, [8])


@pytest.mark.asyncio
async def test_messages_by_pk_hydrator_parses_agent_metadata(tmp_path: Path) -> None:
    ensure_data_db(tmp_path)
    channel = create_channel(tmp_path, name="Cost test", character_id="hiro", user_id=1)
    message_pk = await save_message(
        tmp_path,
        external_id="reply-with-cost",
        channel_id=channel.id,
        sender_type="agent",
        sender_id="server",
        content_type="text",
        body="hi",
        metadata={
            "agent": {
                "status": "completed",
                "usage_total": {"output_tokens": 6},
                "cost": {
                    "currency": "USD",
                    "estimated_total": 0.00003675,
                    "pricing_available": True,
                },
            }
        },
    )

    rows = _sync_history_by_pks(tmp_path, channel.id, [message_pk])

    assert rows == [
        {
            "id": "reply-with-cost",
            "message_pk": message_pk,
            "channel_id": channel.id,
            "sender_type": "agent",
            "sender_id": "server",
            "created_at": rows[0]["created_at"],
            "content": [{"content_type": "text", "body": "hi"}],
            "metadata": {
                "agent": {
                    "status": "completed",
                    "usage_total": {"output_tokens": 6},
                    "cost": {
                        "currency": "USD",
                        "estimated_total": 0.00003675,
                        "pricing_available": True,
                    },
                }
            },
        }
    ]
