"""The core's run ledger: the memory engine's ``LedgerSink`` with the core's prices.

Every ledger the core opens goes through here, so each node row is priced from the model catalog (the Graph Runs
page shows what a run cost). The ledger traces; it doesn't count: the AI gate counts every call in AI usage
(``services/ai_ask/gate.py``).
"""

from __future__ import annotations

from pathlib import Path

from hiro_memory.ledger import LedgerSink

from hirocli.domain.model_catalog import get_model_catalog


def workspace_ledger_sink(workspace_path: Path) -> LedgerSink:
    """A ledger for ``<workspace>/logs/graph-<YYYY-MM-DD>.csv`` that prices every row."""
    return LedgerSink(workspace_path, catalog_loader=get_model_catalog)
