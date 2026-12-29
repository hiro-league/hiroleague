"""What Claude is asked to keep of a prompt (``runtime/agent_graph/cache_marks.py``).

- A reply is marked after the character and after the conversation so far, for 5 minutes; a wake inside its one message,
  for an hour, and not at all when wakes are an hour apart or more.
- The marks change no word: the pieces joined are the text, and the messages handed in stay as they were.
- A later round of the same reply is sent the same marked start.
- Only Claude gets them: another provider, a backup in the middle of a reply included, is sent the messages as they are.
- ``langchain_anthropic`` sends the marks on.
"""

from __future__ import annotations

from functools import partial
from typing import Any

import pytest
from langchain_anthropic.chat_models import _format_messages
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage

from hirocli.runtime.agent_graph.cache_marks import fitted, for_reply, for_wake, turn_message
from hirocli.runtime.agent_graph.nodes.call_model_support import inject_turn_context, with_closing_note
from hirocli.services.ai_ask.backups import Try, WithBackups

CLAUDE = "anthropic:claude-sonnet-5-6"
FIVE_MINUTES = {"type": "ephemeral", "ttl": "5m"}
AN_HOUR = {"type": "ephemeral", "ttl": "1h"}


def _reply(*said: AnyMessage, now: str = "3:00 PM") -> list[AnyMessage]:
    """A reply's prompt, as ``call_model`` puts it together."""
    return inject_turn_context([*said, HumanMessage(content="And you?")], f"Now: {now}", "You are Hiro.", after="Memories")


def _sent(messages: list[AnyMessage], model_id: str = CLAUDE, marks: Any = None) -> list[AnyMessage]:
    return fitted(messages, model_id, for_reply() if marks is None else marks, turn_message(messages))


def _marks(messages: list[AnyMessage]) -> list[tuple[int, Any]]:
    """Each mark: the message it is on, and what it asks."""
    return [(at, piece["cache_control"]) for at, message in enumerate(messages) if isinstance(message.content, list)
            for piece in message.content if isinstance(piece, dict) and "cache_control" in piece]


def _words(message: AnyMessage) -> str:
    return message.content if isinstance(message.content, str) else "".join(p["text"] for p in message.content)  # type: ignore[index]


TALK = (HumanMessage(content="Hi"), AIMessage(content="Hello!"))


def test_a_reply_keeps_the_character_then_the_conversation_so_far_for_5_minutes() -> None:
    messages = _reply(*TALK)
    sent = _sent(messages)
    assert _marks(sent) == [(0, FIVE_MINUTES), (2, FIVE_MINUTES)]
    assert isinstance(sent[2], AIMessage) and [_words(m) for m in sent] == [str(m.content) for m in messages]
    # what is new each turn, the time with it, has no mark; the messages handed in stay unmarked
    assert sent[3] is messages[3] and "Now: 3:00 PM" in str(sent[3].content)
    assert _marks(messages) == []


def test_the_first_message_of_a_chat_keeps_the_character_alone() -> None:
    assert _marks(_sent(_reply())) == [(0, FIVE_MINUTES)]


def test_the_next_turn_starts_with_what_the_last_one_kept() -> None:
    first = _sent(_reply(*TALK))
    then = _sent(_reply(*TALK, HumanMessage(content="And you?"), AIMessage(content="Fine."), now="3:02 PM"))
    assert [_words(m) for m in then[:3]] == [_words(m) for m in first[:3]]
    assert _marks(then) == [(0, FIVE_MINUTES), (4, FIVE_MINUTES)]


def test_no_mark_goes_on_an_empty_message() -> None:
    assert _marks(_sent(_reply(*TALK, AIMessage(content=" ")))) == [(0, FIVE_MINUTES), (2, FIVE_MINUTES)]


def test_a_later_round_of_a_reply_is_sent_the_same_marked_start() -> None:
    first = _reply(*TALK)
    rounds = [*first, AIMessage(content="", tool_calls=[{"name": "x", "args": {}, "id": "c1", "type": "tool_call"}]),
              ToolMessage(content="found", tool_call_id="c1")]
    sent = _sent(rounds)
    assert sent[:4] == _sent(first) and _marks(sent) == _marks(_sent(first))
    # and the last answer, told no more tools can run: the turn's place is worked out before that note is added
    closing = fitted(with_closing_note(rounds, 1), CLAUDE, for_reply(), turn_message(rounds))
    assert closing[:4] == sent[:4] and _marks(closing) == _marks(sent)


