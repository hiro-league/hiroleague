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
    wakes = client.get(f"/api/mind/wake-ups?day={today}").json()["wake_ups"]
    assert [(w["what"], w["state"]) for w in wakes] == [("Review what the gate holds", "ran"),
                                                         ("Review what the gate holds", "waiting")]
    rounds = client.get("/api/mind/looks").json()["rounds"]
    assert rounds[0]["items"][0]["reminder"] == "Exam"


def test_another_day_has_its_own_records_and_a_day_that_isnt_one_is_refused(client: TestClient) -> None:
    yesterday = (mind_events.house_today() - timedelta(days=1)).isoformat()
    assert client.get(f"/api/mind/events?day={yesterday}").json() == {"day": yesterday, "events": []}
    assert client.get("/api/mind/looks?day=yesterday").status_code == 422
