"""One of Hiro's own jobs that answers in a set form (structured output): the reminder agent, memory extraction.

:func:`job_model` builds the job's model through the AI gate, asked for the answer's schema, with its profile's
backups; :func:`parsed` reads the answer out of a call's result. A job that has no model to run now gets
:class:`NoJobModel`, whose ``why`` its caller turns into its own words.
"""

from __future__ import annotations

import json
from collections.abc import Collection
from pathlib import Path
from typing import Any, TypeVar

from hiro_commons.log import Logger
from pydantic import BaseModel

log = Logger.get("AI.STRUCTURED")

Answer = TypeVar("Answer", bound=BaseModel)

# Why a job has no model to run now
NO_AI = "no_ai"  # the workspace has no AI set up
LIMIT = "limit"  # every profile of the job is at its AI limit (``detail`` says which)
NO_PROFILE = "no_profile"  # no AI profile whose provider is set up
CANT_BUILD = "cant_build"  # its model can't be built


class NoJobModel(Exception):
    """The job has no model to run now: ``why`` is one of the reasons above, ``detail`` the limit's words."""

    def __init__(self, why: str, detail: str = "") -> None:
        super().__init__(why)
        self.why = why
        self.detail = detail


def job_model(workspace_path: Path, job: str, schema: type[BaseModel], *, what: str) -> tuple[Any, str, str]:
    """The model of ``job`` (a ``JOB_PRESETS`` id), through the AI gate, asked for ``schema`` (blocking: run it off
    the loop), its id, and the words that give the model the answer's form when its mode can't (``""`` otherwise).
    ``what`` names the job in the gate's lines ("the reminder agent"). NoJobModel when the job can't run now."""
    from ...domain.credential_store import CredentialStore
    from ...domain.model_factory import structured_output_method
    from ...domain.preferences import resolve_job_model
    from ...domain.workspace import workspace_id_for_path
    from ...runtime.preferences_runtime import preferences_runtime_for
    from . import backups
    from .usage import JobLimits

    wid = workspace_id_for_path(workspace_path)
    if wid is None:
        raise NoJobModel(NO_AI)
    store = CredentialStore(workspace_path, wid)
    limits = JobLimits(workspace_path, job)
    prefs = preferences_runtime_for(workspace_path).current
    resolved = resolve_job_model(prefs, workspace_path, job, workspace_id=wid, credential_store=store, limits=limits)
    if resolved is None:
        if limits.stopped:
            raise NoJobModel(LIMIT, limits.words())
        raise NoJobModel(NO_PROFILE)
    try:
        # The profile's backups follow its model, each try within its share of the turn's clock (Ground B)
        tries = backups.job_tries(workspace_path, resolved, job, prefs=prefs, credential_store=store,
                                  workspace_id=wid)
    except ValueError as exc:
        log.warning(f"⚠️ AI: the model of {what} can't be built", job=job, model=resolved.model_id,
                    profile=resolved.profile_id, error=str(exc))
        raise NoJobModel(CANT_BUILD) from exc
    # The answer's form reaches the model with the call, so the prompt doesn't list it; JSON mode (DeepSeek thinking)
    # never sends it, so it is said in the text there, as the AI ask does (for every try, when one of them needs it)
    form = ""
    if any(structured_output_method(t.model) == "json_mode" for t in tries):
        form = f"\n\n{form_of(schema)}"
    model = backups.WithBackups(tries, limited=backups.limits_of(workspace_path, job), what=what)
    return in_form(model, schema), resolved.model_id, form


def in_form(model: Any, schema: Any) -> Any:
    """``model`` asked for an answer in ``schema``'s form, its raw message kept beside it (``include_raw``); a model
    with backups asks each of them the way its provider needs. The provider quirks (DeepSeek thinking mode, Claude's
    forced tool choice) are ``with_structured_output_compat``'s."""
    from ...domain.model_factory import with_structured_output_compat
    from . import backups

    def asked(m: Any) -> Any:
        return with_structured_output_compat(m, schema, include_raw=True)

    return model.map(asked) if isinstance(model, backups.WithBackups) else asked(model)


def form_of(schema: type[BaseModel]) -> str:
    """The words that give a model the answer's form when the call itself can't carry it: JSON mode, and a turn
    that answers in its own words after its tools (the initiation turn)."""
    return f"Answer with JSON only, matching this JSON schema:\n{json.dumps(schema.model_json_schema())}"


def fields_form(schema: type[BaseModel], leave_out: Collection[str] = ()) -> str:
    """The answer's form as a prompt shows it, built from the model: one line per field, its name, then its type and
    description ("speak": "boolean: Whether to write now"), in the model's order. ``leave_out`` names fields the call
    doesn't ask for (a feeling, while the character's feelings are off). Pure."""
    fields = {k: v for k, v in schema.model_json_schema().get("properties", {}).items() if k not in leave_out}
    width = max((len(json.dumps(key)) for key in fields), default=0) + 2
    lines = []
    for key, field in fields.items():
        words = f"{field.get('type', '')}: {field.get('description', '')}"
        lines.append(f"  {(json.dumps(key) + ':').ljust(width)}{json.dumps(words, ensure_ascii=False)}")
    return "{\n" + ",\n".join(lines) + "\n}"


def parsed(result: Any, schema: type[Answer]) -> Answer:
    """The answer out of a structured call's result (``include_raw``: a dict with ``parsed``); ValueError when there
    is none to read."""
    answer = result.get("parsed") if isinstance(result, dict) else result
    if answer is None:
        error = type(result.get("parsing_error")).__name__ if isinstance(result, dict) else "none"
        raise ValueError(f"no structured answer ({error})")
    if isinstance(answer, schema):
        return answer
    return schema.model_validate(answer)


__all__ = ["CANT_BUILD", "LIMIT", "NO_AI", "NO_PROFILE", "NoJobModel", "fields_form", "form_of", "in_form", "job_model", "parsed"]