@pytest.mark.parametrize("model_id", ["google:gemini-4-neon", "openai:gpt-6.1-sol", "plan:claude-sonnet-5-6", ""])
def test_every_other_provider_is_sent_the_messages_as_they_are(model_id: str) -> None:
    messages = _reply(*TALK)
    assert _sent(messages, model_id) is messages
    assert _sent(messages, model_id, for_wake([3], 30)) is messages


def test_a_turn_with_no_marks_is_sent_as_it_is() -> None:
    messages = _reply(*TALK)
    assert fitted(messages, CLAUDE, None, turn_message(messages)) is messages


def test_a_wake_keeps_each_part_of_its_message_for_an_hour_and_never_the_status() -> None:
    message = "Decide.\n\nAbout Sara\n\nHistory\n\nNow: 3:00 PM"
    ends = [message.index("\n\nAbout"), message.index("\n\nHistory"), message.index("\n\nNow")]
    wake: list[AnyMessage] = [SystemMessage(content="You are Hiro."), HumanMessage(content=message)]
    sent = _sent(wake, marks=for_wake(ends, 30))
    assert _marks(sent) == [(1, AN_HOUR)] * 3 and sent[0] is wake[0]  # the first mark covers the system message
    assert _words(sent[1]) == message
    assert [p["text"] for p in sent[1].content] == [  # type: ignore[index]
        "Decide.", "\n\nAbout Sara", "\n\nHistory", "\n\nNow: 3:00 PM"]
    assert "cache_control" not in sent[1].content[-1]


def test_a_wake_asks_for_nothing_when_the_next_one_is_an_hour_away_or_more() -> None:
    assert for_wake([3], 55) == {"ttl": "1h", "ends": [3]}
    assert for_wake([3], 60) is None and for_wake([3], 240) is None


class _Model:
    """A model that keeps what it was sent, and fails when it has no answer."""

    def __init__(self, answer: str = "") -> None:
        self.answer, self.sent = answer, []  # type: ignore[var-annotated]

    async def ainvoke(self, inputs: Any, config: Any = None, **kwargs: Any) -> Any:
        self.sent.append(inputs)
        if not self.answer:
            raise ConnectionError("provider down")
        return AIMessage(content=self.answer)


@pytest.mark.asyncio
async def test_a_backup_of_another_provider_in_the_middle_of_a_reply_is_sent_no_marks() -> None:
    claude, gemini = _Model(), _Model("Hello from the backup")
    tries = [Try(profile_id=p, label=p, model_id=m, kind="api", profile=object(), model=model)  # type: ignore[arg-type]
             for p, m, model in (("main", CLAUDE, claude), ("spare", "google:gemini-4-neon", gemini))]
    messages = _reply(*TALK)
    reply = await WithBackups(tries).ask_until(
        messages, lambda r: bool(r.content), again=lambda: None, empties=[],
        fit=partial(fitted, marks=for_reply(), turn_at=turn_message(messages)))
    assert reply.content == "Hello from the backup"
    assert _marks(claude.sent[0]) == [(0, FIVE_MINUTES), (2, FIVE_MINUTES)]
    assert gemini.sent == [messages] and _marks(gemini.sent[0]) == []


def test_langchain_sends_the_marks_on_to_claude() -> None:
    system, messages = _format_messages(_sent(_reply(*TALK)), model="claude-sonnet-5-6")
    assert system == [{"type": "text", "text": "You are Hiro.", "cache_control": FIVE_MINUTES}]
    assert messages[1] == {"role": "assistant",
                           "content": [{"type": "text", "text": "Hello!", "cache_control": FIVE_MINUTES}]}
    # A message of the person's with no answer yet is joined to the turn's: its mark stays where it ends
    _system, joined = _format_messages(_sent(_reply(*TALK, HumanMessage(content="One more"))),
                                       model="claude-sonnet-5-6")
    assert joined[2]["content"][0] == {"type": "text", "text": "One more", "cache_control": FIVE_MINUTES}
    assert "cache_control" not in joined[2]["content"][1]
