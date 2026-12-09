"""Phase 7b: AI usage — the hourly store and the page's rows (Hiro's calls are counted by the gate: test_gate.py)."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from hirocli.domain.preferences import AiPreferences, WorkspacePreferences
from hirocli.services.ai_usage import store
from hirocli.services.ai_usage.store import UsageCall, profile_usage, read_rows, record, record_strict
from hirocli.services.ai_usage.view import page_rows

NOW = datetime(2026, 11, 9, 14, 30, tzinfo=UTC)


def _call(**kw: object) -> UsageCall:
    return UsageCall(**{"kind": "question", "source": "home", "use": "ask", "profile_id": "cam", **kw})  # type: ignore[arg-type]


def test_calls_alike_in_one_hour_add_up_into_one_row(tmp_path: Path) -> None:
    record_strict(tmp_path, _call(tokens_in=10, cost=0.01), NOW)
    record_strict(tmp_path, _call(tokens_in=5, cost=0.02), NOW + timedelta(minutes=20))
    record_strict(tmp_path, _call(label="Front door"), NOW)  # another label: another row
    record_strict(tmp_path, _call(), NOW + timedelta(hours=1))  # another hour: another row

    rows = read_rows(tmp_path, NOW - timedelta(hours=1), NOW + timedelta(hours=3))
    assert len(rows) == 3
    first = next(r for r in rows if r["hour"] == "2026-11-09T14:00:00Z" and r["label"] == "")
    assert (first["requests"], first["tokens_in"]) == (2, 15)
    assert first["cost"] == pytest.approx(0.03)


def test_a_range_takes_the_hours_it_overlaps(tmp_path: Path) -> None:
    record_strict(tmp_path, _call(), NOW)
    assert read_rows(tmp_path, NOW.replace(minute=0) + timedelta(hours=1), NOW + timedelta(hours=5)) == []
    # An end inside the hour still takes it (a half-hour time zone's midnight).
    assert len(read_rows(tmp_path, NOW - timedelta(hours=3), NOW.replace(minute=10))) == 1


def test_a_bad_call_is_refused_strictly_and_only_logged_otherwise(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        record_strict(tmp_path, _call(kind="poem"), NOW)
    record(tmp_path, _call(result="maybe"), NOW)  # logged, not raised
    assert read_rows(tmp_path, NOW - timedelta(days=1), NOW + timedelta(days=1)) == []


def test_a_count_whose_save_fails_is_kept_aside_and_added_by_the_next_save(tmp_path: Path, monkeypatch, caplog) -> None:
    monkeypatch.setattr(store, "SAVE_WAITS", (0.0, 0.0))
    saves: list[int] = []

    def locked(*a: object, **k: object) -> None:
        saves.append(1)
        raise sqlite3.OperationalError("database is locked")

    working = store.record_strict
    monkeypatch.setattr(store, "record_strict", locked)
    record(tmp_path, _call(cost=0.4), NOW)
    assert len(saves) == 3  # tried again twice, then kept aside
    assert [r.levelname for r in caplog.records if "kept aside" in r.getMessage()] == ["WARNING"]
    # The limits read it meanwhile: a failed save never frees a limit
    assert profile_usage(tmp_path, "cam", now=NOW).cost_today == pytest.approx(0.4)

    monkeypatch.setattr(store, "record_strict", working)
    record(tmp_path, _call(cost=0.1), NOW)
    assert not store.kept_aside_path(tmp_path).exists()
    (row,) = read_rows(tmp_path, NOW - timedelta(hours=1), NOW + timedelta(hours=1))
    assert (row["requests"], row["cost"]) == (2, pytest.approx(0.5))
    assert profile_usage(tmp_path, "cam", now=NOW).cost_today == pytest.approx(0.5)


def test_limits_read_todays_answered_questions_of_the_profile_only(tmp_path: Path) -> None:
    record_strict(tmp_path, _call(cost=0.10), NOW)
    record_strict(tmp_path, _call(result="fell back", cost=0.05), NOW)
    record_strict(tmp_path, _call(result="failed"), NOW)
    record_strict(tmp_path, _call(kind="image", cost=1.0), NOW)  # an image profile with the same id
    record_strict(tmp_path, _call(cost=5.0), NOW - timedelta(days=2))
    seen = profile_usage(tmp_path, "cam", now=NOW)
    assert (seen.asks_today, seen.asks_this_hour) == (2, 2)
    assert seen.cost_today == pytest.approx(0.15)


def test_page_rows_read_names_and_keep_a_deleted_profiles_name(tmp_path: Path) -> None:
    record_strict(tmp_path, _call(profile_name="Camera checks", label="Front door"), NOW)
    record_strict(tmp_path, _call(profile_id="gone", profile_name="Old camera"), NOW)
    record_strict(tmp_path, UsageCall(kind="embedding", source="hiro", use="knowledge", provider="google", model="e1"), NOW)
    prefs = WorkspacePreferences(
        ai=AiPreferences.model_validate({"profiles": {"cam": {"label": "Cameras (renamed)", "model": "google:gemini-3.8-flash"}}})
    )
    rows = page_rows(tmp_path, prefs, NOW - timedelta(hours=1), NOW + timedelta(hours=1))
    by_profile = {r["profile"]: r for r in rows}
    assert set(by_profile) == {"Cameras (renamed)", "Old camera", "No profile"}
    cam = by_profile["Cameras (renamed)"]
    assert (cam["kind"], cam["source"], cam["use"], cam["label"], cam["person"]) == ("Question", "Home", "ask", "Front door", None)
    assert cam["hour"] == int(datetime(2026, 11, 9, 14, tzinfo=UTC).timestamp() * 1000)
    hiro = by_profile["No profile"]
    assert (hiro["kind"], hiro["source"], hiro["use"]) == ("Embedding", "Hiro", "Knowledge")


# ── The one-time HomeHiro import ────────────────────────────────────────────────────────────────


def _homehiro_db(path: Path) -> Path:
    import sqlite3

    db = path / "homehiro.db"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE llmtotal (id INTEGER PRIMARY KEY, hour DATETIME, kind TEXT, task TEXT, camera TEXT, profile TEXT, "
            "provider TEXT, model TEXT, billing TEXT, result TEXT, requests INT, tokens_in INT, tokens_out INT, ms INT, "
            "cost REAL, estimate REAL, unpriced INT)"
        )
        conn.execute("CREATE TABLE llmserver (id TEXT, kind TEXT)")
        conn.execute("INSERT INTO llmserver VALUES ('pc', 'ollama')")
        rows = [
            (
                "2026-11-01 08:00:00.000000", "Ask a camera", "Door", "Front door", "Camera checks", "gemini", "gemini-3.8-flash",
                "api", "ok", 3, 300, 30, 900, 0.003, 0.0,
            ),
            (
                "2026-11-01 08:00:00.000000", "Write text", "Came home", None, "Writer", "claude_cli", "claude-sonnet-5-5",
                "plan", "ok", 1, 50, 10, 4000, 0.0, 0.02,
            ),
            (
                "2026-11-02 09:00:00.000000", "StudyHiro", "Math review", None, "Local", "local:pc", "gemma4",
                "local", "failed", 1, 0, 0, 100, 0.0, 0.0,
            ),
            (
                "2026-11-09 15:00:00.000000", "Ask a camera", "Door", "Front door", "Camera checks", "google", "gemini-3.8-flash",
                "api", "ok", 2, 200, 20, 600, 0.002, 0.0,
            ),
        ]
        conn.executemany(
            "INSERT INTO llmtotal (hour, kind, task, camera, profile, provider, model, billing, result, requests, tokens_in, "
            "tokens_out, ms, cost, estimate, unpriced) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)",
            rows,
        )
    return db


def test_homehiro_history_is_added_once_before_the_cores_own_home_rows(tmp_path: Path) -> None:
    from hirocli.services.ai_usage.import_homehiro import HomeHiroUsage, import_usage, read_usage

    # Read where the person named the file, then handed over as JSON (the control port) to the core that adds them
    db = HomeHiroUsage.from_dict(read_usage(_homehiro_db(tmp_path)).to_dict())
    ws = tmp_path / "ws"
    # The core has counted Home itself since Nov 9, 2 PM UTC: HomeHiro's 3 PM row is already in it.
    record_strict(ws, _call(), NOW)
    prefs = WorkspacePreferences(
        ai=AiPreferences.model_validate({"profiles": {"hh-1": {"label": "Camera checks", "model": "google:gemini-3.8-flash"}}})
    )

    dry = import_usage(ws, prefs, db, dry_run=True)
    assert (dry.rows, dry.imported, dry.written) == (4, 3, False)
    done = import_usage(ws, prefs, db, dry_run=False)
    assert (done.imported, done.requests, done.written, done.cutoff) == (3, 5, True, "2026-11-09T14:00:00Z")
    assert done.cost == pytest.approx(0.003)
    # Running it again adds nothing: the core's first Home hour is now HomeHiro's first.
    assert import_usage(ws, prefs, db, dry_run=False).imported == 0

    rows = {r["use_id"]: r for r in read_rows(ws, datetime(2026, 10, 1, tzinfo=UTC), datetime(2026, 11, 9, tzinfo=UTC))}
    assert set(rows) == {"ask", "write", "study"}
    assert (rows["ask"]["profile_id"], rows["ask"]["provider"], rows["ask"]["label"]) == ("hh-1", "google", "Front door")
    assert (rows["write"]["provider"], rows["write"]["billing"], rows["write"]["label"]) == ("claude_code", "plan", "Came home")
    assert rows["write"]["estimate"] == pytest.approx(0.02)
    assert (rows["study"]["provider"], rows["study"]["result"], rows["study"]["profile_name"]) == ("ollama", "failed", "Local")


def test_imported_asks_of_today_count_toward_the_profiles_limits(tmp_path: Path) -> None:
    """B5: 7a's counts are dropped with its table; the import brings today's Home asks back under their profiles."""
    import sqlite3

    from hirocli.services.ai_usage.import_homehiro import import_usage, read_usage

    db = _homehiro_db(tmp_path)
    today = NOW.replace(minute=0).strftime("%Y-%m-%d %H:%M:%S.000000")
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO llmtotal (hour, kind, task, camera, profile, provider, model, billing, result, requests, tokens_in, "
            "tokens_out, ms, cost, estimate, unpriced) VALUES (?, 'Ask a camera', 'Door', 'Front door', 'Camera checks', "
            "'google', 'gemini-3.8-flash', 'api', 'ok', 4, 400, 40, 1200, 0.25, 0, 1)",
            (today,),
        )
    ws = tmp_path / "ws"
    prefs = WorkspacePreferences(
        ai=AiPreferences.model_validate({"profiles": {"hh-1": {"label": "Camera checks", "model": "google:gemini-3.8-flash"}}})
    )
    import_usage(ws, prefs, read_usage(db), dry_run=False)
    seen = profile_usage(ws, "hh-1", now=NOW)
    # This hour: the 4 imported asks; today also holds the fixture's 3 PM row (its local day permitting).
    assert seen.asks_this_hour == 4 and seen.cost_today >= 0.25
    (row,) = [r for r in read_rows(ws, NOW - timedelta(hours=1), NOW + timedelta(hours=1)) if r["hour"] == "2026-11-09T14:00:00Z"]
    assert row["unpriced"] == 1  # B2: HomeHiro's unpriced count comes along


def test_each_kind_of_call_is_named_from_its_own_kind_of_profile(tmp_path: Path) -> None:
    """A voice profile and an AI profile may share an id: each row reads the name of its own kind."""
    record_strict(tmp_path, _call(source="hiro", use="chat", profile_id="door"), NOW)
    record_strict(tmp_path, _call(kind="speech", source="home", use="speak", profile_id="door"), NOW)
    prefs = WorkspacePreferences.model_validate(
        {
            "ai": {"profiles": {"door": {"label": "Door questions", "model": "google:gemini-3.8-flash"}}},
            "voice": {"profiles": {"door": {"label": "Door alert", "model": "google:gemini-3.8-flash-lite-tts", "voice": "puck"}}},
        }
    )
    rows = {r["kind"]: r for r in page_rows(tmp_path, prefs, NOW - timedelta(hours=1), NOW + timedelta(hours=1))}
    assert (rows["Question"]["profile"], rows["Speech"]["profile"]) == ("Door questions", "Door alert")
    assert rows["Speech"]["use"] == "Speaking"  # an app's use it didn't declare reads as the core names it
