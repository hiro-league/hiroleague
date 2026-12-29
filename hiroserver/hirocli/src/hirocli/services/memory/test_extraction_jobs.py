"""Memory extraction as a job (Hiro Row 1 - Mind B): the one writer of About you and short-term memory.

- A turn sets its conversation's job: due now once enough exchanges wait, else for when the conversation is quiet.
- A run reads the exchanges past the bookmark, applies the edits and moves the bookmark, and keeps the run.
- A failed AI call leaves the bookmark: the next run reads the same exchanges; on the last try they are passed over.
- No model to run now, an AI limit used, or remembering switched off asks for a later time: no failure counted.
- Long-term memory's switches don't reach it: it needs no memory graph.
- A conversation's older history isn't read: its first bookmark is set just before the turn that sets it.
- The run is the story core.memory_extraction, titled with the person and what it changed.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_commons.logging_foundation.line import ATTRIBUTES
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_iso, utc_now

from hirocli.domain import person_memory as pm
from hirocli.domain import skill_records, skill_uses, wake_ups
from hirocli.domain.conversation_channel import create_channel, delete_channel
from hirocli.domain.data_store import data_db_path, ensure_data_db, get_default_user_id
from hirocli.domain.memory_ingest_cursor import SWEEP_PURPOSE, get_read_to, save_purpose
from hirocli.domain.message_store import _sync_save
from hirocli.domain.person_memory import AskEdit, Edits, FactEdit, ItemEdit, Stands
from hirocli.runtime.scheduler import JobFailed, JobRun, Later
from hirocli.services.memory import extraction, extraction_jobs
from hirocli.services.memory.extraction import ExtractionError
from hirocli.services.memory.extraction_jobs import ALLOWED, LIMIT_WAIT, OFF_WAIT, PART, MemoryExtractions, to_read
from hirocli.services.skills import registry

CHARACTER = "agent-a"
# The skills the owner switched off, for the test (the fixture empties it)
SKILLS_OFF: list[str] = []


class _FakeModel:
    """Memory extraction's model: answers each call with the next scripted answer (or raises it), and keeps what it
    was sent."""

    def __init__(self) -> None:
        self.answers: list[Any] = []
        self.sent: list[str] = []

    async def ainvoke(self, messages: list[Any]) -> Any:
        self.sent.append(messages[-1].content)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return {"raw": None, "parsed": answer, "parsing_error": None}


@pytest.fixture
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    ensure_data_db(tmp_path)
    prefs = SimpleNamespace(current=SimpleNamespace(memory=SimpleNamespace(person=SimpleNamespace(prompt="PROMPT")),
                                                    chat=SimpleNamespace(skills_off=SKILLS_OFF)))
    SKILLS_OFF.clear()
    monkeypatch.setattr("hirocli.runtime.preferences_runtime.preferences_runtime_for", lambda _path: prefs)
    return tmp_path


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> _FakeModel:
    fake = _FakeModel()
    monkeypatch.setattr(extraction, "_model", lambda _path: (fake, "fake:model", ""))
    return fake


# The days an item that is over is kept to be seen (``memory.person.over_kept_days``)
KEPT = 30


def _prefs(*, enabled: bool = True, long_term: bool = True, turns: int = 2, size: int = 30) -> SimpleNamespace:
    return SimpleNamespace(memory=SimpleNamespace(
        enabled=long_term, user_name="Misho",
        extraction=SimpleNamespace(enabled=long_term, idle_flush_hours=12),
        person=SimpleNamespace(enabled=enabled, extraction_turns=turns, short_term_size=size, new_items_per_run=5, over_kept_days=KEPT)))


def _at(minutes_ago: float) -> str:
    return utc_iso(utc_now() - timedelta(minutes=minutes_ago))


def _exchange(ws: Path, cid: int, n: int, said: str, *, minutes_ago: float, answered: bool = True) -> str:
    """One exchange of a conversation: the person's message ``u<cid>-<n>`` and, when answered, Hiro's reply."""
    uid = f"u{cid}-{n}"
    _sync_save(ws, external_id=uid, channel_id=cid, user_id=None, sender_type="user", sender_id="x",
               content_type="text", body=said, metadata=None, created_at=_at(minutes_ago))
    if answered:
        _sync_save(ws, external_id=f"a{cid}-{n}", channel_id=cid, user_id=None, sender_type="agent", sender_id="x",
                   content_type="text", body="I see.", metadata={"in_reply_to": uid}, created_at=_at(minutes_ago - 0.1))
    return uid


def _conversation(ws: Path, name: str = "Kitchen") -> int:
    return create_channel(ws, name=name, character_id=CHARACTER).id


def _turn(ws: Path, cid: int, message_id: str, prefs: SimpleNamespace | None = None) -> None:
    extraction_jobs.after_turn(ws, cid, (prefs or _prefs()).memory, message_id=message_id)


def _job(ws: Path, cid: int) -> wake_ups.Job:
    job = wake_ups.get(ws, PART, save_purpose(cid))
    assert job is not None
    return job


def _run(ws: Path, cid: int, prefs: SimpleNamespace | None = None) -> Later | None:
    part = MemoryExtractions(ws, lambda: prefs or _prefs())
    return asyncio.run(part.run(JobRun(ws, _job(ws, cid))))


def _two_exchanges(ws: Path) -> int:
    """A conversation with two exchanges past its bookmark, its job due now."""
    cid = _conversation(ws)
    first = _exchange(ws, cid, 1, "I work on my own software projects", minutes_ago=10)
    _turn(ws, cid, first)
    second = _exchange(ws, cid, 2, "My blood test results come on Tuesday", minutes_ago=5)
    _turn(ws, cid, second)
    return cid


def _edits() -> Edits:
    until = (utc_now().astimezone() + timedelta(days=5)).date().isoformat()
    return Edits(facts=[FactEdit(skill="About you", group="Work", fact="his own software projects")],
                 items=[ItemEdit(kind="coming", what="blood test results", weight="major", matters_until=until)])


def _runs(ws: Path) -> list[dict[str, Any]]:
    with opened(data_db_path(ws)) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute("SELECT * FROM extraction_runs ORDER BY id")]


def _held(ws: Path) -> tuple[list[str], list[str]]:
    user, today = get_default_user_id(ws), utc_now().astimezone().date().isoformat()
    return ([f.fact for g in pm.about(ws, user, CHARACTER) for f in g.facts],
            [i.what for i in pm.items(ws, user, CHARACTER, today)])


# -- what is read ------------------------------------------------------------------------------------------------------


def _row(ext: str, sender: str, reply_to: str = "") -> dict[str, Any]:
    return {"external_id": ext, "sender_type": sender, "body": ext,
            "metadata": {"in_reply_to": reply_to} if reply_to else {}}


def test_a_message_still_waiting_for_its_reply_is_left_for_the_next_run() -> None:
    rows = [_row("u1", "user"), _row("a1", "agent", "u1"), _row("own", "agent"), _row("u2", "user"),
            _row("u3", "user")]
    assert [r["external_id"] for r in to_read(rows, quiet=False)] == ["u1", "a1"]
    assert [r["external_id"] for r in to_read(rows, quiet=True)] == ["u1", "a1", "own", "u2", "u3"]
    # Quiet, what Hiro said on his own is read even when the person said nothing: his days of a thing count
    assert [r["external_id"] for r in to_read([_row("own", "agent")], quiet=True)] == ["own"]


def test_a_message_answered_with_an_emoji_alone_is_read_as_a_whole_exchange_and_the_emoji_is_no_ones_words() -> None:
    answered = {**_row("u2", "user"), "metadata": {"agent": {"status": "completed"}, "emojis": {"hiro": "😂"}}}
    rows = [_row("u1", "user"), _row("a1", "agent", "u1"), answered]
    read = to_read(rows, quiet=False)
    assert [r["external_id"] for r in read] == ["u1", "a1", "u2"] and "😂" not in str(read[-1]["body"])
    # While its turn runs, the emoji may go before the words: its reply is waited for
    answered["metadata"]["agent"]["status"] = "running"
    assert [r["external_id"] for r in to_read(rows, quiet=False)] == ["u1", "a1"]


# -- a turn sets the job -------------------------------------------------------------------------------------------------


def test_a_turn_sets_the_job_for_when_the_conversation_is_quiet_then_now_once_enough_exchanges_wait(ws: Path) -> None:
    cid = _conversation(ws)
    first = _exchange(ws, cid, 1, "hello", minutes_ago=10)
    _turn(ws, cid, first)
    assert _job(ws, cid).at > utc_now() + timedelta(hours=11)
    second = _exchange(ws, cid, 2, "more", minutes_ago=5)
    _turn(ws, cid, second)
    assert _job(ws, cid).at <= utc_now()


def test_a_conversations_older_history_isnt_read(ws: Path, model: _FakeModel) -> None:
    cid = _conversation(ws)
    _exchange(ws, cid, 1, "something from long ago", minutes_ago=600)
    new = _exchange(ws, cid, 2, "I moved to Alexandria", minutes_ago=5)
    _turn(ws, cid, new, _prefs(turns=1))
    assert get_read_to(ws, cid) == {"last_read_id": f"a{cid}-1", "last_read_at": _read_at(ws, f"a{cid}-1")}
    model.answers.append(Edits())
    _run(ws, cid, _prefs(turns=1))
    assert "Alexandria" in model.sent[0] and "long ago" not in model.sent[0]


def _read_at(ws: Path, external_id: str) -> str:
    with opened(data_db_path(ws)) as conn:
        return str(conn.execute("SELECT created_at FROM messages WHERE external_id = ?", (external_id,)).fetchone()[0])


def test_nothing_is_set_while_remembering_is_off(ws: Path) -> None:
    cid = _conversation(ws)
    uid = _exchange(ws, cid, 1, "hello", minutes_ago=5)
    _turn(ws, cid, uid, _prefs(enabled=False))
    assert wake_ups.get(ws, PART, save_purpose(cid)) is None


def test_with_long_term_memory_off_a_turn_is_read_and_its_edits_kept(ws: Path, model: _FakeModel) -> None:
    cid = _conversation(ws)
    for n, said in enumerate(("I work on my own software projects", "My blood test results come on Tuesday"), 1):
        _turn(ws, cid, _exchange(ws, cid, n, said, minutes_ago=10 - n), _prefs(long_term=False))
    model.answers.append(_edits())
    assert _run(ws, cid, prefs=_prefs(long_term=False)) is None
    assert _held(ws) == (["his own software projects"], ["blood test results"])


# -- a run ---------------------------------------------------------------------------------------------------------------


def test_a_run_writes_the_edits_moves_the_bookmark_and_keeps_the_run(ws: Path, model: _FakeModel) -> None:
    cid = _two_exchanges(ws)
    model.answers.append(_edits())
    assert _run(ws, cid) is None
    assert _held(ws) == (["his own software projects"], ["blood test results"])
    assert get_read_to(ws, cid)["last_read_id"] == f"u{cid}-2"  # type: ignore[index]
    # It was given both exchanges, with who said what, and the notes as they stood
    assert "Misho: I work on my own software projects" in model.sent[0]
    assert "Misho: My blood test results come on Tuesday" in model.sent[0] and "agent-a: I see." in model.sent[0]
    assert "ABOUT Misho: nothing yet" in model.sent[0]
    [run] = _runs(ws)
    assert run["outcome"] == "1 fact, 1 item" and run["person"] == "Misho" and run["channel_id"] == cid
    assert '"kind": "fact_added"' in run["edits"] and "blood test results" in run["edits"]
    assert "My blood test results come on Tuesday" in run["exchanges"]


def test_the_next_run_is_given_the_notes_with_their_ids_and_reads_only_what_is_new(ws: Path,
                                                                                    model: _FakeModel) -> None:
    cid = _two_exchanges(ws)
    model.answers.append(_edits())
    _run(ws, cid)
    for n, said in ((3, "The results came back fine"), (4, "I'm relieved")):
        _turn(ws, cid, _exchange(ws, cid, n, said, minutes_ago=3 - n * 0.5))
    item = pm.items(ws, get_default_user_id(ws), CHARACTER, utc_now().astimezone().date().isoformat())[0]
    model.answers.append(Edits(closed_items=[item.id]))
    _run(ws, cid)
    assert f"[{item.id}] coming · major" in model.sent[1] and "] his own software projects" in model.sent[1]
    assert "The results came back fine" in model.sent[1] and "I work on my own" not in model.sent[1]
    assert _held(ws) == (["his own software projects"], [])


def test_what_the_person_says_of_an_item_that_is_over_changes_that_item(ws: Path, model: _FakeModel) -> None:
    """A fix: a trip told about once it was over wasn't shown to the run, which kept a second one."""
    cid = _two_exchanges(ws)
    model.answers.append(_edits())
    _run(ws, cid)
    user, today = get_default_user_id(ws), utc_now().astimezone().date().isoformat()
    item = pm.items(ws, user, CHARACTER, today)[0]
    pm.apply(ws, user, CHARACTER, Edits(closed_items=[item.id]), day=today, today=today, size=30, most_new=5)
    assert _held(ws)[1] == []
    for n, said in ((3, "The results came back fine"), (4, "I'm relieved")):
        _turn(ws, cid, _exchange(ws, cid, n, said, minutes_ago=3 - n * 0.5))
    model.answers.append(Edits(items=[ItemEdit(id=item.id, kind="happened", what="the blood test came back fine")]))
    _run(ws, cid)
    assert f"- [{item.id}] coming · major · over, ended {today}: blood test results" in model.sent[1]
    assert [(i.id, i.what) for i in pm.items(ws, user, CHARACTER, today)] == [(item.id, "the blood test came back fine")]
    assert pm.over(ws, user, CHARACTER, today) == []


