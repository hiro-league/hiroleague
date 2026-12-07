"""A reply's "Sent" line names who it is for (live check, Dec 7, 2026).

A reply's frame names no recipient: a phone's reply goes to every device of the person. Its line said "unknown"; it now
names the sender of the message it answers, as the "Received" line does.
"""

from __future__ import annotations

from typing import Any

import pytest
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage

from hirocli.runtime import extension_manager
from hirocli.runtime.graph_event_subscriber import _build_reply_envelope


class _Lines:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, line: str, **_: Any) -> None:
        self.lines.append(line)

    fineinfo = info


def _inbound() -> UnifiedMessage:
    return UnifiedMessage(
        routing=MessageRouting(id="wa-1", channel="whatsapp", direction="inbound", sender_id="5951@lid",
                               metadata={"wa_chat_jid": "201000000000@s.whatsapp.net"}),
        content=[ContentItem(content_type="text", body="Hey")],
    )


def test_a_replys_line_names_the_sender_it_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = _Lines()
    monkeypatch.setattr(extension_manager, "log", lines)
    reply = _build_reply_envelope(_inbound(), "Good morning", "reply-1")
    assert reply.routing.recipient_id in ("", None)  # still none: a phone's reply goes to every device of the person

    extension_manager._log_sent("whatsapp", reply.model_dump(mode="json"), lambda peer: f"label of {peer}")

    assert lines.lines == ["⬆️ Sent — (whatsapp) · label of 5951@lid · message[text]"]


def test_a_frame_with_a_recipient_is_named_by_it(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = _Lines()
    monkeypatch.setattr(extension_manager, "log", lines)
    frame = UnifiedMessage(routing=MessageRouting(channel="devices", direction="outbound", sender_id="server",
                                                  recipient_id="phone-1"),
                           content=[ContentItem(content_type="text", body="hi")])

    extension_manager._log_sent("devices", frame.model_dump(mode="json"), lambda peer: f"label of {peer}")

    assert lines.lines == ["⬆️ Sent — (devices) · label of phone-1 · message[text]"]
