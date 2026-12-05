"""The reminder agent (Hiro Row 1 - Mind A): the reminder system's own AI. It writes a reminder from Hiro's note, and
tells a new one from one the person already has.

One AI call, the "Reminder agent" job (``reminders.agent_profile``, falling back to Hiro's chat profile), through the
AI gate, with structured output. It is given the person, now, the note, what Hiro asks (add or change) and the
person's open reminders nearest the note; it reads no memory and no conversation. Its answer is one of four outcomes
(:class:`AgentAnswer`); what it means for the store is ``service.py``'s.

A call that can't be made (no profile, a limit used, the provider failing) or an answer that can't be read is a
:class:`ReminderAgentError` with words for a person; nothing is kept.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story
from pydantic import BaseModel, Field, ValidationError

from ...domain.reminders import Reminder, ReminderFields

log = Logger.get("REMINDERS.AGENT")

Outcome = Literal["added", "already_there", "changed", "not_sure"]
Command = Literal["add", "change"]


class AgentAnswer(BaseModel):
    """What the reminder agent decided about a note."""

    outcome: Outcome = Field(description="added, already_there, changed or not_sure")
    reminder_id: int | None = Field(default=None, description="The id of the reminder it means, or null")
    reminder: ReminderFields | None = Field(default=None, description="The whole reminder, for added and changed")
    question: str = Field(default="", description="For not_sure: the one short question Hiro asks the person")


class ReminderAgentError(Exception):
    """The agent gave no answer to use: ``words`` say why, for a person; nothing was kept."""

    def __init__(self, words: str) -> None:
        super().__init__(words)
        self.words = words


def _reminder_view(r: Reminder) -> dict[str, Any]:
    """A reminder as the agent reads it: its id, its words and its fields (not its bookkeeping)."""
    return r.model_dump(exclude={"user_id", "created_at", "updated_at", "closed_at"}, exclude_defaults=False)


def context_text(*, person: str, now: datetime, command: Command, note: str, reminders: list[Reminder],
                 target: int | None = None) -> str:
    """What the agent is told, besides its prompt: who, when, the note, what Hiro asks, and their open reminders."""
    lines = [
        f"The person: {person}",
        f"Now: {now.strftime('%A %Y-%m-%d %H:%M')} (the house's time)",
        f"What Hiro asks: {command}" + (f" the reminder with id {target}" if target is not None else ""),
        "",
        "The note:",
        note.strip(),
        "",
        "Their open reminders:" if reminders else "Their open reminders: none",
    ]
    lines += [json.dumps(_reminder_view(r), ensure_ascii=False) for r in reminders]
    return "\n".join(lines)


def _structured_model(workspace_path: Path) -> Any:
    """The job's model, through the AI gate, asked for :class:`AgentAnswer` (blocking: run it off the loop).
    ReminderAgentError when the job has no model to run now."""
    from ...domain.credential_store import CredentialStore
    from ...domain.model_factory import with_structured_output_compat
    from ...domain.preferences import resolve_job_model
    from ...domain.workspace import workspace_id_for_path
    from ...runtime.preferences_runtime import preferences_runtime_for
    from ..ai_ask.gate import chat_model_for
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
        model = chat_model_for(workspace_path, resolved, "reminders", workspace_id=wid, credential_store=store)
    except ValueError as exc:
        log.warning("⚠️ Reminders: the reminder agent's model can't be built", model=resolved.model_id,
                    profile=resolved.profile_id, error=str(exc))
        raise ReminderAgentError("Reminders are off: the reminder agent's model can't be used.") from exc
    return with_structured_output_compat(model, AgentAnswer, include_raw=True), resolved.model_id


def _parsed(result: Any) -> AgentAnswer:
    """The answer out of a structured call's result (``include_raw``: a dict with ``parsed``); ValueError when there
    is none to read."""
    parsed = result.get("parsed") if isinstance(result, dict) else result
    if parsed is None:
        raise ValueError(f"no structured answer ({type(result.get('parsing_error')).__name__ if isinstance(result, dict) else 'none'})")
    if isinstance(parsed, AgentAnswer):
        return parsed
    return AgentAnswer.model_validate(parsed)


async def ask(workspace_path: Path, *, person: str, command: Command, note: str, reminders: list[Reminder],
              now: datetime, target: int | None = None) -> AgentAnswer:
    """The agent's answer about ``note``; ReminderAgentError when there is none (logged here, once)."""
    from langchain_core.messages import HumanMessage, SystemMessage

    from ...runtime.preferences_runtime import preferences_runtime_for

    prompt = preferences_runtime_for(workspace_path).current.reminders.agent_prompt
    text = context_text(person=person, now=now, command=command, note=note, reminders=reminders, target=target)
    with story.step("reminders.agent", area="REMINDERS", line=False, command=command, compared=len(reminders)):
        try:
            # Off the loop: resolving reads AI usage for a profile's limits, and building sets a provider client up
            model, model_id = await asyncio.to_thread(_structured_model, workspace_path)
        except ReminderAgentError as exc:
            log.warning(f"⚠️ Reminders: nothing kept for {person} — {exc.words}", command=command)
            raise
        started = time.perf_counter()
        try:
            result = await model.ainvoke([SystemMessage(content=prompt), HumanMessage(content=text)])
            answer = _parsed(result)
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
    log.info(f"Reminders: the reminder agent answered {answer.outcome} for {person}", command=command,
             model=model_id, reminder_id=answer.reminder_id, compared=len(reminders),
             elapsed_ms=int((time.perf_counter() - started) * 1000))
    return answer
