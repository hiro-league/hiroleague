"""The Events page's routes (Hiro Row 1 - Mind A): each answers its declared shape from the parts' records, for the
house's day asked (today by default), and refuses a day that isn't one."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hiro_commons.timestamps import utc_now

from hirocli.admin_svelte.deps import _resolved_workspace_id
from hirocli.admin_svelte.routes import mind_events as route
from hirocli.domain import held_events, mind_events, mind_records
from hirocli.domain.data_store import ensure_data_db
from hirocli.domain.db import ensure_db


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    ensure_data_db(tmp_path)
    ensure_db(tmp_path)
    monkeypatch.setattr(route, "_workspace", lambda _wid: tmp_path)
    app = FastAPI()
    app.include_router(route.mind_events_router, prefix="/api")
    app.dependency_overrides[_resolved_workspace_id] = lambda: None
    now = utc_now()
    mind_records.record_event(tmp_path, mind_records.EventRecord(
        at=now, sending_id="reminder:1:x", kind="due_reminder", kind_label="Due reminder", verdict="passed",
        rule="A moment the person chose", route="delivery", outcome="Sent", about="Dentist",
        steps=[mind_records.step(mind_records.HUB, now, 1, [("Kind", "Due reminder")], [("Handed to", "The gate")])],
    ))
    held_events.hold(tmp_path, sending_id="check_in:2:x", kind="reminder_check_in", for_person="", event="{}",
                     rule="quiet hours", review_at=now + timedelta(hours=2), loses_value_at=None)
    mind_records.wake_up_ran(tmp_path, mind_records.Woken("gate", "review", now, now), took_ms=2, outcome="done")
    mind_records.look_round(tmp_path, at=now, person="the owner", took_ms=900, ai=None, outcome="1 nothing yet",
                            story_id="s", items=[{"reminder_id": 1, "reminder": "Exam", "read": [],
                                                  "outcome": "nothing_yet", "did": "Next look"}])
    return TestClient(app)


def test_each_route_answers_the_days_records(client: TestClient) -> None:
    today = mind_events.house_today().isoformat()
    events = client.get("/api/mind/events").json()
    assert events["day"] == today and [e["id"] for e in events["events"]] == ["reminder:1:x"]
    assert events["events"][0]["steps"][0]["took_in"] == [{"label": "Kind", "value": "Due reminder"}]
    held = client.get("/api/mind/held").json()["held"]
    assert [(h["id"], h["held_by"]) for h in held] == [("check_in:2:x", "quiet hours")]
    rounds = client.get("/api/mind/looks").json()["rounds"]
    assert rounds[0]["items"][0]["reminder"] == "Exam"


def test_another_day_has_its_own_records_and_a_day_that_isnt_one_is_refused(client: TestClient) -> None:
    yesterday = (mind_events.house_today() - timedelta(days=1)).isoformat()
    assert client.get(f"/api/mind/events?day={yesterday}").json() == {"day": yesterday, "to": yesterday, "events": []}
    assert client.get("/api/mind/looks?day=yesterday").status_code == 422


def test_a_span_of_days_answers_its_records_and_a_span_that_isnt_one_is_refused_in_words(client: TestClient) -> None:
    today = mind_events.house_today()
    first = (today - timedelta(days=6)).isoformat()
    events = client.get(f"/api/mind/events?day={first}&to={today.isoformat()}").json()
    assert (events["day"], events["to"]) == (first, today.isoformat())
    assert [e["id"] for e in events["events"]] == ["reminder:1:x"]
    assert client.get("/api/mind/looks").json()["to"] == today.isoformat()  # one day: its last day is itself
    backwards = client.get(f"/api/mind/looks?day={today.isoformat()}&to={first}")
    assert backwards.status_code == 400 and "comes before the first" in backwards.json()["detail"]
    too_long = client.get(f"/api/mind/wakes?day={(today - timedelta(days=40)).isoformat()}&to={today.isoformat()}")
    assert too_long.status_code == 400 and "at most 31 days" in too_long.json()["detail"]


# -- the Initiation view (Hiro Row 1 - Mind B) ---------------------------------------------------------------------------


def _wake_and_run(path: Path) -> None:
    now = utc_now()
    mind_records.wake_ended(path, mind_records.WakeRecord(
        at=now, user_id=1, character_id="hiro", person="Misho", character="Hiro", every_s=3600,
        ended=mind_records.WAKE_QUIET, words="stayed quiet",
        gate={"at": mind_records.stamp(now), "verdict": "pass", "until": "", "story_id": "", "checks": [
            {"rule": "quiet_hours", "label": "Quiet hours", "answer": "next", "words": "Outside quiet hours"}]},
        shown={"reaching_out": "Never ask twice.", "last_talked": mind_records.stamp(now),
               "about": [{"group": "Work", "facts": ["his own software"]}],
               "mind": ["an interview on Thursday"], "skills": ["- About you: 2 asked"],
               "starts": [{"at": mind_records.stamp(now), "words": "How was dinner?", "intent": "Ask about the dinner",
                           "answered": True}],
               "recent": [{"who": "Misho", "at": mind_records.stamp(now), "words": "Good night"}]},
        decision={"speak": False, "skill": "", "intent": "", "why_now": "", "silence_reason": "We talked an hour ago"},
        took_ms=800, story_id="s" * 32))
    mind_records.extraction_run(
        path, at=now, user_id=1, character_id="hiro", person="Misho", channel_id=1, took_ms=700, ai=None,
        outcome="1 fact added", story_id="s",
        exchanges=[{"who": "Misho", "at": mind_records.stamp(now), "words": "I gave up running"}],
        edits=[{"kind": "Add a fact", "where": "Health", "what": "gave up running", "before": "", "why": ""}],
        given={"about": [{"group": "Work", "facts": ["his own software"]}], "items": []})


def test_the_wakes_and_the_extraction_runs_answer_their_shape(client: TestClient, tmp_path: Path) -> None:
    _wake_and_run(tmp_path)
    [wake] = client.get("/api/mind/wakes").json()["wakes"]
    assert (wake["person"], wake["ended"], wake["every"]) == ("Misho", "quiet", "Every hour")
    assert wake["gate"]["checks"][0]["label"] == "Quiet hours" and wake["decision"]["silence_reason"] == "We talked an hour ago"
    assert wake["shown"]["about"] == [{"group": "Work", "facts": ["his own software"]}]
    # What only a wake is shown reaches the page: how the character reaches out, and where each start was going
    assert wake["shown"]["reaching_out"] == "Never ask twice."
    assert wake["shown"]["starts"][0]["intent"] == "Ask about the dinner"
    assert wake["message"] is None and wake["answer"] is None and wake["note"] == {"verdict": "", "words": ""}
    [run] = client.get("/api/mind/extraction-runs").json()["runs"]
    assert run["edits"][0]["what"] == "gave up running" and run["given"]["about"][0]["group"] == "Work"
    yesterday = (mind_events.house_today() - timedelta(days=1)).isoformat()
    assert client.get(f"/api/mind/wakes?day={yesterday}").json() == {"day": yesterday, "to": yesterday, "wakes": []}


def test_the_owners_note_is_saved_and_a_note_that_cant_be_kept_is_refused_in_words(client: TestClient,
                                                                                   tmp_path: Path) -> None:
    _wake_and_run(tmp_path)
    wake = client.get("/api/mind/wakes").json()["wakes"][0]
    saved = client.put("/api/mind/note", json={"kind": "wake", "record_id": wake["record_id"], "verdict": "right",
                                               "words": " Good call "})
    assert saved.status_code == 200 and saved.json()["words"] == "Good call"
    assert client.get("/api/mind/wakes").json()["wakes"][0]["note"] == {"verdict": "right", "words": "Good call"}
    run = client.get("/api/mind/extraction-runs").json()["runs"][0]
    assert client.put("/api/mind/note", json={"kind": "run", "record_id": run["record_id"], "verdict": "wrong",
                                              "words": ""}).status_code == 200
    assert client.get("/api/mind/extraction-runs").json()["runs"][0]["note"]["verdict"] == "wrong"
    refused = client.put("/api/mind/note", json={"kind": "wake", "record_id": 999, "verdict": "right", "words": ""})
    assert refused.status_code == 400 and "no longer kept" in refused.json()["detail"]
