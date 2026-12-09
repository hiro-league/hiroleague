"""Live knowledge service registry and point counting helpers."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from qdrant_client import QdrantClient

from hiro_commons.constants.storage import DB_DIR
from hiro_commons.log import Logger

from hiro_memory.knowledge.catalog_store import CatalogStore
from hiro_memory.knowledge.constants import COLLECTION_NAME
from hirocli.services.knowledge.constants import DB_FILENAME, QDRANT_DIR

if TYPE_CHECKING:
    from hirocli.services.knowledge.service import KnowledgeService

log = Logger.get("SVC.KNOWLEDGE")

_LIVE_SERVICES: dict[str, list[KnowledgeService]] = {}
_LIVE_OWNER_TOKENS: dict[str, set[str]] = {}


def register_live_service(service: KnowledgeService) -> None:
    key = str(service.workspace_path.resolve())
    _LIVE_SERVICES.setdefault(key, []).append(service)
    owner_token = getattr(service, "owner_token", None)
    if owner_token:
        _LIVE_OWNER_TOKENS.setdefault(key, set()).add(str(owner_token))


def unregister_live_service(service: KnowledgeService) -> None:
    key = str(service.workspace_path.resolve())
    services = _LIVE_SERVICES.get(key)
    if not services:
        return
    try:
        services.remove(service)
    except ValueError:
        pass
    if not services:
        _LIVE_SERVICES.pop(key, None)
    owner_token = getattr(service, "owner_token", None)
    if owner_token and key in _LIVE_OWNER_TOKENS:
        _LIVE_OWNER_TOKENS[key].discard(str(owner_token))
        if not _LIVE_OWNER_TOKENS[key]:
            _LIVE_OWNER_TOKENS.pop(key, None)


def has_live_knowledge_service(workspace_path: Path) -> bool:
    key = str(Path(workspace_path).resolve())
    return bool(_LIVE_SERVICES.get(key))


def live_owner_tokens(workspace_path: Path) -> set[str]:
    key = str(Path(workspace_path).resolve())
    return set(_LIVE_OWNER_TOKENS.get(key, set()))


def maybe_recover_abandoned_work(workspace_path: Path) -> None:
    """Recover stale running jobs unless another live owner still holds them, or the core's job table resumes them."""
    resolved = Path(workspace_path).resolve()
    if has_live_knowledge_service(resolved):
        return
    db_path = resolved / DB_DIR / DB_FILENAME
    if not db_path.exists():
        return
    catalog = CatalogStore(db_path)
    catalog.ensure_schema()
    # The core's own imports are jobs of its job table (Ground B phase 10): the runner resumes them, never failed here
    from hirocli.domain import wake_ups
    from hirocli.services.knowledge.service import IMPORT_PART

    resumable = {job.purpose for job in wake_ups.of_part(resolved, IMPORT_PART)}
    catalog.recover_abandoned_work(live_tokens=live_owner_tokens(resolved), resumable=resumable)


def count_knowledge_points(workspace_path: Path) -> int:
    resolved = str(Path(workspace_path).resolve())
    services = _LIVE_SERVICES.get(resolved) or []
    for live in services:
        try:
            client = live.vector_store.qdrant
            if not client.collection_exists(COLLECTION_NAME):
                continue
            return int(client.count(COLLECTION_NAME, exact=True).count)
        except Exception as exc:
            log.debug("Could not count points in a live knowledge store — trying the next one", error=str(exc))
            continue
    if services:
        db_path = Path(workspace_path) / DB_DIR / DB_FILENAME
        return CatalogStore.sql_known_chunk_count(db_path)
    db_path = Path(workspace_path) / DB_DIR / DB_FILENAME
    sql_count = CatalogStore.sql_known_chunk_count(db_path)
    qdrant_path = Path(workspace_path) / DB_DIR / QDRANT_DIR
    if not qdrant_path.exists():
        return sql_count
    try:
        client = QdrantClient(path=str(qdrant_path), force_disable_check_same_thread=True)
        try:
            if not client.collection_exists(COLLECTION_NAME):
                return sql_count
            return max(sql_count, int(client.count(COLLECTION_NAME, exact=True).count))
        finally:
            client.close()
    except Exception as exc:
        log.debug("Could not open the knowledge vector store to count points — using the catalog's count", error=str(exc))
        return sql_count
