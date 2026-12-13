"""The logs folder's size limit (daily.limit): oldest whole files first across every part, today's and state files
kept, and the files no daily rule covers gone after KEEP_DAYS days."""

import logging
import os
from datetime import date, datetime, time, timedelta
from pathlib import Path

from hiro_commons.logging_foundation import daily

TODAY = date(2026, 12, 7)


def _file(folder: Path, name: str, size: int, written: date, hour: int = 12) -> Path:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    at = datetime.combine(written, time(hour)).timestamp()  # the house's day, as limit reads it
    os.utime(path, (at, at))
    return path


def _day(n: int) -> date:
    return TODAY - timedelta(days=n)


def test_the_oldest_last_write_goes_first_across_every_part(tmp_path: Path) -> None:
    oldest = _file(tmp_path, "app-home-2026-12-01.jsonl", 100, _day(6))
    middle = _file(tmp_path, "server-2026-12-01.jsonl", 100, _day(5))  # same name day, written later: newer
    archive = _file(tmp_path, "archive/device-2026-11.jsonl.gz", 100, _day(4))
    newest = _file(tmp_path, "cli-2026-12-06.jsonl", 100, _day(1))

    limited = daily.limit(tmp_path, 250, TODAY)

    assert limited.deleted == [oldest, middle]
    assert limited.freed == 200
    assert not limited.over
    assert archive.exists() and newest.exists()
    assert limited.oldest_kept == _day(4).isoformat()


def test_within_the_limit_nothing_goes(tmp_path: Path) -> None:
    _file(tmp_path, "server-2026-12-01.jsonl", 100, _day(6))
    limited = daily.limit(tmp_path, 100, TODAY)
    assert limited.deleted == [] and limited.freed == 0 and not limited.over
    assert limited.oldest_kept == _day(6).isoformat()


def test_todays_files_and_state_files_stay_and_over_says_so(tmp_path: Path) -> None:
    old = _file(tmp_path, "server-2026-12-01.jsonl", 50, _day(6))
    state = _file(tmp_path, "received.json", 50, _day(10))
    today = _file(tmp_path, "app-home-2026-12-07.jsonl", 500, TODAY, hour=1)

    limited = daily.limit(tmp_path, 300, TODAY, spare={"received.json"})

    assert limited.deleted == [old]
    assert state.exists() and today.exists()
    assert limited.over  # today's alone are past the limit
    assert limited.oldest_kept == TODAY.isoformat()  # a state file is no log


def test_a_loose_file_goes_after_keep_days_even_in_a_subfolder(tmp_path: Path) -> None:
    trace = _file(tmp_path, "retrieval_trace/agent/run-1.jsonl", 10, _day(31))
    young_trace = _file(tmp_path, "ingest_trace/run-2.jsonl", 10, _day(29))  # KEEP_DAYS days, today counted as one
    old_csv = _file(tmp_path, "archive/csv/server.csv", 10, _day(40))
    crash = _file(tmp_path, "crash.log", 0, _day(30))
    # Daily files and archives keep their own rule (prune), whatever their age
    old_daily = _file(tmp_path, "server-2026-10-01.jsonl", 10, _day(60))
    old_archive = _file(tmp_path, "archive/server-2026-01.jsonl.gz", 10, _day(300))

    limited = daily.limit(tmp_path, 10_000, TODAY)

    assert sorted(limited.deleted) == sorted([trace, old_csv, crash])
    assert young_trace.exists() and old_daily.exists() and old_archive.exists()
    assert not (tmp_path / "retrieval_trace").exists()  # emptied, so removed
    assert not (tmp_path / "archive" / "csv").exists()
    assert (tmp_path / "archive").is_dir()  # never the archive folder


def test_a_file_that_cant_be_deleted_is_skipped_with_a_warning(tmp_path: Path, monkeypatch, caplog) -> None:
    stuck = _file(tmp_path, "server-2026-12-01.jsonl", 100, _day(6))
    next_ = _file(tmp_path, "server-2026-12-02.jsonl", 100, _day(5))
    _file(tmp_path, "server-2026-12-03.jsonl", 100, _day(4))
    real_unlink = Path.unlink

    def unlink(self: Path, missing_ok: bool = False) -> None:
        if self == stuck:
            raise PermissionError(32, "in use by another process")  # Windows: a writer holds it
        real_unlink(self, missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    caplog.set_level(logging.WARNING, logger="hiro.logging.daily")

    limited = daily.limit(tmp_path, 250, TODAY)

    assert limited.deleted == [next_]  # the next oldest goes instead
    assert stuck.exists()
    assert not limited.over
    assert limited.oldest_kept == _day(6).isoformat()
    (record,) = [r for r in caplog.records if r.name == "hiro.logging.daily"]
    assert record.levelno == logging.WARNING and "server-2026-12-01.jsonl" in record.getMessage()


def test_a_missing_folder_is_within_its_limit(tmp_path: Path) -> None:
    assert daily.limit(tmp_path / "none", 0, TODAY) == daily.Limited()
