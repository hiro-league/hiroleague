"""The initiation turn as the wake sees it (Hiro Row 1 - Mind B): what the wake asks for, and what it gets back.

The turn itself is a graph of Hiro's, built from the conversation turn's own nodes with a second way in
(``runtime/agent_graph/chat.py``, ``build_initiation``; its own two steps are ``nodes/initiation.py``), and run by
the agent manager (``AgentManager.initiation_turn``) the way a reply is run: under the person's rights, on a clock,
with its run in the ledger. The wake hands it an :class:`Ask` and gets an :class:`Answer`, or an
:class:`InitiationError` with words for a person.

**What a turn with no person may use:** it only reads, and it reads only what it is shown. Of Hiro's tools it is
offered one, reading a skill in full (``skill_read``, which changes nothing): nobody is there to approve an action.
It never searches long-term memory or the knowledge base: there is no message to search with.

It writes and sends nothing: what its decision becomes is the wake's (``wakes.py``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ...runtime.agent_graph.nodes.initiation import Decision
from ..skills.registry import Skill

JOB = "initiation"


@dataclass(frozen=True)
class Ask:
    """One wake's turn: the person it is for, in their conversation with the character."""

    user_id: int
    person_id: str  # "" for the seeded user before its owner talks
    person: str  # what Hiro calls them
    owner: bool  # whether they are the owner: the turn runs with their rights
    channel_id: int
    character_id: str
    wake_id: str  # the wake's own id: its run in the ledger carries it


@dataclass(frozen=True)
class Answer:
    """What the turn decided, the skill it read to write its message (None for none), the character's name, what
    it was shown, and the model and tuning it ran with, as the wake's record keeps them."""

    decision: Decision
    skill: Skill | None = None
    character: str = ""
    shown: dict[str, Any] = field(default_factory=dict)
    tuning: dict[str, Any] = field(default_factory=dict)


class InitiationError(Exception):
    """The initiation turn gave no decision to use: ``words`` say why, for a person; nothing is sent. ``waits``: the
    turn's AI wasn't called, and may be later; ``limit``: because an AI limit is used. ``shown``: what the turn had
    been shown when it stopped, as the wake's record keeps it ({} for a turn that never began); ``tuning``: the model
    and tuning it ran with ({} when it had none)."""

    def __init__(self, words: str, *, waits: bool = False, limit: bool = False,
                 shown: dict[str, Any] | None = None, tuning: dict[str, Any] | None = None) -> None:
        super().__init__(words)
        self.words = words
        self.waits = waits
        self.limit = limit
        self.shown = dict(shown or {})
        self.tuning = dict(tuning or {})


def tuning_of(resolved: Any) -> dict[str, Any]:
    """The model and tuning a turn ran with (a ``ResolvedModel``), as the wake's record keeps them: a fix, since a
    wake's record didn't say which profile, token limit or thinking it had. Pure."""
    return {"profile": str(getattr(resolved, "profile_name", "") or getattr(resolved, "profile_id", "") or ""),
            "model": str(getattr(resolved, "model_id", "") or ""),
            "temperature": getattr(resolved, "temperature", None),
            "max_tokens": getattr(resolved, "max_tokens", None),
            "thinking": getattr(resolved, "thinking", None) or "default"}


def record_of(state: dict[str, Any], *, person: str, character: str) -> dict[str, Any]:
    """What the turn was shown, as the wake's record keeps it for the owner, from the turn's final state: what its
    context showed of the person and the skills, and what its way in read of the character and the conversation.
    {} for a turn that stopped before it was shown anything. Pure."""
    shown = state.get("turn_shown") or {}
    way_in = state.get("way_in_shown") or {}
    if not shown and not way_in:
        return {}
    return {
        "reaching_out": str(way_in.get("reaching_out") or ""),
        "last_talked": str(shown.get("last_talked") or ""),
        "about": list(shown.get("about") or []),
        "mind": list(shown.get("mind") or []),
        "skills": list(shown.get("skills") or []),
        "starts": list(way_in.get("starts") or []),
        "recent": [{"who": person if r.get("user") else character, "at": str(r.get("at") or ""),
                    "words": str(r.get("words") or "")} for r in way_in.get("recent") or []],
    }


__all__ = ["JOB", "Answer", "Ask", "Decision", "InitiationError", "record_of", "tuning_of"]
