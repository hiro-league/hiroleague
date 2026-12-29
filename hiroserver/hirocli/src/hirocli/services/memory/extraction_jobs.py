"""Memory extraction as a job (Hiro Row 1 - Mind B), on the job table beside a conversation's memory save.

- **Each turn sets its conversation's job** (:func:`after_turn`, from the memory step): due now once
  ``memory.person.extraction_turns`` exchanges wait past the bookmark, else for when the conversation will have been
  quiet ``memory.extraction.idle_flush_hours``, so a conversation that stops is read whatever it holds.
- **A run** (:meth:`MemoryExtractions.run`) reads the exchanges past the bookmark, asks memory extraction for its
  edits in one AI call (``extraction.py``), and hands them to ``person_memory.apply``, which writes them and moves the
  bookmark in one transaction. It is given the skills with their keep lines, the facts under them, the items on the
  person's mind and those that are over and still kept, the skills' questions that still wait and the uses that touch
  the exchanges: its edits file each fact under the skill it fits,
  whichever was in use, end the questions the person answered or refused, keep the new ones, and say where each use
  stands. A skill switched off, or one whose file is gone, is in none of it, nothing new is kept for it, and what is
  kept there already stays. It keeps the run for the
  Events page (``mind_records.extraction_run``).
- **A failed AI call** leaves the bookmark where it is: the job counts the failure and reads the same exchanges
  again. It is allowed :data:`ALLOWED` failures: on its last try the exchanges are passed over, so the conversation's
  later ones are read. The long-term write is a job of its own and is never held back.
- **No model to run now, an AI limit used, or remembering switched off** is no failure: the job asks for a later time.
- **A conversation's first bookmark** is set just before the turn that sets it: its older history isn't read.
- **One run at a time per person and character,** so two conversations of one person never add the same thing twice.
- **The daily sweep** (the part's own repeating job) removes the short-term items that have been over (closed, past
  their day or left) for longer than the owner keeps them (``memory.person.over_kept_days``).

It runs while remembering facts about people is on (``memory.person.enabled``). It writes the core's own tables and needs
no memory graph, so long-term memory's switches (``memory.enabled``, ``memory.extraction.enabled``) don't reach it.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story
from hiro_commons.one_at_a_time import OneAtATime
from hiro_commons.timestamps import parse_iso8601_utc, utc_iso, utc_now

from ...domain import mind_records, person_memory, skill_records, skill_uses, wake_ups
from ...domain.jobs_view import JobDetails
from ...domain.memory_ingest_cursor import (
    EXTRACTION_PART,
    EXTRACTION_WHAT,
    SWEEP_PURPOSE,
    SWEEP_WHAT,
    channel_of_save,
    get_read_to,
    last_message_at,
    save_purpose,
    set_read_to,
)
from ...domain.message_marks import BY_HIRO, emojis_in
from ...domain.message_store import COMPLETED, _sync_list
from ...domain.wake_ups import Job
from ...runtime import stories
from ...runtime.scheduler import JobFailed, JobRun, Later
from ..ai_ask.gate import noting_calls
from . import extraction
from .extraction import ExtractionError, Said
from ..skills import registry
from ..skills.loaded import start_stamp
from .windowed_ingest import _is_user, ordered_turns, speakers

log = Logger.get("SVC.MEMORY.EXTRACTION_JOBS")

PART = EXTRACTION_PART
# The same exchanges are read this many times (each try pays its AI call), then passed over
ALLOWED = 3
# An AI limit used, no model to run now, or remembering switched off: looked at again within the hour, as a memory save
LIMIT_WAIT = timedelta(hours=1)
OFF_WAIT = timedelta(hours=1)
SWEEP_EVERY = timedelta(days=1)
FAILED_WORDS = "A part of the conversation couldn't be read for what Hiro knows"

# One run at a time per person and character: each reads the two memories as they stand, then edits them
_runs = OneAtATime()


def _idle(idle_hours: Any) -> timedelta:
    return timedelta(hours=max(1, int(idle_hours or 12)))


def _on(memory_prefs: Any) -> bool:
    """Whether memory extraction runs: its own switch. A fix: it followed long-term memory's, so with that off Hiro
    remembered nothing of anyone, though it needs no memory graph."""
    return bool(getattr(getattr(memory_prefs, "person", None), "enabled", False))


def _house_day(moment: datetime) -> str:
    """A moment's day as the house means it (the server's own zone)."""
    return moment.astimezone().date().isoformat()


def to_read(rows: list[dict[str, Any]], *, quiet: bool) -> list[dict[str, Any]]:
    """Of a conversation's rows past the bookmark, the ones to read now, in order (``ordered_turns``): through the
    last of the person's messages that Hiro answered, with its replies. A message still waiting for its reply is left
    for the next run. Once the conversation is ``quiet``, all of them: what Hiro said on his own after the person's
    last message (a start nobody answered, a reminder) is read too, so the days Hiro spoke of a thing are counted
    even when the person never writes back (Mind B, phase 9)."""
    turns = ordered_turns(rows)
    if quiet:
        return turns
    end = 0
    for at, row in enumerate(turns):
        if not _is_user(row):
            continue
        following = at + 1
        while following < len(turns) and not _is_user(turns[following]) and _replies_to(turns[following], row):
            following += 1
        if quiet or following > at + 1 or _answered_by_emoji(row):
            end = following
    return turns[:end]


def _replies_to(row: dict[str, Any], message: dict[str, Any]) -> bool:
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    return bool(meta.get("in_reply_to")) and str(meta.get("in_reply_to")) == str(message.get("external_id") or "")


def _answered_by_emoji(row: dict[str, Any]) -> bool:
    """Whether Hiro answered a message with an emoji alone: its turn has ended, and no reply of his follows it. While
    the turn runs, the emoji may go before its words."""
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    agent = meta.get("agent") if isinstance(meta.get("agent"), dict) else {}
    return agent.get("status") == COMPLETED and bool(emojis_in(meta).get(BY_HIRO))


def exchanges_in(turns: list[dict[str, Any]]) -> int:
    """How many exchanges a read holds: the person's messages in it."""
    return sum(1 for row in turns if _is_user(row))


