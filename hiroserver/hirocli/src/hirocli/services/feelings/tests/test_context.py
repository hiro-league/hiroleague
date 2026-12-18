"""What the decision model reads beside the words (Hiro Row 1 - Body, phase 10): who the character and the person
are, and the conversation before the message being judged, never that message itself."""

from __future__ import annotations

import asyncio
from pathlib import Path

from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage

from hirocli.domain.conversation_channel import CHAT_CHANNEL_ID_METADATA_KEY, create_channel
from hirocli.domain.data_store import ensure_data_db
from hirocli.domain.message_store import persist_inbound
from hirocli.services.feelings.context import HISTORY, FeelingContext, context_of


def _said(tmp_path: Path, channel_id: int, n: int) -> None:
    for i in range(n):
        message = UnifiedMessage(
            routing=MessageRouting(id=f"m-{i}", channel="devices", direction="inbound", sender_id="admin",
                                   metadata={CHAT_CHANNEL_ID_METADATA_KEY: f"server-{channel_id}"}),
            content=[ContentItem(content_type="text", body=f"message {i}")],
        )
        asyncio.run(persist_inbound(tmp_path, message))


def test_the_conversation_before_the_new_message_oldest_first(tmp_path: Path) -> None:
    ensure_data_db(tmp_path)
    channel = create_channel(tmp_path, name="chat", character_id="hiro", user_id=1)
    _said(tmp_path, channel.id, HISTORY + 3)
    context = context_of(tmp_path, conversation_id=channel.id, user_id=None, character_id="hiro",
                         leave_out=f"m-{HISTORY + 2}", user_name="Michel")
    assert [words for _, words in context.turns] == [f"message {i}" for i in range(2, HISTORY + 2)]
    assert all(mine for mine, _ in context.turns)
    assert context.hiro and context.person == "Michel"


def test_about_says_only_what_was_set() -> None:
    assert FeelingContext().about() == ""
    about = FeelingContext(hiro="Hiro", personality="Calm.", person="Joe", roles=("Kid", "Gamer")).about()
    assert about == "How Hiro is: Calm.\nJoe is the house's kid and gamer."
