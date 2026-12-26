"""Look up (the harness plan, phase 3): Hiro reads what it knows about the person outside the skill it belongs to, or
the earlier part of a long conversation, when a reply needs it. What it finds is for that reply alone.

It reaches the turn's own person and the turn's own conversation only: whose facts they are is who the turn acts for
(``rights.current``), and with which character, and which messages were left out, is the running turn's
(``services/skills/loaded.py``); the model names neither. In every reply, never in a wake, which is shown every fact.
It answers in plain text, writes nothing and makes no AI call.
"""

from __future__ import annotations

from pathlib import Path

from hiro_commons.log import Logger

from ..services.skills.loaded import LOOK_UP_NAME
from .base import Tool, ToolAnswer, ToolParam
from .rights import ToolRight
from .rights import current as acting_now

log = Logger.get("SKILLS")


class LookUpTool(Tool):
    name = LOOK_UP_NAME
    # Whoever may talk to Hiro: it reads only what they told Hiro, and their own conversation
    right = ToolRight("assistant", "talk")
    available_to_hiro = "always"
    built_in = True
    surfaces = frozenset()  # a chat's only: whose facts and which messages is the running turn's
    shown_as = "Look up"
    shown_help = "Hiro reads what it knows about the person, or the earlier part of a long conversation, when a reply needs it."
    in_instructions = (
        "Read what you know about the person with look_up when your answer depends on something about them: outside the "
        "skill it belongs to, it isn't in front of you."
    )
    description = (
        "Read what you know about the person, one heading or several, or the earlier part of this conversation when it "
        "isn't shown. The headings are named in the status of each skill, in your list of skills. While a skill is in "
        "use, what you know for it is in front of you and needs no read, unless a heading says it holds more. Outside "
        "it, read a heading when your reply depends on something about the person. A reply that doesn't depend on them "
        "needs no read."
    )
    params = {
        "headings": ToolParam(list[str], 'The headings to read, each with its skill: "About you: Family"; or "This '
                                         'conversation" for its earlier part'),
        "words": ToolParam(str, "For a heading that holds a lot, or for this conversation: words to look for in it. "
                                "Empty reads all of it, up to a set length", required=False),
    }

    def execute(self, headings: list[str] | None = None, words: str | None = None, *,
                workspace_path: Path) -> ToolAnswer:
        from ..domain import person_memory
        from ..runtime.agent_graph.chat_history import earlier_words
        from ..services.skills import facts, loaded, look_up
        from .skills import _skills

        asked, words = list(headings or []), words or ""
        acting, turn = acting_now(), loaded.current()
        known: list[facts.Heading] = []
        earlier: list[look_up.Said] = []
        if acting is not None and turn is not None:
            earlier = earlier_words(turn.earlier, acting.name)
            skills = _skills(workspace_path)  # those Hiro has: the facts of one switched off, or gone, aren't read
            if skills and acting.user_id and turn.character_id:
                known = facts.headings(person_memory.about(workspace_path, acting.user_id, turn.character_id), skills)
        text = look_up.answer(asked, words, known, earlier)
        # Its counts only: a heading, and the words asked for, can say what a person told Hiro
        log.info(f"Skills: Hiro looked up {len(asked)} thing(s) — {len(text)} characters", headings=len(known),
                 earlier_messages=len(earlier), with_words=bool(words.strip()))
        return ToolAnswer(text, later=look_up.asked_for(asked, words))
