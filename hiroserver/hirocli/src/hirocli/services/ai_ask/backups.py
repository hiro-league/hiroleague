"""A job's model and its AI profile's backups, inside one time budget (Ground B, "Hiro's turn and memory").

An app's ask moves to the profile's fallback when a model fails or times out (``runner.py``). Every one of Hiro's own
jobs on an AI profile does the same through this: the chat, the reminder agent, Hiro speaking first, the memory search,
the memory graph, the knowledge's answers and their query rewrite, reading pictures (``for_job``).

``WithBackups`` holds the model the job resolved to and the usable profiles after it in that profile's fallback chain.
Its ``ainvoke`` tries them in order:

- **One clock.** The time left comes from the clock of the work it runs in (``clock``: a chat turn's time limit, or a
  limit of its own); it never stretches for a backup. Work that runs on after a turn is under no clock
  (``off_the_clock``): each try then waits as long as the provider's response timeout says
  (``llm.request_timeout_s``), and moves on when it is reached.
- **A try's share** is what is left of the clock divided by the tries still possible: this one and the backups after
  it. The share bounds the whole try, the provider's own retries included. The last try has no share of its own: the
  clock itself ends it, so the work ends the way it would with one model (a turn's "took too long").
- **Moving on.** A try that fails, or runs past its share, moves to the next backup whose model is usable and whose
  profile is under its AI limit. A try that fails at once leaves the backups more time. A different model is no repeat
  of a paid call, as for an app's ask.
- **An empty answer** (``ask_until``, a turn's own calls): the model that gave it is asked once more, then each backup
  after it, once; the last empty answer is what comes back when none has words.
- **Every round is checked.** Each call checks each try's profile as it comes up, the first one's too: a turn whose
  profile reached its limit in an earlier round moves to a backup under its limit. With every one at its limit,
  ``GateLimitReached`` names them, and the turn stops with those words.

LangChain's ``with_fallbacks`` has no wait per try, so it can't keep a budget; this is that, with one.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, TypeVar

from hiro_commons.log import Logger
from hiro_memory.replies import ANSWERED_BY

from .gate import GateLimitReached

log = Logger.get("AI.BACKUPS")

T = TypeVar("T")

# The clock of the work a model call runs in: a chat turn's ``asyncio.timeout`` (its time limit, then the after-reply
# limit), or a limit of its own. None: no clock, each try waits as its provider's own timeout says.
clock: ContextVar[asyncio.Timeout | None] = ContextVar("hiro_ai_clock", default=None)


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


async def off_the_clock(work: Awaitable[T]) -> T:
    """``work``, under no clock: a task a turn leaves running keeps the turn's context, and with it a clock that has
    ended, whose shares would be 0 s."""
    token = clock.set(None)
    try:
        return await work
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

    @classmethod
    def of(cls, model: Any, model_id: str) -> "WithBackups":
        """``model`` as it is when it has backups already, else as the one model there is."""
        return model if isinstance(model, cls) else cls([Try("", model_id, model_id, "", None, model)])

    async def ainvoke(self, inputs: Any, config: Any = None, **kwargs: Any) -> Any:
        return (await self._from(0, [], inputs, config, **kwargs))[1]

    async def ask_until(self, inputs: Any, good: Callable[[Any], bool], *, again: Callable[[], None],
                        empties: list[Any], fit: Callable[[Any, str], Any] | None = None) -> Any:
        """The first answer that is ``good``; else the last one that came (module notes, "An empty answer"). ``fit``
        gives the inputs as one model takes them, from the inputs and its id: what only one provider reads never
        reaches a backup of another.

        ``again`` is called each time another ask starts, and ``empties`` gets each answer that was passed over: it
        was paid for."""
        index, reply = await self._from(0, [], inputs, fit=fit)
        asked_again = False
        while not good(reply):
            start, asked_again = (index + 1 if asked_again else index), True
            if start == len(self.tries):
                return reply
            label = self.tries[index].label
            log.warning(f"⚠️ AI: {label} gave an empty answer — {self._what} "
                        + ("asks it once more" if start == index else "tries its backup"),
                        profile=self.tries[index].profile_id, model=self.tries[index].model_id)
            again()
            try:
                index, following = await self._from(start, [] if start == index else [f"{label}: an empty answer"],
                                                    inputs, fit=fit)
            except GateLimitReached as exc:
                if start == index:
                    empties.append(reply)
                    raise
                # Only the backups are at their limits: what stopped the work is the empty answer, not a limit
                log.warning(f"⚠️ AI: no backup can answer now — {self._what} got no words", why=exc.why)
                return reply
            except Exception:
                empties.append(reply)
                raise
            empties.append(reply)
            reply = following
        return reply

    async def _from(self, start: int, passed: list[str], inputs: Any, config: Any = None, *,
                    fit: Callable[[Any, str], Any] | None = None, **kwargs: Any) -> tuple[int, Any]:
        """The first answer from the try ``start`` on, and which try gave it. ``passed``: the ones already passed
        over, and why."""
        last_error: BaseException | None = None
        for index, attempt in enumerate(self.tries[start:], start):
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
                    reply = await attempt.model.ainvoke(fit(inputs, attempt.model_id) if fit else inputs, config,
                                                        **kwargs)
            except TimeoutError as exc:
                if tries_after == 0:
                    raise  # the clock itself, or the provider's own timeout on the last try
                last_error = exc
                # A fix: a provider's own timeout raised as TimeoutError ended the work with backups still untried
                waited = share if share is not None and limit.expired() else time.perf_counter() - started
                passed.append(f"{attempt.label}: no answer within its {waited:.0f} s")
                log.warning(
                    f"⚠️ AI: {attempt.label} took too long — {self._what} tries its backup",
                    profile=attempt.profile_id, model=attempt.model_id, waited_s=round(waited, 1),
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
            return index, reply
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
    if isinstance(reply, dict):
        reply = reply.get("raw")  # a structured answer (``include_raw``): its message carries the mark
    metadata = getattr(reply, "response_metadata", None)
    if isinstance(metadata, dict):
        metadata[ANSWERED_BY] = model_id


def job_tries(workspace_path: Path, resolved: Any, use: str, *, prefs: Any, credential_store: Any = None,
              workspace_id: str | None = None) -> list[Try]:
    """The model ``resolved`` names, then the usable profiles after its profile in that profile's fallback chain, each
    built through the AI gate for ``use`` (blocking: a provider client is set up). A model with no profile has no
    backups, nor has a workspace that isn't registered (no credentials to check them with). A backup whose model can't
    be built is left out with a warning."""
    from ...domain.credential_store import CredentialStore
    from ...domain.preferences.models_ai import ai_fallback_chain
    from ...domain.preferences.resolvers import model_kind, profile_model_available, resolved_from_profile
    from ...domain.workspace import workspace_id_for_path
    from .gate import chat_model_for

    def built(r: Any) -> Any:
        return chat_model_for(workspace_path, r, use, workspace_id=workspace_id, credential_store=credential_store)

    profiles = prefs.ai.profiles
    first_profile = profiles.get(resolved.profile_id) if resolved.profile_id else None
    tries = [Try(resolved.profile_id, resolved.profile_name or resolved.model_id, resolved.model_id,
                 model_kind(resolved.model_id), first_profile, built(resolved))]
    if not resolved.profile_id:
        return tries
    if credential_store is None:
        wid = workspace_id or workspace_id_for_path(workspace_path)
        if wid is None:
            return tries
        credential_store = CredentialStore(workspace_path, wid)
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


def chain_key(prefs: Any, resolved: Any) -> tuple[Any, ...]:
    """What a job's kept model was built from: ``resolved`` and every profile of its fallback chain, whole. A model
    kept between calls (the memory search's, the graph's, the pictures') is built again when it changes."""
    from ...domain.preferences.models_ai import ai_fallback_chain

    profiles = prefs.ai.profiles
    chain = ai_fallback_chain(profiles, resolved.profile_id) if resolved.profile_id in profiles else []
    return (resolved, tuple((pid, profiles[pid].model_dump_json()) for pid in chain))


def for_job(workspace_path: Path, resolved: Any, use: str, *, prefs: Any, what: str, credential_store: Any = None,
            workspace_id: str | None = None, usable: Callable[[str], bool] | None = None) -> WithBackups:
    """The model ``resolved`` names for one of Hiro's jobs, with its profile's backups (``job_tries``), each held to
    its profile's limits. ``what`` names the job in the log lines. ``usable`` leaves out a backup whose model (its id)
    can't do this job. ValueError when the job's own model can't be built."""
    tries = job_tries(workspace_path, resolved, use, prefs=prefs, credential_store=credential_store,
                      workspace_id=workspace_id)
    if usable is not None:
        tries = tries[:1] + [t for t in tries[1:] if usable(t.model_id)]
    return WithBackups(tries, limited=limits_of(workspace_path, use), what=what)


def limits_of(workspace_path: Path, job: str) -> Callable[[Try], str | None]:
    """Why a backup can't run now (its profile at its AI limit), in words; None when it can (blocking: reads usage)."""
    from .usage import JobLimits

    limits = JobLimits(workspace_path, job)

    def limited(attempt: Try) -> str | None:
        return limits(attempt.profile_id, attempt.profile, attempt.kind) if attempt.profile is not None else None

    return limited
