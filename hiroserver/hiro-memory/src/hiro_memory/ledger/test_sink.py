"""The run ledger's file: one CSV file a day (``logs/graph-<day>.csv``), and the family's words in it and in the memory
traces only while the owner keeps conversation text in the logs (Hiro Row 1 - Ground B, phase 4)."""

from __future__ import annotations

from pathlib import Path

import pytest

from hiro_commons import log as commons_log
from hiro_commons.log import Logger
from hiro_commons.logging_foundation import words
from hiro_memory.conversation.agent.agent_trace import (
    read_agent_recall_result,
    read_agent_retrieval_trace,
    write_agent_recall_result,
    write_agent_retrieval_trace,
)
from hiro_memory.graph.ingest_trace import (
    EpisodeIngestTrace,
    read_ingest_trace_sidecar,
    write_ingest_trace_sidecar,
)
from hiro_memory.graph.retrieval_trace import RetrievalTrace, read_trace_sidecar, write_trace_sidecar
from hiro_memory.ledger import LedgerSink, ledger_files, read_ledger_rows


@pytest.fixture(autouse=True)
def _ledger_logging():
    Logger.set_level("INFO")
    Logger.setup(console=False)
    yield
    # Close the files this test opened (Windows can't delete an open file)
    for _level, handler, *_rest in list(commons_log._FILE_SINKS):
        Logger.remove_file_sink(handler)
        handler.close()
    LedgerSink._opened.clear()


def _run_row(**columns: str) -> dict[str, object]:
    return {"ts": 1000.0, "run_id": "chat-m1", "row_kind": "run", "node": "@run", "inbound_id": "m1", **columns}


def _rows(tmp_path: Path) -> list[dict[str, str]]:
    return read_ledger_rows(tmp_path / "logs")


def test_the_rows_go_to_the_days_file_which_starts_with_its_header(tmp_path: Path) -> None:
    LedgerSink(tmp_path).write_rows([_run_row(cost_usd="0.002")])
    (day_file,) = ledger_files(tmp_path / "logs")
    assert day_file.name == f"graph-{commons_log._today().isoformat()}.csv"
    assert day_file.read_text(encoding="utf-8").splitlines()[0].startswith("ts,run_id,")
    assert LedgerSink(tmp_path).read_run_costs(["chat-m1"]) == {"chat-m1": 0.002}


def test_the_words_are_kept_while_the_owner_keeps_them(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(words, "_kept", True)
    LedgerSink(tmp_path).write_rows([_run_row(input_preview="Is the garage closed?", output_preview="Yes, it is.")])
    (row,) = _rows(tmp_path)
    assert (row["input_preview"], row["output_preview"]) == ("Is the garage closed?", "Yes, it is.")


def test_without_the_owners_ok_the_row_keeps_only_the_words_size(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(words, "_kept", False)
    LedgerSink(tmp_path).write_rows([
        _run_row(input_preview="Is the garage closed?", output_preview="Yes, it is."),
        _run_row(run_id="chat-m2", inbound_id="m2", decision_kind="text_reply"),  # nothing to hide: stays empty
    ])
    first, second = _rows(tmp_path)
    assert (first["input_preview"], first["output_preview"]) == ("[21 chars]", "[11 chars]")
    assert first["inbound_id"] == "m1"  # the id stays: Graph Runs reads the words from the chat by it
    assert (second["input_preview"], second["output_preview"], second["decision_kind"]) == ("", "", "text_reply")


def test_without_the_owners_ok_no_memory_trace_is_written(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(words, "_kept", False)
    trace = RetrievalTrace(query="where is the dog", group_id="mem_1_hiro", recipe="r", temporal="t", num_results=5,
                           sim_min_score=0.1, k_hop=1)
    write_trace_sidecar(tmp_path, run_id="chat-m1", step_index=3, trace=trace)
    episode = EpisodeIngestTrace(chunk_id="c1", episode_index=0, total=1, name="n", text="the dog is out",
                                 group_id="kb_main")
    write_ingest_trace_sidecar(tmp_path, run_id="ingest-1", step_index=1, trace=episode)
    write_agent_retrieval_trace(tmp_path, run_id="chat-m1", slot="3", events=[{"kind": "query", "q": "dog"}])
    write_agent_recall_result(tmp_path, run_id="chat-m1", slot="3", recalled=[{"fact": "the dog"}], answer="Out.")
    assert not (tmp_path / "logs").exists()
    # The readers answer as they do with tracing off
    assert read_trace_sidecar(tmp_path, "chat-m1") == []
    assert read_ingest_trace_sidecar(tmp_path, "ingest-1") == []
    assert read_agent_retrieval_trace(tmp_path, "chat-m1") == []
    assert read_agent_recall_result(tmp_path, "chat-m1") == {}


def test_the_memory_traces_are_written_while_the_owner_keeps_the_words(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(words, "_kept", True)
    trace = RetrievalTrace(query="where is the dog", group_id="mem_1_hiro", recipe="r", temporal="t", num_results=5,
                           sim_min_score=0.1, k_hop=1)
    write_trace_sidecar(tmp_path, run_id="chat-m1", step_index=3, trace=trace)
    write_agent_recall_result(tmp_path, run_id="chat-m1", slot="3", recalled=[], answer="Out.")
    assert read_trace_sidecar(tmp_path, "chat-m1")[0]["query"] == "where is the dog"
    assert read_agent_recall_result(tmp_path, "chat-m1")["answer"] == "Out."
