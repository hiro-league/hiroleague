"""The reaction (Hiro Row 1 - Body, phase 10): how Hiro feels on reading the person's message, before it answers.

A step of the reply's own graph, on a branch of its own once the person's words are known (``gather``: a voice note's
after its transcription), beside the turn's other steps. The step only starts the pick and goes on
(``after_turn.py``): the memory's recall, one step later, starts at once, and the face changes when the pick is ready.
The decision model picks the feeling and its strength, and an action that plays while Hiro thinks
(``services/feelings/picker.pick_reaction``), each only when its switch is on (``prefs.feelings.react_feeling``,
``react_action``, an experiment). The action is kept rare with the replies' own: one count for both
(``services/face/rare.py``), the reaction first.

The pick hands the reaction on as ``graph.reaction.completed``; the conversation writes it on the person's message, under
its own key (``domain/expression.REACTION_KEY``), where the chat page reads it at its next poll. A part that doesn't
show (switched off, unsure, kept rare, no answer in time...) goes with it as its reason (``not_shown``), kept apart
from what the face reads: the page says it in words, and the face goes on thinking.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from hiro_commons import tasks
from hiro_commons.log import Logger
from hiro_memory.ledger import graph_logged, observe, starts_only
from langgraph.types import StreamWriter

from ..after_turn import HandOn, after_turn, hand_on
from ..events import GRAPH_REACTION_COMPLETED
from ..graph_kit import emit
from ..node_group import NodeGroup
from ..state import GraphState

log = Logger.get("FEELINGS")


class ReactionNodes(NodeGroup):
    """The reaction's one step: constructed from ``AgentServices`` only."""

    @starts_only
    async def react_node(self, state: GraphState, writer: StreamWriter) -> dict[str, Any]:
        """Start picking Hiro's reaction beside the turn (module notes). Writes nothing to the state.

        It has no ledger row of its own: the pick writes the step's row once it ends, with the time it took."""
        # A fix: the pick was awaited here, and the recall, a step later, waited for it (about half a second a reply)
        pick = self._wrap_dynamic_node("react", self._react)
        pending, on = after_turn.get(), hand_on.get()
        if pending is None or on is None:  # no agent manager runs this turn (a test): picked in the step itself
            async def to_stream(event: str, payload: dict[str, Any]) -> None:
                emit(writer, event, payload)

            await pick(state, to_stream)
            return {}
        pending.append(tasks.keep(pick(dict(state), on), name=f"reaction-{state.get('inbound_id', '')}"))
        return {}

    @graph_logged(captures={"decision"}, on_error="degrade")
    async def _react(self, state: GraphState, on: HandOn) -> None:
        """Pick Hiro's reaction to the person's words and hand it on."""
        from ...speak import acted_before
        from ....services.face.rare import action_rows
        from ....domain.expression import (
            ACTION_PART,
            FEELING_PART,
            REACTION_PARTS,
            WHY_CHARACTER_OFF,
            WHY_LATELY,
            WHY_NO_WORDS,
            WHY_NONE,
            WHY_OFF,
            not_shown,
            why_not,
        )
        from ....services.feelings import picker
        from ....services.feelings.context import context_of

        words = (state.get("user_text") or "").strip()
        prefs = self.prefs.current
        conversation_id = int(state.get("chat_channel_id") or 0)

        async def reacted(reaction: dict[str, Any] | None, reasons: dict[str, dict[str, Any]], otherwise: str) -> None:
            await on(GRAPH_REACTION_COMPLETED, {
                "inbound_id": state.get("inbound_id", ""),
                "chat_channel_id": conversation_id,
                "reaction": reaction,
                "not_shown": not_shown(reaction, reasons, REACTION_PARTS, otherwise),
            })

        if prefs is None:
            observe(decision=("skipped", "no_preferences"))
            return
        switches = prefs.feelings
        feeling, action = bool(switches.react_feeling), bool(switches.react_action)
        if not state.get("reacts") or not words:
            # "reacts" is the character's feelings and the two switches together
            why = WHY_NO_WORDS if state.get("reacts") else WHY_CHARACTER_OFF if feeling or action else WHY_OFF
            observe(decision=("skipped", why))
            await reacted(None, {}, why)
            return
        reasons = {part: why_not(WHY_OFF) for part, on in ((FEELING_PART, feeling), (ACTION_PART, action)) if not on}
        if action and conversation_id:
            # Kept rare with the replies' actions (one count): not even asked when one went lately
            recent = await asyncio.to_thread(acted_before, Path(self.services.workspace_path), conversation_id,
                                             action_rows(int(switches.action_every)))
            if any(e and e.get("action") for e in recent):
                action = False
                reasons[ACTION_PART] = why_not(WHY_LATELY)
        if not feeling and not action:
            observe(decision=("skipped", "action_lately"))
            await reacted(None, reasons, WHY_OFF)
            return
        # Who Hiro and the person are, and the conversation before this message (Michel, Dec 18, 2026)
        user_id = state.get("data_user_id")
        try:
            context = await asyncio.to_thread(
                context_of, Path(self.services.workspace_path), conversation_id=conversation_id or None,
                user_id=int(user_id) if user_id is not None else None,
                character_id=str(state.get("character_id") or ""), leave_out=str(state.get("inbound_id") or ""),
                user_name=str(prefs.memory.user_name or ""))
        except Exception:  # the pick goes on from the words alone; logged
            log.error("❌ Reaction: its context couldn't be read — picked from the words alone", exc_info=True)
            context = None
        picked = await picker.pick_reaction(Path(self.services.workspace_path), prefs, words, context,
                                            feeling=feeling, action=action)
        reaction = picked.shown
        await reacted(reaction, {**reasons, **picked.reasons}, WHY_NONE)
        if reaction is None:
            observe(decision=("none", "not_picked"))
            return
        observe(decision=("reacted", reaction.get("feeling") or "action"), output=str(reaction))


__all__ = ["ReactionNodes"]
