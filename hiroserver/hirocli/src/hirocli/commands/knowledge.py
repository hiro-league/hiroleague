"""Knowledge subcommands: markdown ingest and vector search.

NOTE: knowledge tools transitively import the langchain / sentence-transformers
/ torch stack (~10s cold). Each subcommand imports its tool inside the function
body so loading ``commands/knowledge.py`` (which happens on every ``hiro …``
invocation via ``commands/app.py``) stays cheap.

Each command runs its tool where the knowledge store's one writer is (``run_tool``): in the running core, through its
control port, when one runs; else here. A fix (Ground B): they ran here beside a running core, whose Qdrant store
refuses a second process, and an ingest here recovered the core's own jobs as abandoned.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Optional

import typer
from rich.console import Console
from rich.table import Table

from ..domain.workspace import WorkspaceError
from ..domain.workspace_server_client import run_tool, run_tool_where

# How often an ingest the core runs is asked about, and how long its start or a scan may take on the port: a core
# with knowledge hidden runs an ingest to its end in the one call (its store is its own for that call only)
_POLL_S = 1.0
_LONG_CALL_S = 1800.0


def _split_tags(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in value.split(",") if part.strip()]


def _said(console: Console, call: Callable[[], Any]) -> Any:
    """Run a tool; a refusal in words (a folder not found, the store busy, an unknown workspace) prints and exits 1."""
    try:
        return call()
    except (WorkspaceError, ValueError, LookupError, FileNotFoundError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc


def register(knowledge_app: typer.Typer, console: Console) -> None:
    """Register knowledge commands."""

    @knowledge_app.command("scan")
    def scan(
        folder: Path = typer.Argument(..., help="Folder to scan for markdown files."),
        recursive: bool = typer.Option(True, "--recursive/--flat", help="Scan subfolders recursively."),
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help="Workspace to use."),
    ) -> None:
        """Scan a folder and show supported ingest candidates."""
        from ..tools.knowledge import KnowledgeScanFolderTool

        result = _said(console, lambda: run_tool(
            KnowledgeScanFolderTool(),
            folder=str(folder.expanduser().resolve()),  # the core's own folder isn't this terminal's
            recursive=recursive,
            workspace=workspace,
            timeout_seconds=_LONG_CALL_S,
        ))
        table = Table(title=f"Knowledge scan: {result.root}")
        table.add_column("file")
        table.add_column("ext")
        table.add_column("size", justify="right")
        table.add_column("state")
        for item in result.files:
            if item.supported:
                state = "indexed" if item.already_ingested else "ready"
            else:
                state = item.disabled_reason or "unsupported"
            table.add_row(item.relative_path, item.ext or "-", str(item.size_bytes), state)
        console.print(table)

    @knowledge_app.command("ingest")
    def ingest(
        paths: list[Path] = typer.Argument(..., help="Markdown files to ingest."),
        owner_kind: str = typer.Option("system", "--owner-kind", help="system, character, or user."),
        owner_id: str = typer.Option("0", "--owner-id", help="Owner id; use 0 for system."),
        category_id: Optional[int] = typer.Option(None, "--category-id", help="Knowledge category id."),
        subcategory_id: Optional[int] = typer.Option(None, "--subcategory-id", help="Knowledge subcategory id."),
        tags: Optional[str] = typer.Option(None, "--tags", help="Comma-separated tags."),
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help="Workspace to use."),
    ) -> None:
        """Ingest markdown files and wait for completion."""
        from ..tools.knowledge import KnowledgeIngestTool, KnowledgeJobStatusTool

        # Started, not waited for: the running core answers with the job at once, and its port times out at 120 s.
        # With no core, the tool waits here itself (its store is this command's for the call).
        result = _said(console, lambda: run_tool(
            KnowledgeIngestTool(),
            paths=[str(path.expanduser().resolve()) for path in paths],
            owner_kind=owner_kind,
            owner_id=owner_id,
            category_id=category_id,
            subcategory_id=subcategory_id,
            tags=_split_tags(tags),
            wait=False,
            workspace=workspace,
            timeout_seconds=_LONG_CALL_S,
        ))
        while result.status == "running":
            time.sleep(_POLL_S)
            ran = _said(console, lambda job_id=result.job_id: run_tool_where(KnowledgeJobStatusTool(), job_id=job_id,
                                                                             workspace=workspace))
            result = ran.result
            if not ran.live and result.status == "running":
                console.print(f"[red]Hiro stopped while ingesting (job {result.job_id}): its next start picks the "
                              "job up as abandoned; ingest the files again then.[/red]")
                raise typer.Exit(1)
        console.print(
            f"[bold]{result.status}[/bold] "
            f"ingested={result.totals.get('ingested', 0)} "
            f"skipped={result.totals.get('skipped', 0)} "
            f"failed={result.totals.get('failed', 0)} "
            f"chunks={result.totals.get('chunks', 0)}"
        )
        if result.errors:
            console.print_json(data=result.errors)

    @knowledge_app.command("job")
    def job(
        job_id: str = typer.Argument(..., help="Knowledge ingestion job id."),
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help="Workspace to use."),
    ) -> None:
        """Show one persisted ingestion job."""
        from ..tools.knowledge import KnowledgeJobStatusTool

        result = _said(console, lambda: run_tool(KnowledgeJobStatusTool(), job_id=job_id, workspace=workspace))
        console.print_json(
            data={
                "job_id": result.job_id,
                "status": result.status,
                "totals": result.totals,
                "errors": result.errors,
            }
        )

    @knowledge_app.command("search")
    def search(
        query: str = typer.Argument(..., help="Search query."),
        top_k: int = typer.Option(10, "--top-k", help="Maximum chunks to return."),
        min_score: float = typer.Option(0.0, "--min-score", help="Minimum vector score."),
        owner_kind: Optional[str] = typer.Option(None, "--owner-kind", help="Owner kind filter."),
        owner_id: Optional[str] = typer.Option(None, "--owner-id", help="Owner id filter."),
        document_id: Optional[str] = typer.Option(None, "--document-id", help="Document id filter."),
        tags: Optional[str] = typer.Option(None, "--tags", help="Comma-separated tag filters."),
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help="Workspace to use."),
    ) -> None:
        """Search ingested knowledge chunks."""
        from ..tools.knowledge import KnowledgeSearchTool

        filters = {
            "owner_kind": owner_kind,
            "owner_id": owner_id,
            "document_id": document_id,
            "tags": _split_tags(tags),
        }
        result = _said(console, lambda: run_tool(
            KnowledgeSearchTool(),
            query=query,
            top_k=top_k,
            min_score=min_score,
            filters=filters,
            workspace=workspace,
        ))
        table = Table(title=f"Knowledge search: {result.query}")
        table.add_column("score", justify="right")
        table.add_column("title")
        table.add_column("heading")
        table.add_column("text")
        for hit in result.hits:
            table.add_row(
                f"{hit.score:.3f}",
                hit.title,
                hit.heading_path or "-",
                hit.text.replace("\n", " ")[:160],
            )
        console.print(table)

    @knowledge_app.command("documents")
    def documents(
        status: Optional[str] = typer.Option(None, "--status", help="Document status filter."),
        owner_kind: Optional[str] = typer.Option(None, "--owner-kind", help="Owner kind filter."),
        owner_id: Optional[str] = typer.Option(None, "--owner-id", help="Owner id filter."),
        title: Optional[str] = typer.Option(None, "--title", help="Title substring filter."),
        limit: int = typer.Option(50, "--limit", help="Maximum rows."),
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help="Workspace to use."),
    ) -> None:
        """List ingested knowledge documents."""
        from ..tools.knowledge import KnowledgeListDocumentsTool

        result = _said(console, lambda: run_tool(
            KnowledgeListDocumentsTool(),
            status=status,
            owner_kind=owner_kind,
            owner_id=owner_id,
            title=title,
            limit=limit,
            offset=0,
            workspace=workspace,
        ))
        table = Table(title=f"Knowledge documents ({result.total})")
        table.add_column("title")
        table.add_column("owner")
        table.add_column("chunks", justify="right")
        table.add_column("status")
        table.add_column("source")
        for doc in result.documents:
            table.add_row(
                doc.title,
                f"{doc.owner_kind}/{doc.owner_id}",
                str(doc.chunk_count),
                doc.status,
                doc.source_uri,
            )
        console.print(table)
