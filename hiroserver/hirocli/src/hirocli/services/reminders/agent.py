"""The reminder agent (Hiro Row 1 - Mind A): the reminder system's own AI. It writes a reminder from Hiro's note,
tells a new one from one the person already has, and reads a person's reminders again at their next look.

One AI call each time, the "Reminder agent" job (``reminders.agent_profile``, falling back to Hiro's chat profile),
through the AI gate, with structured output. Its prompt is in three editable parts: the shared one
(``reminders.agent_prompt``), then the case's own (``reminders.note_prompt`` or ``reminders.look_prompt``):

- **add or change** (:func:`ask`): given the person, now, the note, what Hiro asks and the person's open reminders
  nearest the note; its answer is one of four outcomes (:class:`AgentAnswer`).
- **a next look** (:func:`look`): given the person, now, and each reminder whose look has arrived with its words, its
  fields and its record; its answer is one outcome per reminder (:class:`LookAnswer`).

It reads no memory and no conversation. What its answers mean for the store is ``service.py``'s and ``keeper.py``'s.
A call that can't be made (no profile, a limit used, the provider failing) or an answer that can't be read is a
:class:`ReminderAgentError` with words for a person; nothing is kept.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, TypeVar

from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story
from pydantic import BaseModel, Field, ValidationError

from ...domain.reminders import (
    LOOK_MOMENTS,
    Closing,
    LookOutcome,
    Reminder,
    ReminderFields,
    ReminderRecord,
    utc_to_house,
)

log = Logger.get("REMINDERS.AGENT")

Outcome = Literal["added", "already_there", "changed", "not_sure"]
Command = Literal["add", "change"]
Answer = TypeVar("Answer", bound=BaseModel)


class AgentAnswer(BaseModel):
    """What the reminder agent decided about a note."""

    outcome: Outcome = Field(description="added, already_there, changed or not_sure")
    reminder_id: int | None = Field(default=None, description="The id of the reminder it means, or null")
    reminder: ReminderFields | None = Field(default=None, description="The whole reminder, for added and changed")
    question: str = Field(default="", description="For not_sure: the one short question Hiro asks the person")


class LookItem(BaseModel):
    """What the reminder agent decided about one reminder at a next look."""

    reminder_id: int = Field(description="The id of the reminder")
    outcome: LookOutcome = Field(description="nothing_yet, check_in, changed or over")
    next_look: str = Field(default="", description="When to read it again, YYYY-MM-DD HH:MM in the house's time, at "
                                                   "one of the look moments; empty = never again")
    check_in_at: str = Field(default="", description="For check_in: when to say it, YYYY-MM-DD HH:MM in the house's "
                                                     "time")
    check_in_note: str = Field(default="", description="For check_in: what Hiro would ask or say, in a sentence")
    reminder: ReminderFields | None = Field(default=None, description="For changed: the whole reminder as it is now "
                                                                      "(its next look is this item's next_look)")
    closing: Closing | None = Field(default=None, description="For over: done, or dropped when it lost its point")
    why: str = Field(default="", description="In a few words, why")


class LookAnswer(BaseModel):
    """What the reminder agent decided at a next look: one item for each reminder it was given."""

    reminders: list[LookItem] = Field(default_factory=list, description="One item per reminder given")


class ReminderAgentError(Exception):
    """The agent gave no answer to use: ``words`` say why, for a person; nothing was kept."""

    def __init__(self, words: str) -> None:
        super().__init__(words)
        self.words = words


# What the agent never reads of a reminder: its bookkeeping, and its status (it is only given open ones)
_NEVER_READ = {"user_id", "created_at", "updated_at", "closed_at", "status"}
# What only a next look acts on: a note's call leaves them out. The aspects are also in the reminder's words, and a
# reminder the note changes is judged again as it is written
_LOOK_ONLY = {"words_behind", "check_in_at", "check_in_note", "aspects"}
# Said once in the text, since a field at its default is left out of each reminder
_LEFT_OUT = ("A field left out of a reminder is empty or at its default (importance medium, asked_by person, "
             "follow_up true, stays_worth 0)")


def _reminder_view(r: Reminder, *, look: bool) -> dict[str, Any]:
    """A reminder as the agent reads it: its id, its words and the fields that hold something, its moments in the
    house's time as the rest of what it reads; what only a next look acts on, only at a look."""
    view = r.model_dump(exclude=_NEVER_READ | (set() if look else _LOOK_ONLY), exclude_defaults=True)
    for key in ("next_look", "check_in_at"):
        if view.get(key):
            view[key] = utc_to_house(view[key])
    return {"id": view.pop("id"), **view}


