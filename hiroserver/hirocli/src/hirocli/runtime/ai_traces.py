"""Whether each AI call's trace goes to the owner's LangSmith account (``prefs.logs.langsmith``, Settings › General ›
Logs): applied at start, and again when the switch or the key changes, so neither needs a restart.

They go only when the switch is on and there is a key. A test environment whose AI isn't real sends none, whatever its
copied settings say: LangSmith's free plan counts every trace.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_commons import switchboard
from hiro_commons.log import Logger

from ..domain.credential_store import CredentialStore
from ..domain.events import DomainEvent, DomainEventType, get_domain_event_bus
from ..domain.workspace import workspace_id_for_path
from ..services import langsmith

if TYPE_CHECKING:
    from .server_context import ServerContext

log = Logger.get("TRACES")


class AiTraces:
    """The server's one switch of LangSmith's library."""

    def __init__(self, ctx: ServerContext) -> None:
        self._ctx = ctx
        self._sending: str | None = None  # the key the traces go with now
        self._one_at_a_time = asyncio.Lock()

    async def start(self) -> None:
        await asyncio.to_thread(langsmith.send, None)  # whatever the environment says, until the settings are read
        self._ctx.preference_reactor.on_change("logs.langsmith", self._switched, key="ai-traces")
        get_domain_event_bus().subscribe(DomainEventType.PROVIDERS_CHANGED, self._key_changed)
        await self._apply()

    async def _switched(self, _workspace: Path, _changes: dict[str, tuple[Any, Any]]) -> None:
        await self._apply()

    async def _key_changed(self, event: DomainEvent) -> None:
        if event.workspace_path == self._ctx.workspace_path:
            await self._apply()

    def _wanted(self) -> str | None:
        if not self._ctx.preferences.current.logs.langsmith or switchboard.mode("ai") != switchboard.REAL:
            return None
        workspace_id = workspace_id_for_path(self._ctx.workspace_path)
        return langsmith.kept_key(CredentialStore(self._ctx.workspace_path, workspace_id) if workspace_id else None)

    async def _apply(self) -> None:
        async with self._one_at_a_time:
            try:
                key = await asyncio.to_thread(self._wanted)
                if key == self._sending:
                    return
                await asyncio.to_thread(langsmith.send, key)
            except Exception:  # Hiro answers without its traces
                log.error("❌ LangSmith: the AI traces couldn't be switched", exc_info=True)
                return
            changed = "off" if key is None else "on" if self._sending is None else "on, with a new key"
            self._sending = key
            log.info(f"⚙️ LangSmith: AI traces {changed}")
