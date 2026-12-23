"""What every turn of Hiro's runs under, a reply or a wake's initiation turn.

One place sets it up and takes it down, so the two ways into a turn can't drift apart:

- **its run in the ledger** (``RunAccumulator``, ``current_run``): the turn's nodes fold into one run row;
- **the person its AI calls are filed under** (``usage_person``);
- **the rights its tools are held to** (``rights.begin``): the person the turn is for;
- **the clock its model calls share** (``backups.clock``): the turn's time limit, which every try takes its share of;
- **the web addresses its chat holds** (``shown.begin``): what its web tools may open;
- **the skills of its conversation** (``loaded.begin``): those in use before the turn, then what the turn reads and
  leaves (``skills``), which a reply's end writes in the skills' record. A wake's (``wake``) are never written. The
  same set holds what a look up reads by: the turn's character, and the messages its history left out.

``begin`` and ``end`` bracket the turn; ``close_run`` writes the run's row and lets its ledger place go.
"""

from __future__ import annotations

import asyncio
from contextvars import Token
from typing import Any

from hiro_memory.ledger import LedgerSink, RunAccumulator, current_run

from ...services.ai_ask import backups
from ...services.ai_ask.gate import usage_person
from ...services.skills import loaded
from ...services.web import shown
from ...tools import rights
from ...tools.rights import Acting


class TurnScope:
    """One turn's run record, spender, rights, clock, skills and web addresses (module notes)."""

    def __init__(self, *, sink: LedgerSink | None, run_id: str, person_id: str, acting: Acting,
                 deadline: asyncio.Timeout, inbound_id: str = "", chat_channel_id: int = 0, device_id: str = "",
                 user_id: str = "", character_id: str = "", wake: bool = False) -> None:
        self.run_id = run_id
        # None with no ledger sink: the turn runs all the same, with no run row
        self.accumulator = (
            RunAccumulator(sink=sink, run_id=run_id, inbound_id=inbound_id, chat_channel_id=chat_channel_id,
                           device_id=device_id, user_id=user_id, character_id=character_id)
            if sink is not None else None
        )
        self._person_id = person_id
        self._acting = acting
        self._deadline = deadline
        # The skills in use in the turn's conversation, and those the turn reads and leaves
        self.skills = loaded.TurnLoads(wake=wake, character_id=character_id)
        self._web = shown.TurnWeb(acting.workspace_path, chat_channel_id)
        self._tokens: tuple[Token[Any] | None, Token[str], Any, Token[Any], Token[Any], Token[Any]] | None = None

    def begin(self) -> "TurnScope":
        """From here, the turn's work runs under its run, its person, their rights, its clock, its skills and its
        chat's web addresses."""
        self._tokens = (
            current_run.set(self.accumulator) if self.accumulator is not None else None,
            usage_person.set(self._person_id),
            rights.begin(self._acting),
            backups.clock.set(self._deadline),
            loaded.begin(self.skills),
            shown.begin(self._web),
        )
        return self

    def end(self) -> None:
        """Put back what was before ``begin``."""
        if self._tokens is None:
            return
        run, person, acting, clock, skills, web = self._tokens
        self._tokens = None
        if run is not None:
            current_run.reset(run)
        usage_person.reset(person)
        rights.end(acting)
        backups.clock.reset(clock)
        loaded.end(skills)
        shown.end(web)

    def close_run(self, run_row: dict[str, str]) -> None:
        """Write the turn's run row and let its ledger place go; nothing with no ledger sink."""
        if self.accumulator is None:
            return
        self.accumulator.sink.write_run_row(self.accumulator, **run_row)
        self.accumulator.sink.evict_run(self.run_id)