def _moments_line() -> str:
    return "Moments for a next look: " + ", ".join(LOOK_MOMENTS) + " (the house's time)"


def context_text(*, person: str, now: datetime, command: Command, note: str, reminders: list[Reminder],
                 target: int | None = None) -> str:
    """What the agent is told, besides its prompt: who, when, the note, what Hiro asks, and their open reminders."""
    lines = [
        f"The person: {person}",
        f"Now: {now.strftime('%A %Y-%m-%d %H:%M')} (the house's time)",
        _moments_line(),
        f"What Hiro asks: {command}" + (f" the reminder with id {target}" if target is not None else ""),
        "",
        "The note:",
        note.strip(),
        "",
        f"Their open reminders ({_LEFT_OUT}):" if reminders else "Their open reminders: none",
    ]
    lines += [json.dumps(_reminder_view(r, look=False), ensure_ascii=False) for r in reminders]
    return "\n".join(lines)


def _record_view(record: ReminderRecord) -> dict[str, str]:
    view = {"what": record.what, "when": utc_to_house(record.created_at), "by": record.by_whom}
    if record.moment:
        view["moment"] = utc_to_house(record.moment)
    if record.detail:
        view["detail"] = record.detail
    return view


# What the agent reads of each reminder at a next look (``look_text``), as the Events page says it
LOOK_READS = ("Its words and settings", "Its history", "The date and time now")


def look_text(*, person: str, now: datetime, reminders: list[tuple[Reminder, list[ReminderRecord]]]) -> str:
    """What the agent is told at a next look: who, when, and each reminder whose look has arrived, with its record."""
    lines = [
        f"The person: {person}",
        f"Now: {now.strftime('%A %Y-%m-%d %H:%M')} (the house's time)",
        _moments_line(),
        "What is asked: look",
        "",
        f"The reminders to read again ({_LEFT_OUT}):",
    ]
    for reminder, records in reminders:
        view = _reminder_view(reminder, look=True)
        view["record"] = [_record_view(r) for r in records]
        lines.append(json.dumps(view, ensure_ascii=False))
    return "\n".join(lines)


def _structured_model(workspace_path: Path, schema: type[BaseModel]) -> tuple[Any, str, str]:
    """The job's model, through the AI gate, asked for ``schema`` (blocking: run it off the loop), its id, and the
    words that give the model the answer's form when its mode can't (``""`` otherwise). ReminderAgentError when the
    job has no model to run now."""
    from ...domain.credential_store import CredentialStore
    from ...domain.model_factory import structured_output_method, with_structured_output_compat
    from ...domain.preferences import resolve_job_model
    from ...domain.workspace import workspace_id_for_path
    from ...runtime.preferences_runtime import preferences_runtime_for
    from ..ai_ask import backups
    from ..ai_ask.usage import JobLimits

    wid = workspace_id_for_path(workspace_path)
    if wid is None:
        raise ReminderAgentError("Reminders are off: this workspace has no AI set up.")
    store = CredentialStore(workspace_path, wid)
    limits = JobLimits(workspace_path, "reminders")
    prefs = preferences_runtime_for(workspace_path).current
    resolved = resolve_job_model(prefs, workspace_path, "reminders", workspace_id=wid, credential_store=store,
                                 limits=limits)
    if resolved is None:
        if limits.stopped:
            raise ReminderAgentError(f"Reminders wait: the reminder agent's AI limit is used ({limits.words()}).")
        raise ReminderAgentError("Reminders are off: the reminder agent has no AI profile whose provider is set up.")
    try:
        # The profile's backups follow its model, each try within its share of the turn's clock (Ground B)
        tries = backups.job_tries(workspace_path, resolved, "reminders", prefs=prefs, credential_store=store,
                                  workspace_id=wid)
    except ValueError as exc:
        log.warning("⚠️ Reminders: the reminder agent's model can't be built", model=resolved.model_id,
                    profile=resolved.profile_id, error=str(exc))
        raise ReminderAgentError("Reminders are off: the reminder agent's model can't be used.") from exc
    # The answer's form reaches the model with the call, so the prompt doesn't list it; JSON mode (DeepSeek thinking)
    # never sends it, so it is said in the text there, as the AI ask does (for every try, when one of them needs it)
    form = ""
    if any(structured_output_method(t.model) == "json_mode" for t in tries):
        form = f"\n\nAnswer with JSON only, matching this JSON schema:\n{json.dumps(schema.model_json_schema())}"
    model = backups.WithBackups(tries, limited=backups.limits_of(workspace_path, "reminders"),
                                what="the reminder agent")
    return model.map(lambda m: with_structured_output_compat(m, schema, include_raw=True)), resolved.model_id, form


