"""Live workspace preferences for the running server.

The domain ``preferences`` module owns the persisted Pydantic schema and file
I/O. This runtime wrapper keeps the current validated preferences in memory and
provides targeted path updates for admin/runtime callers.

The running core is the one writer of its workspace's preferences: ``preferences_runtime_for`` hands a writer in
another process (the ``hiro`` command) a copy whose changes go to the core through its control port, so the core's
own copy holds them and its next save keeps them. With no core running, the file is written here, safely.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from threading import RLock
from typing import Any, TypeVar, get_args, get_origin

from hiro_commons.log import Logger
from pydantic import BaseModel, ValidationError
from pydantic_core import to_jsonable_python

from hirocli.domain.preferences import (
    ChatPreferences,
    KnowledgePreferences,
    LLMPreferences,
    MediaPreferences,
    MemoryPreferences,
    WorkspacePreferences,
    load_preferences,
    save_preferences,
)
from hirocli.domain.events import DomainEvent, DomainEventType, get_domain_event_bus
from hirocli.domain.workspace_server_client import STARTING_CORE_WAIT_S, core_runs_elsewhere
from hirocli.domain.preferences.io import check_embedder_transition

log = Logger.get("PREFERENCES")

T = TypeVar("T")

# The tool the core runs a handed-over change with (tools/preferences.py), and how long a change waits for the port
# of a core that is starting (its pid is written before its port listens).
UPDATE_TOOL = "preferences_update"


class PreferencePathError(ValueError):
    """Raised when a preference path is unknown or cannot be updated."""


class WorkspacePreferencesRuntime:
    """In-memory current workspace preferences with validated targeted writes."""

    def __init__(
        self,
        workspace_path: Path,
        *,
        initial: WorkspacePreferences | None = None,
    ) -> None:
        self._workspace_path = workspace_path
        self._lock = RLock()
        self._current = initial.model_copy(deep=True) if initial is not None else load_preferences(workspace_path)

    @property
    def current(self) -> WorkspacePreferences:
        """Return the current validated preferences object as a defensive copy."""
        with self._lock:
            return self._current.model_copy(deep=True)

    @property
    def llm(self) -> LLMPreferences:
        return self.current.llm

    @property
    def media(self) -> MediaPreferences:
        return self.current.media

    @property
    def memory(self) -> MemoryPreferences:
        return self.current.memory

    @property
    def knowledge(self) -> KnowledgePreferences:
        return self.current.knowledge

    @property
    def chat(self) -> ChatPreferences:
        return self.current.chat

    def follow_saves(self) -> None:
        """Keep up with every save of this workspace's preferences, also one that didn't go through this copy (a tool
        writing preferences.json in the server: the welcome wizard's models, ``hiro setup``'s AI key). The save's event
        carries what was saved, so nothing is read again."""
        get_domain_event_bus().subscribe(DomainEventType.PREFERENCES_SAVED, self._on_saved)

    async def _on_saved(self, event: DomainEvent) -> None:
        if _runtime_key(event.workspace_path) != _runtime_key(self._workspace_path):
            return
        saved = event.payload.get("prefs")
        if isinstance(saved, WorkspacePreferences):
            with self._lock:
                self._current = saved.model_copy(deep=True)

    def reload(self) -> WorkspacePreferences:
        """Reload preferences from disk and replace the in-memory current value."""
        prefs = load_preferences(self._workspace_path)
        with self._lock:
            self._current = prefs.model_copy(deep=True)
            return self._current.model_copy(deep=True)

    def update(self, path: str, value: Any) -> WorkspacePreferences:
        """Update one preference path, persist it, and replace the in-memory value."""
        return self.update_many({path: value})

    def update_many(self, edits: dict[str, Any]) -> WorkspacePreferences:
        """Apply multiple preference path edits atomically."""
        cleaned = _cleaned(edits)
        with self._lock:
            previous, updated = self._edited(cleaned)
            save_preferences(
                self._workspace_path,
                updated,
                previous=previous,
            )
            self._current = updated.model_copy(deep=True)
            return self._current.model_copy(deep=True)

    def _edited(self, cleaned: dict[str, Any]) -> tuple[WorkspacePreferences, WorkspacePreferences]:
        """(the current preferences, the same with ``cleaned`` applied and validated), nothing saved."""
        previous = self._current.model_copy(deep=True)
        data = previous.model_dump(mode="python")
        data["version"] = WorkspacePreferences().version
        for path, value in cleaned.items():
            _set_path(data, path, value)
        try:
            updated = WorkspacePreferences.model_validate(data)
        except ValidationError:
            raise
        _validate_knowledge_embedding_transition(self._workspace_path, previous, updated, cleaned)
        return previous, updated

    def change(self, edit: Callable[[WorkspacePreferences], T]) -> T:
        """Change the preferences as one whole object, under this copy's lock: ``edit`` changes a copy of the current
        preferences in place (and may answer something), which is validated and saved as one write. For a writer
        that reads several values and sets several (the welcome wizard's models, the setup's default models), so a
        save between its read and its write is never written away."""
        with self._lock:
            previous = self._current.model_copy(deep=True)
            draft = previous.model_copy(deep=True)
            answer = edit(draft)
            updated = WorkspacePreferences.model_validate(draft.model_dump(mode="python"))
            if updated == previous:
                return answer  # nothing changed: nothing written
            check_embedder_transition(self._workspace_path, previous, updated, error=PreferencePathError)
            save_preferences(self._workspace_path, updated, previous=previous)
            self._current = updated.model_copy(deep=True)
            return answer


class _CoreHoldsThem(WorkspacePreferencesRuntime):
    """The preferences of a workspace whose core runs in another process: the ``hiro`` command's copy while the core
    runs. A change is handed to the core (``preferences_update`` through its control port), the one writer; this copy
    then reads the file the core has just saved. Before, the command wrote the file itself and the core's next save
    wrote the change away."""

    def update_many(self, edits: dict[str, Any]) -> WorkspacePreferences:
        cleaned = _cleaned(edits)
        with self._lock:
            # Checked here first, so a change the core would refuse fails in the same words, sending nothing.
            self._edited(cleaned)
        _hand_to_core(self._workspace_path, cleaned)
        return self.reload()

    def change(self, edit: Callable[[WorkspacePreferences], T]) -> T:
        with self._lock:
            before = self._current.model_copy(deep=True)
            draft = before.model_copy(deep=True)
            answer = edit(draft)
            # Checked here first, so a change the core would refuse fails in the same words, sending nothing.
            updated = WorkspacePreferences.model_validate(draft.model_dump(mode="python"))
            check_embedder_transition(self._workspace_path, before, updated, error=PreferencePathError)
            edits = edits_between(before, updated)
        if edits:
            _hand_to_core(self._workspace_path, edits)
            self.reload()
        return answer


class _FileWhileNoCore(WorkspacePreferencesRuntime):
    """The preferences of a workspace with no core running: written to the file, safely (``save_preferences``). A
    core that started meanwhile may have read the file before this save, so once it is saved, a core that runs now
    is handed the same change too."""

    def update_many(self, edits: dict[str, Any]) -> WorkspacePreferences:
        saved = super().update_many(edits)
        if core_runs_elsewhere(self._workspace_path):
            _hand_to_core(self._workspace_path, edits)
        return saved

    def change(self, edit: Callable[[WorkspacePreferences], T]) -> T:
        before = self.current
        answer = super().change(edit)
        if core_runs_elsewhere(self._workspace_path) and (edits := edits_between(before, self.current)):
            _hand_to_core(self._workspace_path, edits)
        return answer


def _cleaned(edits: dict[str, Any]) -> dict[str, Any]:
    cleaned = {str(path).strip(): value for path, value in edits.items()}
    if not cleaned:
        raise PreferencePathError("At least one preference edit is required.")
    if any(not path for path in cleaned):
        raise PreferencePathError("Preference paths cannot be empty.")
    return cleaned


def _hand_to_core(workspace_path: Path, edits: dict[str, Any]) -> None:
    """The change, made by the running core (its one writer). A core that is starting gets a while to open its port.
    Its refusal (an unknown path, a value that doesn't validate) is raised in its words."""
    from hirocli.domain.workspace_server_client import post_invoke_sync

    paths = sorted(edits)
    try:
        post_invoke_sync(workspace_path, UPDATE_TOOL, {"edits": to_jsonable_python(edits)}, wait_seconds=STARTING_CORE_WAIT_S)
    except RuntimeError as exc:  # the words of a refusal, a core not answering or a token it can't read
        raise PreferencePathError(f"The running Hiro didn't take the change: {exc}") from exc
    log.info("✅ Preferences handed to the running core — its one writer", paths=paths)


def edits_between(before: WorkspacePreferences, after: WorkspacePreferences) -> dict[str, Any]:
    """The dot-path edits (``update_many``'s) that make ``before`` into ``after``: each changed value at its own path,
    so a change made meanwhile to another value is kept. A map that lost a key, or whose changed keys hold a dot,
    is sent whole (a path can't remove a key, and a dot would split it)."""
    edits: dict[str, Any] = {}
    _diff(before, after, "", edits)
    return edits


def _diff(before: BaseModel, after: BaseModel, prefix: str, edits: dict[str, Any]) -> None:
    for name in type(after).model_fields:
        if not prefix and name == "version":
            continue  # update_many sets it
        old, new = getattr(before, name), getattr(after, name)
        if old == new:
            continue
        path = f"{prefix}{name}"
        if isinstance(old, BaseModel) and isinstance(new, BaseModel) and type(old) is type(new):
            _diff(old, new, f"{path}.", edits)
        elif (
            isinstance(old, dict)
            and isinstance(new, dict)
            and old.keys() <= new.keys()
            and not any("." in str(k) for k in _changed_keys(old, new))
        ):
            for key in _changed_keys(old, new):
                edits[f"{path}.{key}"] = to_jsonable_python(new[key])
        else:
            edits[path] = to_jsonable_python(new)


def _changed_keys(old: dict[Any, Any], new: dict[Any, Any]) -> list[Any]:
    return [key for key, value in new.items() if key not in old or old[key] != value]


# The running server's runtime per workspace (registered by ServerContext). A tool that writes
# preferences (Phase 7a: ai_uses_set / ai_uses_forget) goes through it when the server runs in this
# process, so the server's in-memory copy never goes stale and a later admin PATCH can't write the
# old ``ai`` section back over the tool's change.
_LIVE: dict[str, WorkspacePreferencesRuntime] = {}


def register_live_preferences(runtime: WorkspacePreferencesRuntime) -> None:
    _LIVE[_runtime_key(runtime._workspace_path)] = runtime


def preferences_runtime_for(workspace_path: Path) -> WorkspacePreferencesRuntime:
    """Where this workspace's preferences are read and changed: the running server's own copy in its process; in
    another process while the core runs, a copy that hands each change to the core; else a copy over the file."""
    live = _LIVE.get(_runtime_key(workspace_path))
    if live is not None:
        return live
    if core_runs_elsewhere(workspace_path):
        return _CoreHoldsThem(workspace_path)
    return _FileWhileNoCore(workspace_path)


def features_off(workspace_path: Path) -> frozenset[str]:
    """The features the owner switched off (``prefs.features.off``), as this workspace's preferences hold them now:
    what ``feature_on`` reads at each check, so a switch counts at once."""
    from ..domain.features import owner_off

    return owner_off(preferences_runtime_for(workspace_path).current.features.off)


def switched_off(workspace_path: Path, feature_id: str) -> bool:
    """Whether the owner switched this feature off; the preferences are read only for a feature they may switch."""
    from ..domain.features import FEATURES

    spec = FEATURES.get(feature_id)
    return spec is not None and spec.owner_switch and feature_id in features_off(workspace_path)


def _runtime_key(workspace_path: Path) -> str:
    try:
        return str(workspace_path.resolve())
    except OSError:
        return str(workspace_path)


def _set_path(root: dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    if len(parts) == 1:
        field = parts[0]
        if field not in WorkspacePreferences.model_fields:
            raise PreferencePathError(f"Unknown preference path: {path}")
        root[field] = value
        return
    if len(parts) < 2:
        raise PreferencePathError(f"Preference path must include a section and field: {path}")

    schema: Any = WorkspacePreferences
    node: Any = root

    for index, part in enumerate(parts):
        is_last = index == len(parts) - 1
        if isinstance(schema, type) and issubclass(schema, BaseModel):
            fields = schema.model_fields
            if part not in fields:
                raise PreferencePathError(f"Unknown preference path: {path}")
            field = fields[part]
            if is_last:
                if not isinstance(node, dict):
                    raise PreferencePathError(f"Cannot update preference path: {path}")
                node[part] = value
                return
            if not isinstance(node, dict):
                raise PreferencePathError(f"Cannot update preference path: {path}")
            node = node.setdefault(part, {})
            schema = _field_schema(field.annotation)
            continue

        if schema is dict or get_origin(schema) is dict:
            if not isinstance(node, dict):
                raise PreferencePathError(f"Cannot update preference path: {path}")
            if is_last or _holds_plain_values(schema):
                # A map of plain values (ai.uses, voice.uses) is keyed by "<extension key>:<use>", and a publisher's
                # key has a dot (acme.weather): the rest of the path is that one key, never more levels.
                node[".".join(parts[index:])] = value
                return
            node = node.setdefault(part, {})
            schema = Any
            continue

        raise PreferencePathError(f"Unknown preference path: {path}")

    raise PreferencePathError(f"Unknown preference path: {path}")


def _field_schema(annotation: Any) -> Any:
    # `get_origin` handles `dict[str, T]`, `typing.Dict[...]`, etc. uniformly (vs. the raw
    # `__origin__` attribute, which isn't present on every typing form). A dict keeps its value type, which says
    # whether its keys may hold dots (_holds_plain_values).
    return annotation


def _holds_plain_values(schema: Any) -> bool:
    """A dict whose values are neither models nor dicts (``dict[str, str | None]``, ``dict[str, list[str]]``): its
    keys are its last level."""
    args = get_args(schema)
    if len(args) != 2:
        return False
    value = args[1]
    kinds = [a for a in (get_args(value) or (value,)) if a is not type(None)]
    return all(
        not (isinstance(k, type) and issubclass(k, BaseModel)) and k is not dict and get_origin(k) is not dict
        for k in kinds
    )


def _validate_knowledge_embedding_transition(
    workspace_path: Path,
    previous: WorkspacePreferences,
    updated: WorkspacePreferences,
    edits: dict[str, Any],
) -> None:
    """PATCH-time embedder guard — delegates to the shared rule (``io.check_embedder_transition``),
    raising ``PreferencePathError``. A thin wrapper so the runtime layer doesn't import the
    knowledge/graph services itself. The rule compares the model each search embeds with before and
    after, so any edit (a pick, a profile's model, a removed profile) is checked the same way."""
    del edits
    check_embedder_transition(workspace_path, previous, updated, error=PreferencePathError)
