"""What Hiro did with its skills, on the messages of a chat as the owner reads it (the harness plan, phase 1): the skills
taken up and left on Hiro's own message, and a line after the last message before a skill in use ended by itself: its
conversation went quiet, or it was switched off. Read from the skills' record (``domain/skill_uses.py``); nothing is kept on a message.

Blocking: call it off the loop.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ...domain import skill_uses
from . import registry

# Where a message of the chat carries its marks, for the page
MARKS_KEY = "skills"
TOOK_UP, LEFT, QUIET, OFF = "took_up", "left", "quiet", "off"


def with_marks(workspace_path: Path, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The chat's ``messages`` (as ``message_store`` reads them), each with what Hiro did with its skills there under
    ``metadata.skills``, in the order it happened; one where Hiro did nothing stays as it is."""
    answers = {str(m.get("id") or ""): str((m.get("metadata") or {}).get("in_reply_to") or "") for m in messages}
    uses = skill_uses.at_messages(workspace_path, [i for pair in answers.items() for i in pair])
    if not uses:
        return messages
    names = {s.id: s.name for s in registry.load(workspace_path)}
    out = []
    for message in messages:
        own = str(message.get("id") or "")
        marks = _marks(uses, own, answers[own], names)
        out.append({**message, "metadata": {**(message.get("metadata") or {}), MARKS_KEY: marks}} if marks else message)
    return out


def _marks(uses: list[skill_uses.SkillUse], own: str, answered: str, names: dict[str, str]) -> list[dict[str, str]]:
    """One message's marks. A reply carries what its turn did, kept by the person's message it answers."""

    def mark(use: skill_uses.SkillUse, did: str) -> dict[str, str]:
        left = did == LEFT
        return {"skill": names.get(use.skill, use.skill), "did": did,
                "why": skill_uses.WHY_WORDS.get(use.why, use.why) if left else "", "where": use.stands if left else ""}

    at = answered or own
    here = [u for u in uses if u.read_at == at and u.by_hiro != bool(answered)]
    gone = [u for u in uses if answered and u.how == skill_uses.LEFT and u.ended_in == answered]
    return ([mark(u, LEFT) for u in gone if u not in here] + [mark(u, TOOK_UP) for u in here]
            + [mark(u, LEFT) for u in gone if u in here]
            + [mark(u, QUIET) for u in uses if u.how == skill_uses.QUIET and u.ended_in == own]
            + [mark(u, OFF) for u in uses if u.how == skill_uses.OFF and u.ended_in == own])


__all__ = ["MARKS_KEY", "with_marks"]