def _parsed(result: Any, schema: type[Answer]) -> Answer:
    """The answer out of a structured call's result (``include_raw``: a dict with ``parsed``); ValueError when there
    is none to read."""
    parsed = result.get("parsed") if isinstance(result, dict) else result
    if parsed is None:
        raise ValueError(f"no structured answer ({type(result.get('parsing_error')).__name__ if isinstance(result, dict) else 'none'})")
    if isinstance(parsed, schema):
        return parsed
    return schema.model_validate(parsed)


async def _call(workspace_path: Path, schema: type[Answer], text: str, *, person: str, command: str,
                count: int) -> tuple[Answer, str, int]:
    """One call of the agent: its prompt and ``text``, answered as ``schema``. Answers it, the model and the time it
    took (ms); ReminderAgentError when there is none (logged here, once)."""
    from langchain_core.messages import HumanMessage, SystemMessage

    from ...runtime.preferences_runtime import preferences_runtime_for
    from ..ai_ask.gate import GateLimitReached

    # The shared part, then only this case's: a note's call never carries the look's instructions, nor the reverse
    prompts = preferences_runtime_for(workspace_path).current.reminders
    case = prompts.look_prompt if command == "look" else prompts.note_prompt
    prompt = f"{prompts.agent_prompt.rstrip()}\n\n{case}"
    with story.step("reminders.agent", area="REMINDERS", line=False, command=command, compared=count):
        try:
            # Off the loop: resolving reads AI usage for a profile's limits, and building sets a provider client up
            model, model_id, form = await asyncio.to_thread(_structured_model, workspace_path, schema)
        except ReminderAgentError as exc:
            log.warning(f"⚠️ Reminders: nothing kept for {person} — {exc.words}", command=command)
            raise
        started = time.perf_counter()
        try:
            result = await model.ainvoke([SystemMessage(content=prompt), HumanMessage(content=text + form)])
            answer = _parsed(result, schema)
        except GateLimitReached as exc:
            # Expected: the agent's profile, and every backup, reached its AI limit (each call is checked)
            log.warning(f"⚠️ Reminders: nothing kept for {person} — the AI limit is used", command=command,
                        model=model_id, why=exc.why)
            raise ReminderAgentError(f"Reminders wait: the reminder agent's AI limit is used ({exc.why}).") from exc
        except (ValueError, ValidationError) as exc:
            log.warning(f"⚠️ Reminders: the reminder agent's answer can't be read — nothing kept for {person}",
                        command=command, model=model_id, error_type=type(exc).__name__,
                        elapsed_ms=int((time.perf_counter() - started) * 1000))
            raise ReminderAgentError("The reminder agent's answer couldn't be read, so nothing was kept.") from exc
        except Exception as exc:  # the provider failed (a paid call that may have run: not tried again); logged here
            log.warning(f"⚠️ Reminders: the reminder agent's AI call failed — nothing kept for {person}",
                        command=command, model=model_id, error_type=type(exc).__name__, error=str(exc),
                        elapsed_ms=int((time.perf_counter() - started) * 1000))
            raise ReminderAgentError("The reminder agent couldn't be reached, so nothing was kept.") from exc
    return answer, model_id, int((time.perf_counter() - started) * 1000)


async def ask(workspace_path: Path, *, person: str, command: Command, note: str, reminders: list[Reminder],
              now: datetime, target: int | None = None) -> AgentAnswer:
    """The agent's answer about ``note``; ReminderAgentError when there is none (logged here, once)."""
    text = context_text(person=person, now=now, command=command, note=note, reminders=reminders, target=target)
    answer, model_id, elapsed_ms = await _call(workspace_path, AgentAnswer, text, person=person, command=command,
                                               count=len(reminders))
    log.info(f"Reminders: the reminder agent answered {answer.outcome} for {person}", command=command,
             model=model_id, reminder_id=answer.reminder_id, compared=len(reminders), elapsed_ms=elapsed_ms)
    return answer


async def look(workspace_path: Path, *, person: str, reminders: list[tuple[Reminder, list[ReminderRecord]]],
               now: datetime) -> LookAnswer:
    """The agent's reading of the reminders whose next look has arrived; ReminderAgentError when there is none
    (logged here, once)."""
    text = look_text(person=person, now=now, reminders=reminders)
    answer, model_id, elapsed_ms = await _call(workspace_path, LookAnswer, text, person=person, command="look",
                                               count=len(reminders))
    log.info(f"Reminders: the reminder agent read {len(reminders)} reminder(s) again for {person}", command="look",
             model=model_id, answered=len(answer.reminders), elapsed_ms=elapsed_ms)
    return answer