def answers_a_start(turns: list[dict[str, Any]]) -> bool:
    """Whether a read holds the person's answer to a conversation Hiro started (a message with the stamp of a
    start, then something the person said): that answer is read at once, whatever the count of exchanges."""
    started = False
    for row in turns:
        if _is_user(row):
            if started:
                return True
        elif start_stamp(row) is not None:
            started = True
    return False


def _pending(workspace_path: Path, channel_id: int) -> list[dict[str, Any]] | None:
    """The conversation's rows past memory extraction's bookmark; None when it has never been set (blocking)."""
    at = get_read_to(workspace_path, channel_id)
    if at is None:
        return None
    return _sync_list(workspace_path, channel_id, after=str(at.get("last_read_at") or ""),
                      after_id=str(at.get("last_read_id") or ""), limit=None)


def _first_bookmark(workspace_path: Path, channel_id: int, message_id: str) -> None:
    """A conversation's first bookmark: just before the turn's own message, so its older history isn't read (as the
    long-term write's first watermark)."""
    rows = _sync_list(workspace_path, channel_id, limit=None)
    ids = [str(r.get("external_id") or "") for r in rows]
    at = ids.index(message_id) if message_id in ids else len(rows) - 1
    prior = rows[at - 1] if at >= 1 else None
    set_read_to(workspace_path, channel_id, last_read_id=str(prior.get("external_id") or "") if prior else "",
                last_read_at=str(prior.get("created_at") or "") if prior else "")


def after_turn(workspace_path: Path, channel_id: int, memory_prefs: Any, *, message_id: str = "") -> None:
    """A turn ended: its conversation's extraction job is due now when enough exchanges wait, else when the
    conversation will have been quiet. ``message_id`` is the turn's own message (blocking: call it off the loop)."""
    if not _on(memory_prefs):
        return
    purpose = save_purpose(channel_id)
    job = wake_ups.get(workspace_path, PART, purpose)
    if job is not None and job.failures > 0:
        return  # its job is trying the same exchanges again: set anew, its tries would start afresh
    rows = _pending(workspace_path, channel_id)
    if rows is None:
        _first_bookmark(workspace_path, channel_id, message_id)
        rows = _pending(workspace_path, channel_id) or []
    reading = to_read(rows, quiet=False)
    waiting = exchanges_in(reading)
    turns = int(getattr(getattr(memory_prefs, "person", None), "extraction_turns", 8))
    now = utc_now()
    # An answer to a conversation Hiro started is read at once: what the person said to it is what it was for
    at_once = waiting >= turns or answers_a_start(reading)
    at = now if at_once else now + _idle(getattr(memory_prefs.extraction, "idle_flush_hours", 12))
    wake_ups.set_job(workspace_path, PART, purpose, at, what=EXTRACTION_WHAT, data={"channel": int(channel_id)})


