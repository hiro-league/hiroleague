from __future__ import annotations

import csv
import sqlite3
import uuid
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from hirocli.admin.features.graph_runs import service as graph_runs
from hirocli.admin.features.graph_runs.service import (
    GraphLedgerService,
    langsmith_url_for_run,
)
from hirocli.domain.data_store import data_db_path
from hirocli.domain.tests.test_chat_words import say
from hiro_commons.logging_foundation import daily
from hiro_memory.ledger import GRAPH_LEDGER_COLUMNS


def test_tail_initial_filters_rows(tmp_path: Path) -> None:
    _write_graph_log(
        tmp_path,
        [
            {
                "ts": "1000",
                "run_id": "chat-1",
                "row_kind": "run",
                "step_index": "1",
                "node": "@run",
                "chat_channel_id": "1",
                "character_id": "hiro",
                "model": "openai:gpt-5.4",
                "decision_kind": "text_reply",
            },
            {
                "ts": "1001",
                "run_id": "chat-2",
                "row_kind": "run",
                "step_index": "1",
                "node": "@run",
                "chat_channel_id": "2",
                "character_id": "mika",
                "model": "openai:tts-1",
                "tts_audio_seconds": "2.5",
                "decision_kind": "voiced",
            },
        ],
    )

    with (
        _workspace_patch(tmp_path),
        patch("hirocli.admin.features.graph_runs.service.time.time", return_value=2000),
    ):
        result = GraphLedgerService().tail_initial(
            "ws",
            since_seconds_ago=None,
            filters={"chat_channel_id": "2", "decision_kind": "voiced"},
        )

    assert result.ok and result.data is not None
    assert [row["run_id"] for row in result.data.rows] == ["chat-2"]
    assert result.data.rows[0]["tts_audio_seconds"] == 2.5
    assert result.data.file_offsets


def test_inspect_run_sorts_nodes_and_returns_aggregate(tmp_path: Path) -> None:
    _write_graph_log(
        tmp_path,
        [
            {"ts": "1003", "run_id": "chat-1", "row_kind": "run", "node": "@run"},
            {"ts": "1002", "run_id": "chat-1", "step_index": "2", "node": "tools/search"},
            {"ts": "1000", "run_id": "chat-1", "step_index": "1", "node": "call_model"},
            {"ts": "1001", "run_id": "chat-other", "step_index": "1", "node": "call_model"},
        ],
    )

    with _workspace_patch(tmp_path):
        result = GraphLedgerService().inspect_run("ws", "chat-1")

    assert result.ok and result.data is not None
    assert [row["node"] for row in result.data.timeline] == ["call_model", "tools/search"]
    assert result.data.aggregate_row is not None
    assert result.data.aggregate_row.get("node") == "@run"


def test_tail_initial_skip_from_end_pages(tmp_path: Path) -> None:
    rows = [
        {
            "ts": str(1000 + index),
            "run_id": f"chat-{index}",
            "row_kind": "run",
            "node": "@run",
        }
        for index in range(150)
    ]
    _write_graph_log(tmp_path, rows)

    with _workspace_patch(tmp_path):
        first = GraphLedgerService().tail_initial("ws", lines=100, skip_from_end=0)
        second = GraphLedgerService().tail_initial("ws", lines=100, skip_from_end=100)

    assert first.ok and first.data is not None
    assert [row["run_id"] for row in first.data.rows] == [f"chat-{index}" for index in range(50, 150)]
    assert first.data.has_more is True

    assert second.ok and second.data is not None
    assert [row["run_id"] for row in second.data.rows] == [f"chat-{index}" for index in range(50)]
    assert second.data.has_more is False


def test_tail_initial_filters_before_line_limit(tmp_path: Path) -> None:
    _write_graph_log(
        tmp_path,
        [
            {"ts": "1000", "run_id": "chat-1", "row_kind": "run", "node": "@run", "model": "target"},
            {"ts": "1001", "run_id": "chat-2", "row_kind": "run", "node": "@run", "model": "other"},
            {"ts": "1002", "run_id": "chat-3", "row_kind": "run", "node": "@run", "model": "other"},
        ],
    )

    with _workspace_patch(tmp_path):
        result = GraphLedgerService().tail_initial(
            "ws",
            lines=1,
            since_seconds_ago=None,
            filters={"model": "target"},
        )

    assert result.ok and result.data is not None
    assert [row["run_id"] for row in result.data.rows] == ["chat-1"]