def test_too_few_exchanges_wait_until_the_conversation_is_quiet(ws: Path, model: _FakeModel) -> None:
    cid = _conversation(ws)
    _turn(ws, cid, _exchange(ws, cid, 1, "hello", minutes_ago=5))
    wake_ups.set_job(ws, PART, save_purpose(cid), utc_now())  # woken early
    assert _run(ws, cid) is None
    assert model.sent == [] and _job(ws, cid).at > utc_now() + timedelta(hours=11)


def test_a_quiet_conversation_is_read_whatever_it_holds(ws: Path, model: _FakeModel) -> None:
    cid = _conversation(ws)
    _turn(ws, cid, _exchange(ws, cid, 1, "I have two kids", minutes_ago=13 * 60))
    _exchange(ws, cid, 2, "and a dog", minutes_ago=13 * 60 - 1, answered=False)
    wake_ups.set_job(ws, PART, save_purpose(cid), utc_now())
    model.answers.append(Edits(facts=[FactEdit(skill="About you", group="Family", fact="two kids and a dog")]))
    assert _run(ws, cid) is None
    assert "and a dog" in model.sent[0]
    assert _held(ws)[0] == ["two kids and a dog"] and get_read_to(ws, cid)["last_read_id"] == f"u{cid}-2"  # type: ignore[index]


