"""The Memories page's About you and Short-term routes (Hiro Row 1 - Mind B): each answers what Hiro knows about the
person asked, a correction answers what was kept, and one that can't be kept is refused in words."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from hirocli.admin_svelte.deps import _own_workspace_id
from hirocli.admin_svelte.routes import person_memory as route
from hirocli.domain import mind_events, people, skill_records
from hirocli.domain import person_memory as pm
from hirocli.domain.data_store import chat_user_id, ensure_data_db
from hirocli.domain.db import ensure_db
from hirocli.domain.person_memory import Edits, FactEdit, ItemEdit
from hirocli.runtime.preferences_runtime import preferences_runtime_for

TODAY = mind_events.house_today().isoformat()


@pytest.fixture
def house(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, dict[str, str]]:
    """A house of three: the owner, with two facts and one item; Nadia, who talked and has nothing; Yara, who never
    talked to Hiro."""
    ensure_data_db(tmp_path)
    ensure_db(tmp_path)
    ids = {name: people.add_person(tmp_path, name=name, role_id=role).person_id
           for name, role in (("Karim", "owner"), ("Nadia", "adult"), ("Yara", "kid"))}
    owner = chat_user_id(tmp_path, ids["Karim"], owner=True)
    chat_user_id(tmp_path, ids["Nadia"], owner=False)
    pm.apply(tmp_path, owner, "hiro",
             Edits(facts=[FactEdit(skill="About you", group="Work", fact="a civil engineer"),
                          FactEdit(skill="About you", group="Likes", fact="coffee")],
                   items=[ItemEdit(kind="coming", what="a job interview", weight="major", matters_until="2999-01-01")]),
             day=TODAY, today=TODAY, size=30, most_new=5)
    monkeypatch.setattr(route, "_workspace", lambda _wid: tmp_path)
    app = FastAPI()
    app.include_router(route.person_memory_router, prefix="/api")
    app.dependency_overrides[_own_workspace_id] = lambda: None
    return TestClient(app), ids


def _groups(body: dict) -> dict[str, list[str]]:
    return {g["name"]: [f["fact"] for f in g["facts"]] for g in body["groups"]}


def test_the_people_and_what_hiro_knows_of_each(house: tuple[TestClient, dict[str, str]]) -> None:
    client, ids = house
    listed = client.get("/api/person-memory/people").json()["people"]
    assert [p["name"] for p in listed] == ["Karim", "Nadia", "Yara"]
    karim = client.get("/api/person-memory", params={"person": ids["Karim"]}).json()
    assert (karim["name"], karim["character_id"], karim["today"]) == ("Karim", "hiro", TODAY)
    assert _groups(karim) == {"Work": ["a civil engineer"], "Likes": ["coffee"]}
    assert [(i["what"], i["kind"], i["weight"], i["own_date"], i["last_spoken_of"], i["state"])
            for i in karim["items"]] == [("a job interview", "coming", "major", "", TODAY, "live")]
    # One who has nothing, and one who never talked: nothing known, and no chat user made by the read
    for name in ("Nadia", "Yara"):
        body = client.get("/api/person-memory", params={"person": ids[name]}).json()
        assert (body["groups"], body["items"]) == ([], [])
    assert client.get("/api/person-memory", params={"person": "nobody"}).status_code == 404


def test_a_correction_answers_what_was_kept(house: tuple[TestClient, dict[str, str]]) -> None:
    client, ids = house
    person = ids["Karim"]
    known = client.get("/api/person-memory", params={"person": person}).json()
    work, likes = known["groups"]
    fact, item = work["facts"][0], known["items"][0]

    body = client.put(f"/api/person-memory/facts/{fact['id']}",
                      json={"person": person, "text": "a structural engineer", "group": "Work"}).json()
    assert _groups(body)["Work"] == ["a structural engineer"]
    body = client.put(f"/api/person-memory/groups/{likes['id']}", json={"person": person, "name": "Enjoys"}).json()
    assert list(_groups(body)) == ["Work", "Enjoys"]
    body = client.put(f"/api/person-memory/groups/{likes['id']}", json={"person": person, "into": work["id"]}).json()
    assert _groups(body) == {"Work": ["a structural engineer", "coffee"]}
    body = client.put(f"/api/person-memory/items/{item['id']}", json={
        "person": person, "what": "the interview", "kind": "coming", "weight": "normal", "own_date": "2998-12-30",
        "matters_until": "2999-01-01"}).json()
    assert [(i["what"], i["weight"], i["own_date"]) for i in body["items"]] == [("the interview", "normal", "2998-12-30")]
    body = client.delete(f"/api/person-memory/items/{item['id']}", params={"person": person}).json()
    assert body["items"] == [] and body["over"] == []  # the owner's delete takes it at once
    body = client.delete(f"/api/person-memory/facts/{fact['id']}", params={"person": person}).json()
    assert _groups(body) == {"Work": ["coffee"]}


def test_the_facts_are_answered_with_their_skills_and_the_owner_moves_them(house: tuple[TestClient, dict[str, str]],
                                                                          tmp_path: Path) -> None:
    client, ids = house
    person = ids["Karim"]
    known = client.get("/api/person-memory", params={"person": person}).json()
    assert known["skills"] == [{"id": "about_you", "name": "About you", "state": "on"},
                               {"id": "media", "name": "Media", "state": "on"}]
    assert {g["name"]: g["skill"] for g in known["groups"]} == {"Work": "about_you", "Likes": "about_you"}
    work, likes = known["groups"]
    fact = work["facts"][0]["id"]
    body = client.put(f"/api/person-memory/facts/{fact}", json={
        "person": person, "text": "loved Severance", "group": "Shows", "skill": "media"}).json()
    body = client.put(f"/api/person-memory/groups/{likes['id']}", json={
        "person": person, "name": "Likes", "skill": "media"}).json()
    assert {(g["skill"], g["name"]) for g in body["groups"]} == {("media", "Shows"), ("media", "Likes")}
    # A skill that isn't there takes nothing
    refused = client.put(f"/api/person-memory/facts/{fact}", json={
        "person": person, "text": "x", "group": "Shows", "skill": "garden"})
    assert (refused.status_code, refused.json()["detail"]) == (400, "This skill is no longer there.")
    # Switched off, or its file taken away: its facts stay for the owner, who can move them
    preferences_runtime_for(tmp_path).update_many({"chat.skills_off": ["media"]})
    owner = chat_user_id(tmp_path, person, owner=True)
    pm.apply(tmp_path, owner, "hiro", Edits(facts=[FactEdit(skill="", group="Balcony", fact="grows basil")]),
             fact_skill=lambda _named, _else: "my-garden", day=TODAY, today=TODAY, size=30, most_new=5)
    body = client.get("/api/person-memory", params={"person": person}).json()
    assert [(s["id"], s["name"], s["state"]) for s in body["skills"]] == [
        ("about_you", "About you", "on"), ("media", "Media", "off"), ("my-garden", "My garden", "gone")]
    [balcony] = [g for g in body["groups"] if g["skill"] == "my-garden"]
    body = client.put(f"/api/person-memory/facts/{balcony['facts'][0]['id']}", json={
        "person": person, "text": "grows basil and mint", "group": "Balcony"}).json()
    assert [g["skill"] for g in body["groups"] if g["name"] == "Balcony"] == ["my-garden"]  # words alone: it stays
    body = client.put(f"/api/person-memory/groups/{balcony['id']}", json={
        "person": person, "name": "Balcony", "skill": "about_you"}).json()
    assert "my-garden" not in [s["id"] for s in body["skills"]]
    assert _groups(body)["Balcony"] == ["grows basil and mint"]


def test_an_item_that_is_over_is_listed_apart_with_its_state_and_day(house: tuple[TestClient, dict[str, str]],
                                                                     tmp_path: Path) -> None:
    client, ids = house
    item = client.get("/api/person-memory", params={"person": ids["Karim"]}).json()["items"][0]
    owner = chat_user_id(tmp_path, ids["Karim"], owner=True)
    pm.apply(tmp_path, owner, "hiro", Edits(closed_items=[item["id"]]), day=TODAY, today=TODAY, size=30, most_new=5)
    body = client.get("/api/person-memory", params={"person": ids["Karim"]}).json()
    assert body["items"] == []
    assert [(i["what"], i["state"], i["ended_on"]) for i in body["over"]] == [("a job interview", "closed", TODAY)]
    gone = client.delete(f"/api/person-memory/items/{item['id']}", params={"person": ids["Karim"]})
    assert gone.status_code == 404  # kept to be seen, not corrected


def test_a_correction_that_cant_be_kept_is_refused_in_words(house: tuple[TestClient, dict[str, str]]) -> None:
    client, ids = house
    known = client.get("/api/person-memory", params={"person": ids["Karim"]}).json()
    fact, item = known["groups"][0]["facts"][0], known["items"][0]
    empty = client.put(f"/api/person-memory/facts/{fact['id']}", json={"person": ids["Karim"], "text": " ", "group": "Work"})
    assert (empty.status_code, empty.json()) == (400, {"detail": "A fact needs its words."})
    past = client.put(f"/api/person-memory/items/{item['id']}", json={
        "person": ids["Karim"], "what": "x", "kind": "coming", "weight": "normal", "matters_until": "2000-01-01"})
    assert (past.status_code, past.json()["detail"]) == (
        400, "The day it stops mattering has passed: delete the item instead.")
    # Another person's fact can't be reached through one's own name, and one who never talked has none
    for name in ("Nadia", "Yara"):
        gone = client.delete(f"/api/person-memory/facts/{fact['id']}", params={"person": ids[name]})
        assert gone.status_code == 404
    assert client.get("/api/person-memory", params={"person": ids["Karim"]}).json() == known


def test_each_character_has_its_own_memories_of_a_person(house: tuple[TestClient, dict[str, str]]) -> None:
    client, ids = house
    person = ids["Karim"]
    # Another character knows nothing of what Hiro knows, and can't reach Hiro's facts by their ids
    other = client.get("/api/person-memory", params={"person": person, "character": "sara"}).json()
    assert (other["character_id"], other["groups"], other["items"]) == ("sara", [], [])
    hiro = client.get("/api/person-memory", params={"person": person, "character": "hiro"}).json()
    fact = hiro["groups"][0]["facts"][0]
    assert client.put(f"/api/person-memory/facts/{fact['id']}", json={
        "person": person, "character": "sara", "text": "x", "group": "Work"}).status_code == 404
    assert client.delete(f"/api/person-memory/facts/{fact['id']}",
                         params={"person": person, "character": "sara"}).status_code == 404
    kept = client.put(f"/api/person-memory/facts/{fact['id']}", json={
        "person": person, "character": "hiro", "text": "an engineer", "group": "Work"}).json()
    assert _groups(kept)["Work"] == ["an engineer"]


def test_the_skills_as_they_stand_for_a_person(house: tuple[TestClient, dict[str, str]], tmp_path: Path) -> None:
    client, ids = house
    owner = chat_user_id(tmp_path, ids["Karim"], owner=True)
    age = skill_records.start(tmp_path, owner, "hiro", skill_records.ABOUT_YOU, "his age")
    skill_records.end(tmp_path, age.id, "answered")
    skill_records.start(tmp_path, owner, "hiro", skill_records.ABOUT_YOU, "his weekends")
    body = client.get("/api/person-memory/skills", params={"person": ids["Karim"]}).json()
    assert (body["name"], body["character_id"]) == ("Karim", "hiro")
    [about_you] = [s for s in body["skills"] if s["id"] == "about_you"]
    assert about_you["name"] == "About you" and about_you["built_in"] is True
    assert about_you["when"].startswith("keep using this skill from time to time")
    assert "A friend gets to know someone over months" in about_you["text"]
    assert about_you["status"].startswith("You know 2 things about them (Work, Likes). Asked, no answer yet: his weekends (")
    # Its record, the newest first, each with how it ended
    assert [(e["what"], e["ended"]) for e in about_you["record"]] == [("his weekends", ""), ("his age", "answered")]
    # One who never talked to Hiro: the skill with nothing known and no record, and no chat user made by the read
    yara = client.get("/api/person-memory/skills", params={"person": ids["Yara"]}).json()
    [hers] = [s for s in yara["skills"] if s["id"] == "about_you"]
    assert hers["record"] == [] and hers["status"] == "You know nothing about them for this skill yet."
    # Another character has its own record with the person
    sara = client.get("/api/person-memory/skills", params={"person": ids["Karim"], "character": "sara"}).json()
    assert [s["record"] for s in sara["skills"] if s["id"] == "about_you"] == [[]]
    assert client.get("/api/person-memory/skills", params={"person": "nobody"}).status_code == 404
