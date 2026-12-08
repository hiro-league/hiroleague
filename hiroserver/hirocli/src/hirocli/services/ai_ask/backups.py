"""A job's model and its AI profile's backups, inside one time budget (Ground B, "Hiro's turn and memory").

An app's ask already moves to the profile's fallback when a model fails or times out (``runner.py``). Hiro's own
calls (a chat turn's model, the reminder agent, Hiro speaking first) ran on one model only: a slow provider waited out
its own timeout and retries (minutes) past the turn's limit, and a quick provider error ended the turn.

``WithBackups`` holds the model the job resolved to and the usable profiles after it in that profile's fallback chain.
Its ``ainvoke`` tries them in order:

- **One clock.** The time left comes from the clock of the work it runs in (``clock``: a chat turn's time limit, or a
  limit of its own); it never stretches for a backup.
- **A try's share** is what is left of the clock divided by the tries still possible: this one and the backups after
  it. The share bounds the whole try, the provider's own retries included. The last try has no share of its own: the
  clock itself ends it, so the work ends the way it would with one model (a turn's "took too long").
- **Moving on.** A try that fails, or runs past its share, moves to the next backup whose model is usable and whose
  profile is under its AI limit. A try that fails at once leaves the backups more time. A different model is no repeat
  of a paid call, as for an app's ask.
- **Every round is checked.** Each call checks each try's profile as it comes up, the first one's too: a turn whose
  profile reached its limit in an earlier round moves to a backup under its limit. With every one at its limit,
  ``GateLimitReached`` names them, and the turn stops with those words.

LangChain's ``with_fallbacks`` has no wait per try, so it can't keep a budget; this is that, with one.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger

from .gate import GateLimitReached

log = Logger.get("AI.BACKUPS")

# The clock of the work a model call runs in: a chat turn's ``asyncio.timeout`` (its time limit, then the after-reply
# limit), or a limit of its own. None: no clock, each try waits as its provider's own timeout says.
clock: ContextVar[asyncio.Timeout | None] = ContextVar("hiro_ai_clock", default=None)

# Where the model that answered is written on its reply (``response_metadata``), so the run's ledger names it.
ANSWERED_BY = "hiro_answered_by"


@dataclass(frozen=True)
class Try:
    """One model the job may run on: its AI profile, and the chat model built for it (through the AI gate)."""

    profile_id: str
    label: str
    model_id: str
    kind: str  # "api" or "local", for the profile's limits
    profile: Any
    model: Any


def seconds_left() -> float | None:
    """The time left on the current clock, in seconds; None with no clock (or one that is off)."""
    current = clock.get()
    when = current.when() if current is not None else None
    if when is None:
        return None
    return max(0.0, when - asyncio.get_running_loop().time())


def share_of(left: float | None, tries_after: int) -> float | None:
    """A try's share of the time ``left``: split evenly between it and the tries after it. The last try has none
    (the clock ends it); with no clock, none."""
    if left is None or tries_after <= 0:
        return None
    return left / (tries_after + 1)


@asynccontextmanager
async def within(seconds: float) -> AsyncIterator[None]:
    """A limit of its own for work outside a turn (Hiro speaking first): its model calls take their shares from it,
    and TimeoutError ends the work at the limit."""
    async with asyncio.timeout(seconds) as limit:
        token = clock.set(limit)
        try:
            yield
        finally:
            clock.reset(token)


class WithBackups:
    """The job's model, then its profile's usable backups, tried within the clock (module notes).

    It stands where the chat model stood: ``bind_tools`` and ``ainvoke`` as a LangChain chat model has them, and
    ``map`` for anything else built on each model (a structured answer)."""

    def __init__(self, tries: list[Try], *, limited: Callable[[Try], str | None] | None = None,
                 what: str = "Hiro") -> None:
        if not tries:
            raise ValueError("WithBackups needs at least one model")
        self.tries = tries
        self._limited = limited
        self._what = what

    def map(self, build: Callable[[Any], Any]) -> "WithBackups":
        """The same tries, each model passed through ``build`` (bound to tools, asked for a structured answer)."""
        return WithBackups([replace(t, model=build(t.model)) for t in self.tries], limited=self._limited,
                           what=self._what)

    def bind_tools(self, tools: Any, **kwargs: Any) -> "WithBackups":
        return self.map(lambda model: model.bind_tools(tools, **kwargs))

    async def ainvoke(self, inputs: Any, config: Any = None, **kwargs: Any) -> Any:
        passed: list[str] = []
        last_error: BaseException | None = None
        for index, attempt in enumerate(self.tries):
            if self._limited is not None:
                why = await asyncio.to_thread(self._limited, attempt)
                if why:
                    passed.append(f"{attempt.label}: {why}")
                    continue
            tries_after = len(self.tries) - index - 1
            share = share_of(seconds_left(), tries_after)
            started = time.perf_counter()
            try:
                async with asyncio.timeout(share) as limit:
                    reply = await attempt.model.ainvoke(inputs, config, **kwargs)
            except TimeoutError as exc:
                if not limit.expired() or tries_after == 0:
                    raise  # the clock itself, or the provider's own timeout on the last try
                last_error = exc
                passed.append(f"{attempt.label}: no answer within its {share:.0f} s")
                log.warning(
                    f"⚠️ AI: {attempt.label} took past its share — {self._what} tries its backup",
                    profile=attempt.profile_id, model=attempt.model_id, share_s=round(share or 0, 1),
                    elapsed_ms=int((time.perf_counter() - started) * 1000),
                )
                continue
            except Exception as exc:
                if tries_after == 0:
                    raise  # nothing left to try: the work fails as with one model
                last_error = exc
                passed.append(f"{attempt.label}: {type(exc).__name__}")
                log.warning(
                    f"⚠️ AI: {attempt.label} failed — {self._what} tries its backup",
                    profile=attempt.profile_id, model=attempt.model_id, error_type=type(exc).__name__,
                    error=str(exc), elapsed_ms=int((time.perf_counter() - started) * 1000),
                )
                continue
            if passed:
                log.info(
                    f"✅ AI: answered by the backup {attempt.label} — {self._what}",
                    profile=attempt.profile_id, model=attempt.model_id, passed_over=passed,
                    elapsed_ms=int((time.perf_counter() - started) * 1000),
                )
            _mark_answered_by(reply, attempt.model_id)
            return reply
        if last_error is None:
            # Every try was passed over at its limit: a refusal, as the gate's own (module notes)
            raise GateLimitReached(f"The AI limit is used — {'; '.join(passed)}", "; ".join(passed))
        # Every try after one that failed or ran out was passed over at its limit
        raise BackupsPassedOver(passed) from last_error


class BackupsPassedOver(RuntimeError):
    """Every model after one that failed was passed over (at its limit)."""

    def __init__(self, passed: list[str]) -> None:
        super().__init__("No model could answer: " + "; ".join(passed))
        self.passed = passed


def _mark_answered_by(reply: Any, model_id: str) -> None:
    metadata = getattr(reply, "response_metadata", None)
    if isinstance(metadata, dict):
        metadata[ANSWERED_BY] = model_id


def job_tries(workspace_path: Path, resolved: Any, use: str, *, prefs: Any, credential_store: Any = None,
              workspace_id: str | None = None) -> list[Try]:
    """The model ``resolved`` names, then the usable profiles after its profile in that profile's fallback chain, each
    built through the AI gate for ``use`` (blocking: a provider client is set up). A model with no profile (a job's
    preset) has no backups. A backup whose model can't be built is left out with a warning."""
    from ...domain.preferences.models_ai import ai_fallback_chain
    from ...domain.preferences.resolvers import model_kind, profile_model_available, resolved_from_profile
    from .gate import chat_model_for

    def built(r: Any) -> Any:
        return chat_model_for(workspace_path, r, use, workspace_id=workspace_id, credential_store=credential_store)

    profiles = prefs.ai.profiles
    first_profile = profiles.get(resolved.profile_id) if resolved.profile_id else None
    tries = [Try(resolved.profile_id, resolved.profile_name or resolved.model_id, resolved.model_id,
                 model_kind(resolved.model_id), first_profile, built(resolved))]
    if not resolved.profile_id or credential_store is None:
        return tries
    for pid in ai_fallback_chain(profiles, resolved.profile_id)[1:]:
        profile = profiles[pid]
        if profile.is_plan or not profile_model_available(profile.model, credential_store):
            continue
        backup = resolved_from_profile(pid, profile)
        try:
            tries.append(Try(pid, profile.label, backup.model_id, model_kind(backup.model_id), profile, built(backup)))
        except ValueError as exc:
            log.warning(f"⚠️ AI: the backup {profile.label} can't be built — left out", profile=pid,
                        model=backup.model_id, error=str(exc))
    return tries


def limits_of(workspace_path: Path, job: str) -> Callable[[Try], str | None]:
    """Why a backup can't run now (its profile at its AI limit), in words; None when it can (blocking: reads usage)."""
    from .usage import JobLimits

    limits = JobLimits(workspace_path, job)

    def limited(attempt: Try) -> str | None:
        return limits(attempt.profile_id, attempt.profile, attempt.kind) if attempt.profile is not None else None

    return limited