# -- failures ------------------------------------------------------------------------------------------------------------


def test_a_failed_call_leaves_the_bookmark_and_the_next_run_reads_the_same_exchanges(
        ws: Path, model: _FakeModel, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    cid = _two_exchanges(ws)
    before = get_read_to(ws, cid)
    model.answers.append(RuntimeError("the provider is away"))
    with pytest.raises(JobFailed) as failed:
        _run(ws, cid)
    assert failed.value.words == extraction_jobs.FAILED_WORDS
    assert get_read_to(ws, cid) == before and _held(ws) == ([], [])
    warnings = [r for r in caplog.records if "its AI call failed" in r.getMessage()]
    assert len(warnings) == 1 and warnings[0].levelno == logging.WARNING
    assert [r["outcome"] for r in _runs(ws)] == ["failed"]
    # A turn meanwhile leaves the failing job to its tries
    wake_ups.failed_once(ws, _job(ws, cid), "failed", utc_now())
    _turn(ws, cid, _exchange(ws, cid, 3, "one more thing", minutes_ago=1))
    assert _job(ws, cid).failures == 1
    model.answers.append(_edits())
    assert _run(ws, cid) is None
    assert "I work on my own software projects" in model.sent[1] and "one more thing" in model.sent[1]
    assert _held(ws) == (["his own software projects"], ["blood test results"])


def test_an_answer_that_cant_be_read_is_a_failure(ws: Path, model: _FakeModel) -> None:
    cid = _two_exchanges(ws)
    model.answers.append(None)  # no structured answer
    with pytest.raises(JobFailed):
        _run(ws, cid)
    assert get_read_to(ws, cid)["last_read_id"] == ""  # type: ignore[index]


def test_on_its_last_try_the_exchanges_are_passed_over(ws: Path, model: _FakeModel,
                                                        caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    cid = _two_exchanges(ws)
    for _ in range(ALLOWED - 1):
        wake_ups.failed_once(ws, _job(ws, cid), "failed", utc_now())
    model.answers.append(RuntimeError("still away"))
    assert _run(ws, cid) is None
    assert get_read_to(ws, cid)["last_read_id"] == f"u{cid}-2" and _held(ws) == ([], [])  # type: ignore[index]
    assert [r["outcome"] for r in _runs(ws)] == ["passed over"]
    assert any("passed over after 3 tries" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize(("error", "wait"), [
    (ExtractionError("Memory extraction is off: it has no AI profile.", waits=True), OFF_WAIT),
    (ExtractionError("Memory extraction waits: its AI limit is used.", waits=True, limit=True), LIMIT_WAIT),
])
def test_no_model_or_a_used_limit_asks_for_a_later_time_with_no_failure(
        ws: Path, monkeypatch: pytest.MonkeyPatch, error: ExtractionError, wait: timedelta) -> None:
    cid = _two_exchanges(ws)

    def no_model(_path: Path) -> Any:
        raise error

    monkeypatch.setattr(extraction, "_model", no_model)
    before = get_read_to(ws, cid)
    answer = _run(ws, cid)
    assert isinstance(answer, Later) and abs((answer.at - utc_now()) - wait) < timedelta(minutes=1)
    assert get_read_to(ws, cid) == before and _runs(ws) == []


def test_remembering_switched_off_asks_for_a_later_time(ws: Path, model: _FakeModel) -> None:
    cid = _two_exchanges(ws)
    assert isinstance(_run(ws, cid, _prefs(enabled=False)), Later)
    assert model.sent == []


def test_a_deleted_conversation_takes_its_bookmark_and_its_job_does_nothing(ws: Path, model: _FakeModel) -> None:
    _conversation(ws, "First")  # the primary conversation can't be deleted
    cid = _conversation(ws, "Second")
    _turn(ws, cid, _exchange(ws, cid, 1, "hello", minutes_ago=5))
    delete_channel(ws, cid)
    assert get_read_to(ws, cid) is None
    assert _run(ws, cid) is None and model.sent == []


# -- the sweep and the story ---------------------------------------------------------------------------------------------


def test_the_daily_sweep_is_set_once_and_removes_what_has_been_over_past_the_days_it_is_kept(ws: Path) -> None:
    extraction_jobs.plan_sweep(ws)
    sweep = wake_ups.get(ws, PART, SWEEP_PURPOSE)
    assert sweep is not None and sweep.every_s == 86400
    extraction_jobs.plan_sweep(ws)
    assert wake_ups.get(ws, PART, SWEEP_PURPOSE).version == sweep.version  # type: ignore[union-attr]
    user, today = get_default_user_id(ws), utc_now().astimezone().date()
    # Something minor that happened stays three days from the day it was spoken of (``HAPPENED_DAYS``); then it is
    # over, and kept to be seen for the owner's days
    for what, ago in (("the party", 5), ("the old party", KEPT + 5)):
        day = (today - timedelta(days=ago)).isoformat()
        pm.apply(ws, user, CHARACTER, Edits(items=[ItemEdit(kind="happened", what=what, weight="minor")]),
                 day=day, today=day, size=30, most_new=5)
    asyncio.run(MemoryExtractions(ws, _prefs).run(JobRun(ws, sweep)))
    with opened(data_db_path(ws)) as conn:
        assert [r[0] for r in conn.execute("SELECT what FROM short_term_items")] == ["the party"]


def test_a_run_is_the_memory_extraction_story_titled_with_the_person_and_what_it_changed(
        ws: Path, model: _FakeModel, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    cid = _two_exchanges(ws)
    model.answers.append(_edits())
    _run(ws, cid)
    fields = [getattr(r, ATTRIBUTES, {}) or {} for r in caplog.records]
    named = [f for f in fields if f.get("story.name") == "core.memory_extraction"]
    assert named and named[0]["story.kind"] == "job"
    titles = {f.get("story.title") for f in named}
    assert "Misho: reading 2 exchange(s)" in titles and "Misho: 1 fact, 1 item" in titles


def test_a_run_with_too_few_exchanges_names_no_story(ws: Path, model: _FakeModel,
                                                      caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    cid = _conversation(ws)
    _turn(ws, cid, _exchange(ws, cid, 1, "hello", minutes_ago=5))
    _run(ws, cid)
    assert not [r for r in caplog.records if (getattr(r, ATTRIBUTES, {}) or {}).get("story.name")]


# -- the answer to a conversation Hiro started -------------------------------------------------------------------------


def _hiro_started(ws: Path, cid: int, said: str, *, minutes_ago: float) -> None:
    _sync_save(ws, external_id=f"start{cid}", channel_id=cid, user_id=None, sender_type="agent", sender_id="x",
               content_type="text", body=said, metadata={"said": {"kind": "started", "stamp": {"skill": ""}}},
               created_at=_at(minutes_ago))


def test_the_answer_to_a_conversation_hiro_started_is_read_at_once(ws: Path, model: _FakeModel) -> None:
    cid = _conversation(ws)
    first = _exchange(ws, cid, 1, "Good night", minutes_ago=600)
    prefs = _prefs(turns=5)
    _turn(ws, cid, first, prefs)
    assert _job(ws, cid).at > utc_now() + timedelta(hours=1)  # one exchange of five: it waits for the quiet
    _hiro_started(ws, cid, "How did the interview go?", minutes_ago=30)
    answer = _exchange(ws, cid, 2, "I got the job!", minutes_ago=5)
    _turn(ws, cid, answer, prefs)
    assert _job(ws, cid).at <= utc_now()  # due now, whatever the count of exchanges
    model.answers.append(Edits())
    assert _run(ws, cid, prefs) is None
    assert "How did the interview go?" in model.sent[0] and "I got the job!" in model.sent[0]
    assert get_read_to(ws, cid)["last_read_id"] == answer  # type: ignore[index]


def test_a_run_keeps_what_it_was_given(ws: Path, model: _FakeModel) -> None:
    cid = _two_exchanges(ws)
    pm.apply(ws, get_default_user_id(ws), CHARACTER,
             Edits(facts=[FactEdit(skill="About you", group="Family", fact="two kids")]),
             day="2026-01-01", today="2026-01-01", size=30, most_new=5)
    model.answers.append(_edits())
    _run(ws, cid)
    given = json.loads(_runs(ws)[-1]["given"])
    assert given["items"] == [] and given["asks"] == [] and given["about"][0]["group"] == "About you / Family"
    # The next run is given it, and once it is over, the same item marked so
    [item] = pm.items(ws, get_default_user_id(ws), CHARACTER, utc_now().astimezone().date().isoformat())
    today = utc_now().astimezone().date().isoformat()
    pm.apply(ws, get_default_user_id(ws), CHARACTER, Edits(closed_items=[item.id]), day=today, today=today, size=30,
             most_new=5)
    for n in (3, 4):
        _turn(ws, cid, _exchange(ws, cid, n, "hello again", minutes_ago=3 - n * 0.5))
    model.answers.append(Edits())
    _run(ws, cid)
    [shown] = json.loads(_runs(ws)[-1]["given"])["items"]
    assert shown.startswith("blood test results") and shown.endswith(f"over, ended {today}")
    # each fact as memory extraction read it, who spoke of it included
    fact = given["about"][0]["facts"][0]
    assert fact.startswith("two kids (Misho: 1 day (Jan 1") and fact.endswith("agent-a: not yet)")


# -- the skills' questions and uses -----------------------------------------------------------------------------------


def test_a_run_is_given_the_questions_that_wait_and_ends_the_ones_the_person_answered_or_refused(
        ws: Path, model: _FakeModel) -> None:
    me = get_default_user_id(ws)
    age = skill_records.start(ws, me, CHARACTER, skill_records.ABOUT_YOU, "his age")
    skill_records.start(ws, me, CHARACTER, skill_records.ABOUT_YOU, "his weekends")
    done = skill_records.start(ws, me, CHARACTER, skill_records.ABOUT_YOU, "his work")
    skill_records.end(ws, done.id, "answered")
    skill_records.start(ws, me, "another", skill_records.ABOUT_YOU, "another character's question")
    cid = _two_exchanges(ws)
    model.answers.append(Edits(facts=[FactEdit(skill="About you", group="Basics", fact="He is 44")],
                               asks=[AskEdit(id=age.id, ended="answered"),
                                     AskEdit(question="what he earns", ended="refused")]))
    assert _run(ws, cid) is None
    # It was given the open questions of this person's with this character, each with its id, and no other
    assert f"- [{age.id}] About you: his age (asked " in model.sent[0] and "his weekends" in model.sent[0]
    assert "QUESTIONS ASKED (what agent-a asked Misho about themselves" in model.sent[0]
    assert "his work" not in model.sent[0] and "another character's question" not in model.sent[0]
    assert [(e.what, e.ended) for e in skill_records.entries(ws, me, CHARACTER, skill_records.ABOUT_YOU)] == [
        ("his age", "answered"), ("his weekends", ""), ("his work", "answered"), ("what he earns", "refused")]
    run = _runs(ws)[-1]
    assert run["outcome"] == "1 fact, 2 questions"
    assert json.loads(run["given"])["asks"] == ["his age", "his weekends"]
    assert [(e["kind"], e["what"]) for e in json.loads(run["edits"])][1:] == [
        ("ask_answered", "his age"), ("ask_refused", "what he earns")]


def test_a_run_says_where_each_use_in_its_exchanges_stands_but_never_over_hiros_own_note(
        ws: Path, model: _FakeModel) -> None:
    me = get_default_user_id(ws)
    cid = _two_exchanges(ws)
    note = skill_uses.Leave("lost_interest", "Hiro's own note")
    about = skill_records.ABOUT_YOU
    skill_uses.write_reply(ws, character_id=CHARACTER, message_id=f"u{cid}-1", read=[about], left={about: note})
    skill_uses.write_reply(ws, character_id=CHARACTER, message_id=f"u{cid}-2", read=[about], left={})
    left, on = skill_uses.of_person(ws, me, CHARACTER)
    model.answers.append(Edits(stands=[Stands(id=on.id, where="Asked about his work,\n his family is left"),
                                       Stands(id=left.id, where="something else"), Stands(id=999, where="x")]))
    assert _run(ws, cid) is None
    assert "SKILLS USED (each time agent-a used one in these exchanges, with its id):" in model.sent[0]
    assert f"- [{left.id}] About you, since " in model.sent[0] and ": left by agent-a\n" in model.sent[0]
    assert f"- [{on.id}] About you, since " in model.sent[0] and ": goes on\n" in model.sent[0]
    assert [u.stands for u in skill_uses.of_person(ws, me, CHARACTER)] == [
        "Hiro's own note", "Asked about his work, his family is left"]
    edits = json.loads(_runs(ws)[-1]["edits"])
    assert [e["kind"] for e in edits] == ["skill_stands", "not_applied", "not_applied"]


def test_a_question_nobody_answered_in_a_reply_is_kept_waiting_since_the_exchange(ws: Path, model: _FakeModel) -> None:
    cid = _two_exchanges(ws)
    model.answers.append(Edits(asks=[AskEdit(skill="About you", question="his weekends", ended="waiting"),
                                     AskEdit(skill="no such skill", question="his pets", ended="waiting")]))
    assert _run(ws, cid) is None
    kept = skill_records.entries(ws, get_default_user_id(ws), CHARACTER, open_only=True)
    assert [(e.skill, e.what) for e in kept] == [("about_you", "his weekends"), ("about_you", "his pets")]
    assert kept[0].started_at[:16] == _read_at(ws, f"a{cid}-2")[:16]
    assert _runs(ws)[-1]["outcome"] == "2 questions"


# -- each skill's own facts --------------------------------------------------------------------------------------------


def _filed(ws: Path) -> dict[str, dict[str, list[str]]]:
    """What is known of the owner, by skill and group."""
    found: dict[str, dict[str, list[str]]] = {}
    for g in pm.about(ws, get_default_user_id(ws), CHARACTER):
        found.setdefault(g.skill, {})[g.name] = [f.fact for f in g.facts]
    return found


def _add_skill(ws: Path, skill_id: str, text: str) -> Path:
    file = registry.house_dir(ws) / skill_id / registry.SKILL_FILE
    file.parent.mkdir(parents=True)
    file.write_text(text, encoding="utf-8")
    return file


GARDEN = "name: Garden\nwhen: they speak of their plants\nkeep: what they grow and how it does\n\nTalk of plants.\n"


def test_a_film_named_while_about_you_is_in_use_is_kept_under_media(ws: Path, model: _FakeModel) -> None:
    cid = _two_exchanges(ws)
    skill_uses.write_reply(ws, character_id=CHARACTER, message_id=f"u{cid}-1", read=[skill_records.ABOUT_YOU], left={})
    model.answers.append(Edits(facts=[FactEdit(skill="Media", group="Films", fact="loved Hamnet, for its quiet"),
                                      FactEdit(skill="About you", group="Family", fact="two kids"),
                                      FactEdit(skill="Cooking", group="Food", fact="no mushrooms")]))
    assert _run(ws, cid) is None
    # It was given every skill with its keep line, whichever was in use
    sent = model.sent[0]
    assert "\n\nTHE CHARACTER'S SKILLS (each with its keep line):\n- About you: lasting facts about them" in sent
    assert "\n- Media: what they watched, read or listened to and what they thought of it;" in sent
    assert "SKILLS USED" in sent and "] About you, since" in sent
    # A name that is no skill's is About you's, the home of what fits no other
    assert _filed(ws) == {"media": {"Films": ["loved Hamnet, for its quiet"]},
                          "about_you": {"Family": ["two kids"], "Food": ["no mushrooms"]}}
    assert [e["where"] for e in json.loads(_runs(ws)[-1]["edits"])] == [
        "Media / Films", "About you / Family", "About you / Food"]


def test_a_third_skill_is_one_text_file_and_taking_it_away_leaves_its_facts_to_the_owner(
        ws: Path, model: _FakeModel) -> None:
    file = _add_skill(ws, "garden", GARDEN)
    cid = _two_exchanges(ws)
    model.answers.append(Edits(facts=[FactEdit(skill="Garden", group="Balcony", fact="grows basil")]))
    assert _run(ws, cid) is None
    assert "\n- Garden: what they grow and how it does\n" in model.sent[0]
    assert _filed(ws) == {"garden": {"Balcony": ["grows basil"]}}
    # The next run reads the fact under its skill
    _turn(ws, cid, _exchange(ws, cid, 3, "The basil is huge", minutes_ago=4))
    _turn(ws, cid, _exchange(ws, cid, 4, "And I planted mint", minutes_ago=3))
    model.answers.append(Edits())
    assert _run(ws, cid) is None
    assert "\nGarden / Balcony\n- [" in model.sent[1] and "] grows basil (" in model.sent[1]
    # Its file gone, neither the skill nor its facts are read, and the facts stay
    file.unlink()
    _turn(ws, cid, _exchange(ws, cid, 5, "The mint too", minutes_ago=2))
    _turn(ws, cid, _exchange(ws, cid, 6, "Good soil", minutes_ago=1))
    model.answers.append(Edits())
    assert _run(ws, cid) is None
    assert "Garden" not in model.sent[2] and "basil" not in model.sent[2].split("THE NEW EXCHANGES:")[0]
    assert _filed(ws) == {"garden": {"Balcony": ["grows basil"]}}


def test_a_skill_with_no_keep_line_remembers_nothing_of_its_own(ws: Path, model: _FakeModel) -> None:
    _add_skill(ws, "jokes", "name: Jokes\nwhen: they want a laugh\n\nTell one.\n")
    cid = _two_exchanges(ws)
    model.answers.append(Edits(facts=[FactEdit(skill="Jokes", group="Humour", fact="likes dry jokes")],
                               asks=[AskEdit(skill="Jokes", question="his favourite joke", ended="waiting")]))
    assert _run(ws, cid) is None
    assert "\n- Jokes\n" in model.sent[0]
    assert _filed(ws) == {"about_you": {"Humour": ["likes dry jokes"]}}
    # What it asked is still its own
    assert [e.skill for e in skill_records.entries(ws, get_default_user_id(ws), CHARACTER)] == ["jokes"]


def test_no_fact_is_filed_under_a_skill_switched_off_while_the_run_asked_and_its_own_stay(
        ws: Path, model: _FakeModel, monkeypatch: pytest.MonkeyPatch) -> None:
    cid = _two_exchanges(ws)
    pm.apply(ws, get_default_user_id(ws), CHARACTER,
             Edits(facts=[FactEdit(skill="Media", group="Films", fact="loved Severance")]),
             fact_skill=lambda _named, _else: "media", day="2026-01-01", today="2026-01-01", size=30, most_new=5)
    model.answers.append(Edits(facts=[FactEdit(skill="Media", group="Films", fact="loved Hamnet")]))
    ask = extraction.ask

    async def switched_off_meanwhile(*args: Any, **kwargs: Any) -> Any:
        SKILLS_OFF.append("media")
        return await ask(*args, **kwargs)

    monkeypatch.setattr(extraction, "ask", switched_off_meanwhile)
    assert _run(ws, cid) is None
    assert _filed(ws) == {"media": {"Films": ["loved Severance"]}}
    [edit] = json.loads(_runs(ws)[-1]["edits"])
    assert edit["kind"] == "not_applied" and "switched off" in edit["why"]


def test_a_skill_switched_off_is_in_none_of_a_run(ws: Path, model: _FakeModel) -> None:
    me, about = get_default_user_id(ws), skill_records.ABOUT_YOU
    skill_records.start(ws, me, CHARACTER, about, "his age")
    cid = _two_exchanges(ws)
    skill_uses.write_reply(ws, character_id=CHARACTER, message_id=f"u{cid}-1", read=[about], left={})
    SKILLS_OFF.append(about)
    model.answers.append(Edits(asks=[AskEdit(question="his weekends", ended="waiting")]))
    assert _run(ws, cid) is None
    assert "his age" not in model.sent[0] and "SKILLS USED" not in model.sent[0] and "About you" not in model.sent[0]
    assert [e.what for e in skill_records.entries(ws, me, CHARACTER)] == ["his age"]  # nothing new; what it had stays
    [edit] = json.loads(_runs(ws)[-1]["edits"])
    assert edit["kind"] == "not_applied" and "switched off" in edit["why"]


def test_nothing_new_is_kept_of_a_skill_switched_off_while_the_run_asked(ws: Path, model: _FakeModel,
                                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    me, about = get_default_user_id(ws), skill_records.ABOUT_YOU
    cid = _two_exchanges(ws)
    skill_uses.write_reply(ws, character_id=CHARACTER, message_id=f"u{cid}-1", read=[about], left={})
    [use] = skill_uses.of_person(ws, me, CHARACTER)
    model.answers.append(Edits(asks=[AskEdit(question="his weekends", ended="waiting")],
                               stands=[Stands(id=use.id, where="Asked about his work")]))
    ask = extraction.ask

    async def switched_off_meanwhile(*args: Any, **kwargs: Any) -> Any:
        SKILLS_OFF.append(about)
        skill_uses.end(ws, [skill_uses.Over(use, use.began, use.read_at, skill_uses.OFF)])
        return await ask(*args, **kwargs)

    monkeypatch.setattr(extraction, "ask", switched_off_meanwhile)
    assert _run(ws, cid) is None
    assert skill_records.entries(ws, me, CHARACTER) == []
    assert [u.stands for u in skill_uses.of_person(ws, me, CHARACTER)] == [""]


def test_a_use_a_switch_ended_is_in_no_run_once_the_skill_is_on_again(ws: Path, model: _FakeModel) -> None:
    cid = _two_exchanges(ws)
    skill_uses.write_reply(ws, character_id=CHARACTER, message_id=f"u{cid}-1", read=[skill_records.ABOUT_YOU], left={})
    [use] = skill_uses.of_person(ws, get_default_user_id(ws), CHARACTER)
    skill_uses.end(ws, [skill_uses.Over(use, use.began, use.read_at, skill_uses.OFF)])
    model.answers.append(Edits())
    assert _run(ws, cid) is None
    assert "SKILLS USED" not in model.sent[0]


def test_with_no_question_waiting_a_run_is_told_so(ws: Path, model: _FakeModel) -> None:
    cid = _two_exchanges(ws)
    model.answers.append(Edits())
    _run(ws, cid)
    assert "QUESTIONS ASKED: none waiting" in model.sent[0]


def test_a_start_nobody_answered_is_read_once_the_conversation_is_quiet(ws: Path, model: _FakeModel) -> None:
    """What Hiro said on his own counts for his voice even when the person never writes back (Mind B, phase 9)."""
    cid = _conversation(ws)
    first = _exchange(ws, cid, 1, "Dina's birthday is on the 20th, no idea what to get her", minutes_ago=30 * 60)
    _turn(ws, cid, first)
    until = (utc_now().astimezone() + timedelta(days=5)).date().isoformat()
    model.answers.append(Edits(items=[ItemEdit(kind="coming", what="the gift for Dina", matters_until=until)]))
    _run(ws, cid)
    gift = pm.items(ws, get_default_user_id(ws), CHARACTER, utc_now().astimezone().date().isoformat())[0]
    # Hiro brings it up on his own, 13 hours ago; nobody answers. The delivery sets the job, as a reply does.
    started = utc_now() - timedelta(hours=13)
    _sync_save(ws, external_id="start-1", channel_id=cid, user_id=None, sender_type="agent", sender_id="x",
               content_type="text", body="Any gift ideas for Dina yet?", metadata=None, created_at=utc_iso(started))
    extraction_jobs.after_turn(ws, cid, _prefs().memory, message_id="start-1")
    day = started.astimezone().date().isoformat()
    model.answers.append(Edits(spoke_of=[pm.SpokeOf(thing="item", id=gift.id, who="character", on=day)]))
    _run(ws, cid)
    assert "agent-a: Any gift ideas for Dina yet?" in model.sent[-1] and "Misho:" not in model.sent[-1].split(
        "THE NEW EXCHANGES:")[1]
    gift = pm.items(ws, get_default_user_id(ws), CHARACTER, utc_now().astimezone().date().isoformat())[0]
    assert (gift.hiro_first, gift.hiro_days) == (day, 1)
    assert get_read_to(ws, cid)["last_read_id"] == "start-1"  # read once, never again
    assert _runs(ws)[-1]["outcome"] == "1 spoken of"
