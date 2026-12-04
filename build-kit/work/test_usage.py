"""usage.py: the counting rules of the Claude usage page, on session files written by the test."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

import usage

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def call(rid, mid, ts, model="claude-opus-5-5", *, inp=0, w5=0, w1=0, cr=0, out=0, iterations=None, **more):
    usage_ = {
        "input_tokens": inp,
        "cache_creation_input_tokens": w5 + w1,
        "cache_read_input_tokens": cr,
        "output_tokens": out,
        "cache_creation": {"ephemeral_1h_input_tokens": w1, "ephemeral_5m_input_tokens": w5},
    }
    if iterations is not None:
        usage_["iterations"] = iterations
    return {"type": "assistant", "requestId": rid, "timestamp": ts, "message": {"id": mid, "model": model, "usage": usage_, "content": []}, **more}


def write(root: Path, rel: str, lines: list[dict]) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    return p


def week(root: Path, wid="2026-11-26"):
    sessions = [usage.read_session(p, root) for p in usage.session_files(root, None)]
    rows = usage.rows_of(sessions)
    return usage.week_numbers(wid, sessions, rows, usage.owners(sessions), NOW)


def test_the_week_resets_thursday_9am_utc():
    assert usage.week_id(datetime(2026, 11, 26, 8, 59, 59, tzinfo=UTC)) == "2026-11-19"
    assert usage.week_id(datetime(2026, 11, 26, 9, 0, tzinfo=UTC)) == "2026-11-26"
    assert usage.week_id(datetime(2026, 12, 2, 23, 0, tzinfo=UTC)) == "2026-11-26"
    # a local time is read as the moment it is: 10:30 in UTC+2 is 8:30 UTC, still the week before
    assert usage.week_id(usage.parse_ts("2026-11-26T10:30:00+02:00")) == "2026-11-19"


def test_calls_on_both_sides_of_the_reset_go_to_their_own_week(tmp_path):
    write(
        tmp_path,
        "C--hiro-env2-codehiro/s1.jsonl",
        [
            call("r1", "m1", "2026-11-26T08:59:59Z", inp=1_000_000),
            call("r2", "m2", "2026-11-26T09:00:00Z", inp=1_000_000),
        ],
    )
    assert week(tmp_path, "2026-11-19")["glance"]["calls"] == 1
    assert week(tmp_path, "2026-11-26")["glance"]["calls"] == 1


def test_a_repeated_usage_line_counts_once(tmp_path):
    # Claude Code writes a message's usage on each of its lines (one per content block)
    line = call("r1", "m1", "2026-11-27T10:00:00Z", inp=1_000_000)
    write(tmp_path, "C--hiro-env2-codehiro/s1.jsonl", [line, line, line])
    g = week(tmp_path)["glance"]
    assert g["calls"] == 1 and g["fresh"] == 1_000_000 and g["cost"] == 4.0


def test_a_forks_copied_history_counts_once(tmp_path):
    # the source is b; the fork a copies r1 with b's sessionId, then makes its own call. a sorts first by name, so
    # neither the folder's order nor the tie on the first call may decide who owns r1: the line's sessionId does
    first = call("r1", "m1", "2026-11-27T10:00:00Z", inp=1_000_000, sessionId="b")
    write(tmp_path, "C--hiro-env2-codehiro/b.jsonl", [first])
    write(tmp_path, "C--hiro-env2-codehiro/a.jsonl", [first, call("r2", "m2", "2026-11-27T11:00:00Z", inp=1_000_000, sessionId="a")])
    w = week(tmp_path)
    assert w["glance"]["calls"] == 2 and w["glance"]["cost"] == 8.0
    assert w["habits"]["forks"] == 1  # a owns r2 only: it is a fork of b
    sessions = [usage.read_session(p, tmp_path) for p in usage.session_files(tmp_path, None)]
    assert usage.owners(sessions) == {"r1": "b", "r2": "a"}


def test_a_fork_whose_source_is_gone_owns_its_copies(tmp_path):
    # the source's file was removed (Claude Code keeps a month): the fork owns all it holds, on every platform
    first = call("r1", "m1", "2026-11-27T10:00:00Z", inp=1_000_000, sessionId="gone")
    write(tmp_path, "C--hiro-env2-codehiro/a.jsonl", [first, call("r2", "m2", "2026-11-27T11:00:00Z", sessionId="a")])
    sessions = [usage.read_session(p, tmp_path) for p in usage.session_files(tmp_path, None)]
    assert usage.owners(sessions) == {"r1": "a", "r2": "a"}


def test_an_advisor_entry_counts_on_its_own(tmp_path):
    its = [
        {"type": "message", "model": "claude-opus-5-5", "input_tokens": 1_000_000, "output_tokens": 0},
        {"type": "advisor_message", "model": "claude-fable-5-2", "input_tokens": 1_000_000, "output_tokens": 100_000},
    ]
    write(tmp_path, "C--hiro-env2-codehiro/s1.jsonl", [call("r1", "m1", "2026-11-27T10:00:00Z", iterations=its)])
    w = week(tmp_path)
    assert w["glance"]["calls"] == 2
    models = {m["model"]: m["cost"] for m in w["models"]}
    assert models == {"Opus 5.5": 4.0, "Fable 5.2 (advisor)": 12.0}  # 8 in + 0.1M x 40 out
    assert {c["caller"]: c["calls"] for c in w["callers"]} == {"Main sessions": 1, "Advisor": 1}


def test_cache_writes_cost_more_for_an_hour_than_for_5_minutes():
    # Opus 5.5: $4 a million in; a 5-minute write is 1.25 times that, an hour's twice
    assert usage.cost_of("claude-opus-5-5", 0, 1_000_000, 0, 0, 0) == 5.0
    assert usage.cost_of("claude-opus-5-5", 0, 0, 1_000_000, 0, 0) == 8.0
    assert usage.cost_of("claude-opus-5-5", 0, 0, 0, 1_000_000, 0) == pytest.approx(0.2)


def test_the_cache_write_is_split_by_its_lifetime(tmp_path):
    write(tmp_path, "C--hiro-env2-codehiro/s1.jsonl", [call("r1", "m1", "2026-11-27T10:00:00Z", w5=1_000_000, w1=1_000_000)])
    w = week(tmp_path)
    assert w["token_kinds"]["cache_write_5m"] == 5.0 and w["token_kinds"]["cache_write_1h"] == 8.0
    assert w["glance"]["cost"] == 13.0


def test_a_model_with_no_price_is_unpriced_never_free(tmp_path):
    write(
        tmp_path,
        "C--hiro-env2-codehiro/s1.jsonl",
        [
            call("r1", "m1", "2026-11-27T10:00:00Z", model="claude-new-9", inp=1_000_000),
            call("r2", "m2", "2026-11-27T10:01:00Z", inp=1_000_000),
        ],
    )
    w = week(tmp_path)
    assert w["glance"]["calls"] == 2 and w["glance"]["fresh"] == 2_000_000  # its tokens count
    assert {m["model"]: m["cost"] for m in w["models"]} == {"Opus 5.5": 4.0, "claude-new-9": None}
    assert w["glance"]["cost"] == 4.0  # the priced part only


def test_synthetic_messages_are_no_calls(tmp_path):
    write(tmp_path, "C--hiro-env2-codehiro/s1.jsonl", [call("r1", "m1", "2026-11-27T10:00:00Z", model="<synthetic>", inp=5)])
    assert week(tmp_path)["glance"]["calls"] == 0


def test_sessions_and_helpers_are_counted_by_their_files(tmp_path):
    write(tmp_path, "C--hiro-env2-codehiro/s1.jsonl", [call("r1", "m1", "2026-11-27T10:00:00Z", inp=10)])
    write(
        tmp_path, "C--hiro-env2-codehiro/s1/subagents/agent-a.jsonl", [call("r2", "m2", "2026-11-27T10:05:00Z", inp=10, attributionAgent="Explore")]
    )
    w = week(tmp_path)
    assert (w["glance"]["sessions"], w["glance"]["helpers"]) == (1, 1)
    assert {c["caller"] for c in w["callers"]} == {"Main sessions", "Explore"}
    assert w["largest"][0]["calls"] == 2  # a helper's calls are its session's


def test_the_repo_is_the_same_whatever_the_environment():
    assert usage.repo_of("C--hiro-env2-codehiro") == "codehiro"
    assert usage.repo_of("C--hiro-env0-hiroleague--claude-worktrees-x") == "hiroleague"


def test_every_week_kept_whole_is_sent_up_to_the_one_running(monkeypatch):
    monkeypatch.setattr(usage, "keep_days", lambda: 30)
    # 30 days before Dec 3 12:00 is Nov 3 12:00: the week of Oct 29 started before it and may have lost files
    assert usage.weeks_to_send(NOW) == ["2026-11-05", "2026-11-12", "2026-11-19", "2026-11-26", "2026-12-03"]


def test_again_asks_codehiro_to_replace_its_ended_weeks(tmp_path, monkeypatch):
    monkeypatch.setattr(usage, "EVENTS", tmp_path / "events.jsonl")
    monkeypatch.setattr(usage.ship, "kick", lambda path: None)
    usage.send([{"week": "2026-11-19"}])
    usage.send([{"week": "2026-11-19"}], again=True)
    sent = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert ["again" in e for e in sent] == [False, True] and sent[1]["again"] is True


def test_the_meter_is_read_from_the_status_line():
    status = {"model": {"display_name": "Opus"}, "rate_limits": {"seven_day": {"used_percentage": 41.66}, "five_hour": {"used_percentage": 12}}}
    r = usage.meter_reading(status, NOW)
    assert r == {"week": "2026-12-03", "percent": 41.7, "at": "2026-12-03T12:00:00Z"}
    assert usage.status_text(status, r) == "Opus · week 42% · 5h 12%"
    assert usage.meter_reading({"model": {}}, NOW) is None  # no plan: nothing to record