def test_langsmith_url_none_without_api_key(monkeypatch) -> None:
    for key in ("LANGCHAIN_API_KEY", "LANGSMITH_API_KEY"):
        monkeypatch.delenv(key, raising=False)

    assert langsmith_url_for_run("chat-inbound-1") is None


def test_langsmith_url_prefers_run_url_from_client(monkeypatch) -> None:
    monkeypatch.setenv("LANGCHAIN_API_KEY", "test-key")
    ledger_id = "chat-xyz"
    trace_id = str(uuid.uuid5(uuid.NAMESPACE_URL, ledger_id))
    mock_run = MagicMock()
    mock_run.url = "https://smith.example/o/org/projects/p/p/r/x"

    with patch("langsmith.Client") as client_cls:
        client_cls.return_value.read_run.return_value = mock_run
        assert langsmith_url_for_run(ledger_id) == mock_run.url
        client_cls.return_value.read_run.assert_called_once_with(trace_id, load_child_runs=False)


def test_langsmith_url_uses_get_run_url_when_no_direct_url(monkeypatch) -> None:
    monkeypatch.setenv("LANGCHAIN_API_KEY", "test-key")
    mock_run = MagicMock()
    mock_run.url = None

    with patch("langsmith.Client") as client_cls:
        inst = client_cls.return_value
        inst.read_run.return_value = mock_run
        inst.get_run_url.return_value = "https://smith.example/built"
        assert langsmith_url_for_run("chat-a") == "https://smith.example/built"
        inst.get_run_url.assert_called_once_with(run=mock_run)


def test_langsmith_url_none_when_read_run_fails(monkeypatch) -> None:
    monkeypatch.setenv("LANGCHAIN_API_KEY", "test-key")
    with patch("langsmith.Client") as client_cls:
        client_cls.return_value.read_run.side_effect = OSError("network")
        assert langsmith_url_for_run("chat-b") is None


TODAY = date(2026, 12, 7)


def _write_graph_log(tmp_path: Path, rows: list[dict[str, str]], *, day: date = TODAY, mode: str = "w") -> Path:
    """One day's ledger file, as the ledger writes it: ``logs/graph-<day>.csv``, starting with its header."""
    log_dir = tmp_path / "logs"
    log_dir.mkdir(exist_ok=True)
    path = log_dir / daily.file_name("graph", day, suffix=".csv")
    new = mode == "w" or not path.exists()
    with path.open(mode, encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=GRAPH_LEDGER_COLUMNS)
        if new:
            writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in GRAPH_LEDGER_COLUMNS})
    return path


def _workspace_patch(tmp_path: Path):
    return patch(
        "hirocli.admin.features.graph_runs.service.resolve_workspace",
        return_value=(SimpleNamespace(path=str(tmp_path)), None),
    )


def _run(n: int, **columns: str) -> dict[str, str]:
    return {"ts": str(1000 + n), "run_id": f"chat-{n}", "row_kind": "run", "node": "@run", **columns}


def test_the_runs_are_read_across_the_days_files_newest_last(tmp_path: Path) -> None:
    _write_graph_log(tmp_path, [_run(n) for n in range(3)], day=TODAY - timedelta(days=1))
    _write_graph_log(tmp_path, [_run(n) for n in range(3, 5)])
    with _workspace_patch(tmp_path):
        everything = GraphLedgerService().tail_initial("ws")
        newest = GraphLedgerService().tail_initial("ws", lines=2)
        older = GraphLedgerService().tail_initial("ws", lines=2, skip_from_end=2)
    assert everything.ok and everything.data is not None
    assert [row["run_id"] for row in everything.data.rows] == [f"chat-{n}" for n in range(5)]
    assert everything.data.has_more is False
    assert newest.data is not None and [row["run_id"] for row in newest.data.rows] == ["chat-3", "chat-4"]
    assert newest.data.has_more is True
    assert older.data is not None and [row["run_id"] for row in older.data.rows] == ["chat-1", "chat-2"]


def test_a_page_reads_only_the_days_it_needs(tmp_path: Path, monkeypatch) -> None:
    _write_graph_log(tmp_path, [_run(n) for n in range(3)], day=TODAY - timedelta(days=2))
    _write_graph_log(tmp_path, [_run(n) for n in range(3, 6)])
    read: list[str] = []
    real = graph_runs._read_all_rows

    def reading(path: Path):
        read.append(path.name)
        return real(path)

    monkeypatch.setattr(graph_runs, "_read_all_rows", reading)
    with _workspace_patch(tmp_path):
        result = GraphLedgerService().tail_initial("ws", lines=2)
    assert result.data is not None and [row["run_id"] for row in result.data.rows] == ["chat-4", "chat-5"]
    assert read == ["graph-2026-12-07.csv"]