def plan_sweep(workspace_path: Path) -> None:
    """The part's daily sweep, set once: from then on it repeats by itself (blocking)."""
    if wake_ups.get(workspace_path, PART, SWEEP_PURPOSE) is None:
        wake_ups.set_job(workspace_path, PART, SWEEP_PURPOSE, utc_now(), every_s=int(SWEEP_EVERY.total_seconds()),
                         what=SWEEP_WHAT)


def _said(turns: list[dict[str, Any]], person: str, character: str) -> list[Said]:
    return [Said(person if _is_user(r) else character, parse_iso8601_utc(str(r.get("created_at") or "")).astimezone(),
                 " ".join(str(r.get("body") or "").split())) for r in turns]


def _summary(done: list[dict[str, str]]) -> str:
    """What a run changed, in a few words: "2 facts, 1 item, 1 question, 3 spoken of", "nothing new"."""
    facts = sum(1 for d in done if d["kind"] in (person_memory.FACT_ADDED, person_memory.FACT_CHANGED))
    items = sum(1 for d in done if d["kind"] in (person_memory.ITEM_ADDED, person_memory.ITEM_CHANGED,
                                                  person_memory.ITEM_CLOSED))
    left = sum(1 for d in done if d["kind"] == person_memory.ITEM_LEFT)
    asks = sum(1 for d in done if d["kind"] in (person_memory.ASK_ANSWERED, person_memory.ASK_REFUSED,
                                                 person_memory.ASK_WAITING))
    spoken = sum(1 for d in done if d["kind"] in (person_memory.PERSON_SPOKE_OF, person_memory.CHARACTER_SPOKE_OF))
    said = [f"{n} {word}{'' if n == 1 else 's'}"
            for n, word in ((facts, "fact"), (items, "item"), (asks, "question")) if n]
    if spoken:
        said.append(f"{spoken} spoken of")
    if left:
        said.append(f"{left} left")
    return ", ".join(said) or "nothing new"


def _skills_did(workspace_path: Path, *, channel_id: int, user_id: int, character_id: str, since: str,
                until: str) -> tuple[list[registry.Skill], list[skill_records.Entry], list[skill_uses.SkillUse]]:
    """The skills Hiro has, with their questions to the person that wait for an answer and their uses in this chat
    that touch the exchanges read, but those a switch ended: nothing new is kept of them (blocking)."""
    skills = registry.for_hiro(workspace_path)
    ids = {s.id for s in skills}
    asks = skill_records.entries(workspace_path, user_id, character_id, open_only=True)
    uses = skill_uses.touching(workspace_path, channel_id, character_id, since, until)
    return skills, [a for a in asks if a.skill in ids], [u for u in uses if u.skill in ids and u.how != skill_uses.OFF]


def _kept_under(skills: list[registry.Skill], off: set[str], named: str, otherwise: str) -> str:
    """The skill something the run gives is kept under: the one it names, of ``skills``, else ``otherwise``; "" when
    that one is switched off, before the run or (``off``) while it asked. Pure."""
    found = registry.find(skills, named)
    skill = found.id if found is not None else otherwise
    return "" if skill in off else skill


