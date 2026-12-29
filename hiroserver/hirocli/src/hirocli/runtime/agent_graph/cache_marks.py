"""What a turn asks Claude to keep of its prompt, so the next call that starts the same way pays a small part of the
price for it (Anthropic's prompt caching).

Claude keeps a prompt from its start (the tools, then the system message, then the messages) up to a mark, and reuses it
in a later call whose prompt is the same up to that mark, byte for byte. Saving costs 1.25 times the input price for 5
minutes and twice for an hour, and each reuse starts the time again.

- **A reply** keeps for 5 minutes the tools with the character, then the conversation so far (:func:`for_reply`): what
  follows, the instructions with the time and the person's message, is new each turn. A turn's later rounds, after its
  tools, start the same way, so they reuse both marks. Their own part has no mark: one reply in four that used a tool
  goes on to use another, too few to pay for saving it.
- **A wake** keeps nearly all of its prompt for an hour, since the next one comes minutes later (:func:`for_wake`): its
  one message is marked where each part that changes less often ends, and its status, with the time, comes last. At an
  hour or more between wakes nothing would still be kept, so nothing is asked.

Only Claude gets the marks (:func:`fitted`): a backup of another provider is sent the messages as they are. Pure.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta
from typing import Any, TypedDict

from langchain_core.messages import AnyMessage, HumanMessage, SystemMessage

# How long Claude keeps a reply's prompt, and a wake's, from the start of the last call that used it
CHAT_KEPT_FOR = timedelta(minutes=5)
WAKE_KEPT_FOR = timedelta(hours=1)
# The provider whose models take the marks, as a model's id starts
_CLAUDE = "anthropic:"


class Marks(TypedDict):
    """What a turn keeps: for how long (``ttl``, in Anthropic's words), and where in the turn's own message each part
    to keep ``ends`` (characters). With no ends, the parts are the system message and the conversation before the
    turn's message."""

    ttl: str
    ends: list[int]


def for_reply() -> Marks:
    """A reply's marks: the tools with the character, then the conversation so far."""
    return Marks(ttl="5m", ends=[])


def for_wake(ends: Sequence[int], every_min: int) -> Marks | None:
    """A wake's marks, at ``ends`` in its message; None when wakes come too far apart (``every_min``) to reuse."""
    if timedelta(minutes=every_min) >= WAKE_KEPT_FOR:
        return None
    return Marks(ttl="1h", ends=list(ends))


def turn_message(messages: Sequence[AnyMessage]) -> int:
    """Where the turn's own message is: the last of the person's (a wake's one message); -1 with none."""
    return next((at for at in range(len(messages) - 1, -1, -1) if isinstance(messages[at], HumanMessage)), -1)


def fitted(messages: list[AnyMessage], model_id: str, marks: Marks | None, turn_at: int) -> list[AnyMessage]:
    """``messages`` as ``model_id`` is sent them: with the ``marks`` for Claude, as they are for any other model.
    ``turn_at``: where the turn's own message is (:func:`turn_message`). The messages handed in stay unmarked."""
    if marks is None or turn_at < 0 or not model_id.startswith(_CLAUDE):
        return messages
    if marks["ends"]:
        ends = {turn_at: marks["ends"]}
    else:
        # The system message, and the conversation's last message that has words: Claude takes no mark on an empty text
        before = [at for at in range(turn_at) if isinstance(messages[at].content, str) and messages[at].content.strip()]
        ends = {at: [len(messages[at].content)] for at in before
                if at == before[-1] or isinstance(messages[at], SystemMessage)}
    return [_marked(message, ends[at], marks["ttl"]) if at in ends else message for at, message in enumerate(messages)]


def _marked(message: AnyMessage, ends: Sequence[int], ttl: str) -> AnyMessage:
    """A copy of ``message`` with its text cut at ``ends``, each piece that ends there marked. The pieces joined are
    the text itself."""
    text = str(message.content)
    pieces: list[str | dict[str, Any]] = [
        {"type": "text", "text": text[start:end], "cache_control": {"type": "ephemeral", "ttl": ttl}}
        for start, end in zip([0, *ends], ends, strict=False)
    ]
    if text[ends[-1]:].strip():
        pieces.append({"type": "text", "text": text[ends[-1]:]})
    return message.model_copy(update={"content": pieces})