def test_the_live_poll_reads_the_new_rows_and_a_new_days_file(tmp_path: Path) -> None:
    yesterday = TODAY - timedelta(days=1)
    _write_graph_log(tmp_path, [_run(n) for n in range(3)], day=yesterday)
    service = GraphLedgerService()
    with _workspace_patch(tmp_path):
        first = service.tail_initial("ws")
        assert first.ok and first.data is not None
        assert list(first.data.file_offsets) == [str(tmp_path / "logs" / "graph-2026-12-06.csv")]
        # A row lands just before midnight, then the new day's file opens with its header
        _write_graph_log(tmp_path, [_run(3)], day=yesterday, mode="a")
        _write_graph_log(tmp_path, [_run(4)])
        polled = service.tail_after_offsets("ws", first.data.file_offsets)
        assert polled.ok and polled.data is not None
        assert [row["run_id"] for row in polled.data.rows] == ["chat-3", "chat-4"]
        again = service.tail_after_offsets("ws", polled.data.file_offsets)
    assert again.ok and again.data is not None and again.data.rows == []


def test_the_live_poll_of_an_empty_folder_starts_at_todays_file(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(graph_runs, "_today", lambda: TODAY)
    service = GraphLedgerService()
    with _workspace_patch(tmp_path):
        first = service.tail_initial("ws")
        assert first.data is not None and first.data.rows == []
        _write_graph_log(tmp_path, [_run(1)])
        polled = service.tail_after_offsets("ws", first.data.file_offsets)
    assert polled.data is not None and [row["run_id"] for row in polled.data.rows] == ["chat-1"]


def test_a_run_whose_words_werent_kept_shows_them_from_the_chat(tmp_path: Path) -> None:
    # Ground B, phase 4: the ledger keeps the words' size; the page reads the words from the chat by the message's id
    say(tmp_path, "m1", "Is   the garage\nclosed?")
    say(tmp_path, "m1-reply", "Yes, it is.", reply_to="m1")
    say(tmp_path, "m2", "Turn on the porch light")
    say(tmp_path, "m3", "Gone soon")
    with sqlite3.connect(data_db_path(tmp_path)) as conn:
        conn.execute("DELETE FROM messages WHERE external_id = 'm3'")
    _write_graph_log(tmp_path, [
        _run(1, inbound_id="m1", input_preview="[24 chars]", output_preview="[11 chars]"),
        _run(2, inbound_id="m2", input_preview="[23 chars]", output_preview="[0 items]"),  # no reply kept
        _run(3, inbound_id="m3", input_preview="[9 chars]", output_preview="[4 chars]"),  # deleted since
        _run(4, inbound_id="m4", input_preview="kept words", output_preview="kept reply"),  # the owner kept them
        {"ts": "1005", "run_id": "chat-1", "row_kind": "node", "node": "llm", "inbound_id": "m1",
         "input_preview": "[24 chars]"},
    ])
    with _workspace_patch(tmp_path):
        result = GraphLedgerService().tail_initial("ws")
        inspected = GraphLedgerService().inspect_run("ws", "chat-1")
    assert result.ok and result.data is not None
    shown = {row["run_id"]: (row["input_preview"], row["output_preview"]) for row in result.data.rows}
    assert shown == {
        "chat-1": ("Is the garage closed?", "Yes, it is."),
        "chat-2": ("Turn on the porch light", "[0 items]"),
        "chat-3": ("[9 chars]", "[4 chars]"),
        "chat-4": ("kept words", "kept reply"),
    }
    assert inspected.data is not None and inspected.data.aggregate_row is not None
    assert inspected.data.aggregate_row["input_preview"] == "Is the garage closed?"
    assert inspected.data.timeline[0]["input_preview"] == "[24 chars]"  # a node row keeps its size


def test_a_storys_id_finds_its_graph_run(tmp_path: Path) -> None:
    sid = "6f1c2a3b4d5e4f608a7192b3c4d5e6f7"
    _write_graph_log(
        tmp_path,
        [
            {"ts": "1000", "run_id": "chat-a", "row_kind": "node", "node": "llm", "story_id": sid},
            {"ts": "1001", "run_id": "chat-a", "row_kind": "run", "node": "@run", "story_id": sid},
            {"ts": "1002", "run_id": "chat-b", "row_kind": "run", "node": "@run", "story_id": "other"},
        ],
    )
    with _workspace_patch(tmp_path):
        result = GraphLedgerService().runs_for_story("ws", sid.upper())
    assert result.ok and result.data == ["chat-a"]