class MemoryExtractions:
    """The memory extraction part of the runner, over the workspace's preferences."""

    def __init__(self, workspace_path: Path, preferences: Callable[[], Any]) -> None:
        self._workspace_path = workspace_path
        self._preferences = preferences

    async def run(self, run: JobRun) -> Later | None:
        """The runner's call: the daily sweep, or one conversation's extraction."""
        path = self._workspace_path
        now = utc_now()
        if run.purpose == SWEEP_PURPOSE:
            kept = int(self._preferences().memory.person.over_kept_days)
            gone = await asyncio.to_thread(person_memory.sweep, path, _house_day(now), kept)
            if gone:
                log.info(f"Memory: {gone} short-term item(s) over for more than {kept} days removed", removed=gone)
            return None
        channel_id = channel_of_save(run.purpose)
        if channel_id is None:
            log.warning("⚠️ Memory extraction: a job for no conversation — dropped", purpose=run.purpose)
            return None
        prefs = getattr(self._preferences(), "memory", None)
        if not _on(prefs):
            log.info("Memory extraction: remembering facts about people is switched off — the conversation waits", channel=channel_id)
            return Later(now + OFF_WAIT)

        from ...domain.conversation_channel import _get_channel_by_id

        channel = await asyncio.to_thread(_get_channel_by_id, path, channel_id)
        if channel is None:  # deleted: nothing to read
            return None
        user_id, person, character = await asyncio.to_thread(
            speakers, path, channel, (getattr(prefs, "user_name", "") or "").strip())
        async with _runs.hold((user_id, channel.character_id)):
            return await self._read(run, channel, prefs, user_id, person or "User", character, now)

    async def _read(self, run: JobRun, channel: Any, prefs: Any, user_id: int, person: str, character: str,
                    now: datetime) -> Later | None:
        path, channel_id = self._workspace_path, int(channel.id)
        rows = await asyncio.to_thread(_pending, path, channel_id)
        last = await asyncio.to_thread(last_message_at, path, channel_id)
        if not rows or not last:  # never set, or nothing past the bookmark
            return None
        quiet_at = parse_iso8601_utc(last) + _idle(getattr(prefs.extraction, "idle_flush_hours", 12))
        quiet = quiet_at <= now
        turns = to_read(rows, quiet=quiet)
        if not quiet and exchanges_in(turns) < (1 if answers_a_start(turns) else int(prefs.person.extraction_turns)):
            # too few yet: read once the conversation has been quiet
            await asyncio.to_thread(self._wait_until, channel_id, quiet_at)
            return None
        if not turns:
            return None
        # The bookmark goes to the person's last message read: its replies are left out of the next read by their
        # own mark (``ordered_turns``), and what Hiro said on his own after it is read with the exchange that follows.
        # Quiet, everything was read, Hiro's own last messages included: the bookmark goes past them.
        last_read = turns[-1] if quiet else next(r for r in reversed(turns) if _is_user(r))
        bookmark = person_memory.Bookmark(channel_id, str(last_read.get("external_id") or ""),
                                          str(last_read.get("created_at") or ""))
        said = _said(turns, person, character)
        today = _house_day(now)
        # The items that are over and still kept come after the ones on the person's mind: what the person says of one
        # changes it, where a run that didn't see it made a second item
        items = [*await asyncio.to_thread(person_memory.items, path, user_id, channel.character_id, today),
                 *await asyncio.to_thread(person_memory.over, path, user_id, channel.character_id, today)]
        # What the skills did with the person: the questions that still wait, and the uses in these exchanges
        skills, asks, uses = await asyncio.to_thread(
            _skills_did, path, channel_id=channel_id, user_id=user_id, character_id=channel.character_id,
            since=str(turns[0].get("created_at") or ""), until=str(turns[-1].get("created_at") or ""))
        # The facts of a skill Hiro doesn't have now (switched off, or its file taken away) stay where they are, unread
        known = await asyncio.to_thread(person_memory.about, path, user_id, channel.character_id)
        groups = [g for g in known if g.skill in {s.id for s in skills}]
        started = time.perf_counter()
        count = exchanges_in(turns)
        # A quiet read can hold only what Hiro said on his own: a start nobody answered
        read_words = f"{count} exchange(s)" if count else f"{character}'s message(s) with no answer"
        calls: list[Any] = []
        with stories.started(stories.MEMORY_EXTRACTION, "memory.extraction_run", area="MEMORY",
                             title=f"{person}: reading {read_words}", exchanges=count):
            try:
                with noting_calls() as calls:
                    edits = await extraction.ask(path, person=person, character=character, today=now.astimezone(),
                                                 groups=groups, items=items, said=said, asks=asks, uses=uses,
                                                 skills=skills)
            except ExtractionError as exc:
                if exc.waits:  # the call wasn't made: no failure, the same exchanges later
                    story.retitle(f"{person}: not read, {exc.words}")
                    return Later(now + (LIMIT_WAIT if exc.limit else OFF_WAIT))
                if run.job.failures + 1 < ALLOWED:
                    story.retitle(f"{person}: {read_words} not read, tried again")
                    await self._record(now, channel, user_id, person, started, calls, "failed", said, [])
                    raise JobFailed(FAILED_WORDS) from exc
                # Its last try: the exchanges are passed over, so the conversation's later ones are read
                await asyncio.to_thread(set_read_to, path, channel_id, last_read_id=bookmark.last_read_id,
                                        last_read_at=bookmark.last_read_at)
                story.retitle(f"{person}: {read_words} passed over after {ALLOWED} tries")
                log.warning(f"⚠️ Memory extraction: {read_words} of {person}'s passed over after {ALLOWED} "
                            "tries — nothing kept from them", channel=channel_id, exchanges=count)
                await self._record(now, channel, user_id, person, started, calls, "passed over", said, [])
            else:
                off = await asyncio.to_thread(registry.switched_off, path)
                done = await asyncio.to_thread(
                    person_memory.apply, path, user_id, channel.character_id, edits,
                    day=_house_day(said[-1].at), since=_house_day(said[0].at), today=today,
                    size=int(prefs.person.short_term_size),
                    most_new=int(prefs.person.new_items_per_run), bookmark=bookmark,
                    # A skill with no keep line remembers nothing of its own: a fact named for it goes where one that
                    # fits no skill does
                    fact_skill=partial(_kept_under, [s for s in skills if s.keep], off),
                    ask_skill=partial(_kept_under, skills, off), names={s.id: s.name for s in skills},
                    asked_at=utc_iso(said[-1].at))
                summary = _summary(done)
                story.retitle(f"{person}: {summary}")
                log.info(f"✅ Memory extraction: {read_words} read for {person}: {summary}",
                         channel=channel_id, exchanges=count, edits=len(done),
                         not_applied=sum(1 for d in done if d["kind"] == person_memory.NOT_APPLIED))
                await self._record(now, channel, user_id, person, started, calls, summary, said, done,
                                   given=extraction.given(groups, items, asks, person=person,
                                                                  character=character, today=now.astimezone(), skills=skills))
        if not quiet and len(turns) < len(ordered_turns(rows)):  # what is left waits for the conversation to go quiet
            await asyncio.to_thread(self._wait_until, channel_id, quiet_at)
        return None

    def _wait_until(self, channel_id: int, at: datetime) -> None:
        wake_ups.set_job(self._workspace_path, PART, save_purpose(channel_id), at, what=EXTRACTION_WHAT,
                         data={"channel": int(channel_id)})

    async def _record(self, now: datetime, channel: Any, user_id: int, person: str, started: float, calls: list[Any],
                      outcome: str, said: list[Said], done: list[dict[str, str]],
                      given: dict[str, Any] | None = None) -> None:
        """Keep the run for the Events page (never fails: a failed write is one warning)."""
        await asyncio.to_thread(
            mind_records.safely, "a memory extraction run", mind_records.extraction_run, self._workspace_path,
            at=now, user_id=user_id, character_id=channel.character_id, person=person, channel_id=int(channel.id),
            took_ms=int((time.perf_counter() - started) * 1000), ai=mind_records.ai_of(calls), outcome=outcome,
            story_id=story.current_id() or "",
            exchanges=[{"who": s.who, "at": mind_records.stamp(s.at), "words": s.words} for s in said], edits=done,
            given=given,
        )


def describe(workspace_path: Path) -> Callable[[Job], JobDetails]:
    """How the Background work page shows the part's jobs: a conversation's with a link to Chats."""

    def details(job: Job) -> JobDetails:
        from ...domain.conversation_channel import _get_channel_by_id

        channel_id = channel_of_save(job.purpose)
        if channel_id is None:
            return JobDetails(title=SWEEP_WHAT if job.purpose == SWEEP_PURPOSE else "")
        channel = _get_channel_by_id(workspace_path, channel_id)
        name = channel.name if channel is not None else f"#{channel_id} (deleted)"
        return JobDetails([("Conversation", name)], "/chats", f'Read "{name}" for what Hiro knows')

    return details


__all__ = ["ALLOWED", "PART", "MemoryExtractions", "after_turn", "describe", "exchanges_in", "plan_sweep", "to_read"]
