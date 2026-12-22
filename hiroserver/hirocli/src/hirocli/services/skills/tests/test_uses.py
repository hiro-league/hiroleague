"""Which skills are in use, and what their messages show (the harness plan, phase 1): ``uses.py`` and ``marks.py`` over
the skills' record, by the rules of ``loaded.py``.

- A conversation runs from one quiet gap to the next. The silence after a message Hiro started it with doesn't end it;
  Hiro starting another one does, when the first was never answered.
- A use goes on while its conversation does, then goes quiet at that conversation's last message.
- A conversation Hiro started keeps its skill's use and its question once, however often it is kept.
- A skill switched off keeps nothing new, and a use going on stops at once, in every chat; on again, it isn't in use.
- A chat's messages say what Hiro took up and left there, and where one went quiet.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hiro_commons.timestamps import utc_iso, utc_now

from hirocli.domain import conversation_channel, skill_records, skill_uses
from hirocli.domain.data_store import ensure_data_db, get_default_user_id
from hirocli.domain.events import get_domain_event_bus
from hirocli.domain.message_store import _sync_history, _sync_save
from hirocli.domain.said import SAID_KEY, STARTED
from hirocli.runtime.agent_graph.chat_history import read_rows
from hirocli.runtime.preference_reactor import PreferenceReactor
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.services.skills import marks, registry, uses
from hirocli.services.skills.loaded import conversation_start, conversation_starts

NOW = utc_now()
QUIET = timedelta(minutes=120)
HIRO = "hiro"
LEFT_IT = skill_uses.Leave("lost_interest", "Asked about his work")


def _at(minutes_ago: float) -> str:
    return utc_iso(NOW - timedelta(minutes=minutes_ago))


# -- the conversations in a chat ------------------------------------------------------------------------------------------


def _row(minutes_ago: float, by: str = "user") -> dict[str, Any]:
    meta = {SAID_KEY: {"kind": STARTED.name, "stamp": {}}} if by == "start" else {}
    return {"external_id": f"{by}{minutes_ago}", "sender_type": "user" if by == "user" else "agent",
            "created_at": _at(minutes_ago), "metadata": meta}


@pytest.mark.parametrize(("rows", "starts"), [
    ([], [0]),
    ([_row(50), _row(49, "agent"), _row(5)], [0]),
    ([_row(300), _row(200), _row(100), _row(5)], [0]),  # long, with no silence as long as the gap
    ([_row(400), _row(399, "agent"), _row(30)], [0, 2]),  # a silence between
    ([_row(180), _row(179, "agent")], [0, 2]),  # and one since: nothing goes on
    ([_row(3000, "start")], [0]),  # unanswered, days later: it still goes on
    ([_row(3000, "start"), _row(2)], [0]),  # and its late answer is in it
    ([_row(3000, "start"), _row(1500, "start")], [0, 1]),  # until Hiro starts another
    ([_row(3000, "start"), _row(1500, "agent"), _row(2)], [0]),  # a reminder between starts no conversation
    ([_row(400), _row(300, "start")], [0]),  # written in, still going: Hiro's own message joins it
    ([_row(400), _row(200, "start")], [0, 1]),  # gone quiet: it starts one
    ([_row(3000, "start"), _row(2900), _row(5)], [0, 2]),  # answered, then the silence counts
])
def test_where_each_conversation_starts(rows: list[dict[str, Any]], starts: list[int]) -> None:
    assert conversation_starts(rows, NOW, QUIET) == starts
    assert conversation_start(rows, NOW, QUIET) == starts[-1]


# -- a chat ---------------------------------------------------------------------------------------------------------------


@pytest.fixture
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A workspace with two skills of its own."""
    ensure_data_db(tmp_path)
    monkeypatch.setattr(registry, "BUILT_IN_DIR", tmp_path / "none")
    for skill_id, name in (("about_you", "About you"), ("media", "Media")):
        (registry.house_dir(tmp_path) / skill_id).mkdir(parents=True)
        (registry.house_dir(tmp_path) / skill_id / registry.SKILL_FILE).write_text(
            f"name: {name}\nwhen: often\n\nThe text of {name}.\n", encoding="utf-8")
    return tmp_path


def _chat(ws: Path, name: str = "Kitchen") -> int:
    return int(conversation_channel.create_channel(ws, name=name, character_id=HIRO).id)


def _says(ws: Path, chat: int, message_id: str, minutes_ago: float) -> None:
    _sync_save(ws, external_id=message_id, channel_id=chat, user_id=None, sender_type="user", sender_id="x",
               content_type="text", body="hello", metadata=None, created_at=_at(minutes_ago))


def _replies(ws: Path, chat: int, to: str, minutes_ago: float) -> None:
    _sync_save(ws, external_id=f"r-{to}", channel_id=chat, user_id=None, sender_type="agent", sender_id=HIRO,
               content_type="text", body="I see.", metadata={"in_reply_to": to}, created_at=_at(minutes_ago))


def _starts(ws: Path, chat: int, message_id: str, minutes_ago: float, skill: str = "", asks: str = "") -> None:
    stamp = {"skill": skill, "intent": "x", "asks": asks}
    _sync_save(ws, external_id=message_id, channel_id=chat, user_id=None, sender_type="agent", sender_id=HIRO,
               content_type="text", body="Hey", created_at=_at(minutes_ago),
               metadata={SAID_KEY: {"kind": STARTED.name, "by": "hiro", "stamp": stamp}})
    uses.keep_start(ws, message_id, QUIET)


def _turn(ws: Path, chat: int, message_id: str, minutes_ago: float, *, read: tuple[str, ...] = (),
          left: tuple[str, ...] = ()) -> None:
    """The person's message, Hiro's reply, and what the reply did with the skills."""
    _says(ws, chat, message_id, minutes_ago)
    _replies(ws, chat, message_id, minutes_ago - 0.1)
    skill_uses.write_reply(ws, character_id=HIRO, message_id=message_id, read=read, left=dict.fromkeys(left, LEFT_IT))


def _on(ws: Path, chat: int, now: datetime = NOW) -> list[str]:
    """The skills in use in the chat at ``now``, as a turn finds them: the uses gone quiet ended first."""
    rows = read_rows(ws, chat, "")
    uses.settle(ws, chat, rows, now, QUIET)
    return [u.skill for u in uses.in_use(ws, chat, HIRO, rows, now, QUIET)]


def _kept(ws: Path) -> list[tuple[str, str, str, str]]:
    return [(u.skill, u.read_at, u.how, u.ended_in)
            for u in skill_uses.of_person(ws, get_default_user_id(ws), HIRO)]


def test_a_use_goes_on_through_its_conversation_then_goes_quiet_at_its_last_message(ws: Path) -> None:
    chat = _chat(ws)
    _turn(ws, chat, "m-1", 60, read=("about_you",))
    _turn(ws, chat, "m-2", 30)
    assert _on(ws, chat) == ["about_you"]
    assert _on(ws, chat, NOW + timedelta(hours=5)) == []
    assert _kept(ws) == [("about_you", "m-1", "quiet", "r-m-2")]


def test_a_second_use_after_each_ending(ws: Path) -> None:
    chat = _chat(ws)
    _turn(ws, chat, "m-1", 900, read=("about_you",))
    assert _on(ws, chat) == []  # went quiet
    _turn(ws, chat, "m-2", 60, read=("about_you",))
    _turn(ws, chat, "m-3", 50, left=("about_you",))
    assert _on(ws, chat) == []  # left
    _turn(ws, chat, "m-4", 40, read=("about_you",))
    assert _on(ws, chat) == ["about_you"]
    assert _kept(ws) == [("about_you", "m-1", "quiet", "r-m-1"), ("about_you", "m-2", "left", "m-3"),
                         ("about_you", "m-4", "", "")]


def test_two_skills_in_use_one_left_the_other_goes_on(ws: Path) -> None:
    chat = _chat(ws)
    _turn(ws, chat, "m-1", 60, read=("media", "about_you"))
    assert _on(ws, chat) == ["media", "about_you"]
    _turn(ws, chat, "m-2", 50, left=("media",))
    assert _on(ws, chat) == ["about_you"]


def test_a_chat_cleared_with_a_skill_in_use_ends_it_and_keeps_the_record(ws: Path) -> None:
    chat = _chat(ws)
    _turn(ws, chat, "m-1", 60, read=("about_you",))
    conversation_channel.clear_channel_messages(ws, chat)
    assert _on(ws, chat) == [] and _kept(ws) == [("about_you", "m-1", "quiet", "")]
    # a reply written while the chat was cleared keeps nothing: its message is gone
    assert not skill_uses.write_reply(ws, character_id=HIRO, message_id="m-1", read=["media"], left={})


def test_a_first_message_nobody_answers_keeps_its_skill_in_use_until_hiro_starts_something_else(ws: Path) -> None:
    chat = _chat(ws)
    _starts(ws, chat, "s-1", 3000, "about_you", "his weekends")
    assert _on(ws, chat) == ["about_you"]  # two days later
    _starts(ws, chat, "s-2", 60, "media")
    assert _on(ws, chat) == ["media"]
    assert _kept(ws) == [("about_you", "s-1", "quiet", "s-1"), ("media", "s-2", "", "")]
    # what it asked still waits, for the wakes and replies to come
    assert [(e.skill, e.what, e.open) for e in skill_records.entries(ws, get_default_user_id(ws), HIRO)] == [
        ("about_you", "his weekends", True)]


def test_a_start_with_no_skill_ends_the_uses_of_the_conversation_it_replaces(ws: Path) -> None:
    chat = _chat(ws)
    _turn(ws, chat, "m-1", 900, read=("media",))
    _starts(ws, chat, "s-1", 5)
    assert _kept(ws) == [("media", "m-1", "quiet", "r-m-1")]


def test_hiro_writing_first_in_a_conversation_going_on_keeps_its_uses_and_opens_no_second(ws: Path) -> None:
    chat = _chat(ws)
    _turn(ws, chat, "m-1", 60, read=("about_you",))
    _starts(ws, chat, "s-1", 5, "about_you", "his age")
    assert _on(ws, chat) == ["about_you"] and len(_kept(ws)) == 1


def test_keeping_a_start_again_changes_nothing_not_even_once_answered_or_left(ws: Path) -> None:
    chat, me = _chat(ws), get_default_user_id(ws)
    _starts(ws, chat, "s-1", 60, "about_you", "his age")
    [asked] = skill_records.entries(ws, me, HIRO)
    skill_records.end(ws, asked.id, "answered")
    _turn(ws, chat, "m-1", 50, left=("about_you",))
    before = _kept(ws)
    for _start in range(2):
        uses.keep_missed_starts(ws, QUIET)
    assert _kept(ws) == before and [e.ended for e in skill_records.entries(ws, me, HIRO)] == ["answered"]


def test_a_skill_switched_off_keeps_nothing_new_and_what_it_has_stays(ws: Path) -> None:
    chat, me = _chat(ws), get_default_user_id(ws)
    _starts(ws, chat, "s-1", 3000, "about_you", "his age")
    WorkspacePreferencesRuntime(ws).update_many({"chat.skills_off": ["about_you"]})
    _starts(ws, chat, "s-2", 60, "about_you", "his work")
    _starts(ws, chat, "s-3", 50, "", "his pets")  # a question for no skill is About you's
    assert [e.what for e in skill_records.entries(ws, me, HIRO)] == ["his age"]
    assert _kept(ws) == [("about_you", "s-1", "quiet", "s-1")]


def test_a_use_that_cant_be_ended_is_an_error_line_and_isnt_shown_all_the_same(
        ws: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    chat = _chat(ws)
    _turn(ws, chat, "m-1", 900, read=("about_you",))

    def fails(*_args: Any) -> int:
        raise OSError("the disk is full")

    monkeypatch.setattr(skill_uses, "end", fails)
    caplog.set_level(logging.INFO, logger="SKILLS")
    assert _on(ws, chat) == []
    [line] = [r for r in caplog.records if r.levelno >= logging.WARNING and r.name == "SKILLS"]
    assert line.levelno == logging.ERROR and line.exc_info is not None


def test_a_skill_switched_off_while_in_use_stops_at_once_in_every_chat_and_is_not_in_use_again_when_back_on(
        ws: Path, caplog: pytest.LogCaptureFixture) -> None:
    kitchen, second, old = _chat(ws), _chat(ws, "Second"), _chat(ws, "Old")
    _turn(ws, kitchen, "m-1", 20, read=("about_you", "media"))
    _turn(ws, kitchen, "m-2", 10)
    _turn(ws, second, "m-3", 5, read=("about_you",))
    _turn(ws, old, "m-4", 900, read=("about_you",))  # over already: its conversation went quiet, not the switch
    prefs = WorkspacePreferencesRuntime(ws)
    prefs.update_many({"chat.skills_off": ["about_you"]})
    caplog.set_level(logging.INFO, logger="SKILLS")
    uses.stop_switched_off(ws)
    assert _kept(ws) == [("about_you", "m-1", "off", "r-m-2"), ("media", "m-1", "", ""),
                         ("about_you", "m-3", "off", "r-m-3"), ("about_you", "m-4", "quiet", "r-m-4")]
    assert sum("switched off" in r.getMessage() for r in caplog.records if r.name == "SKILLS") == 2
    assert _marked(ws, kitchen)["r-m-2"] == [("off", "About you", "", "")]
    prefs.update_many({"chat.skills_off": []})
    uses.stop_switched_off(ws)
    assert _on(ws, kitchen) == ["media"]
    _turn(ws, kitchen, "m-5", 1, read=("about_you",))
    assert _on(ws, kitchen) == ["media", "about_you"]


def test_a_skill_switched_off_while_in_use_is_stopped_by_the_next_turn_when_the_switch_couldnt(ws: Path) -> None:
    chat = _chat(ws)
    _turn(ws, chat, "m-1", 20, read=("about_you",))
    WorkspacePreferencesRuntime(ws).update_many({"chat.skills_off": ["about_you"]})
    assert _on(ws, chat) == [] and _kept(ws) == [("about_you", "m-1", "off", "r-m-1")]


def test_uses_a_switch_couldnt_stop_are_an_error_line_and_the_core_goes_on(
        ws: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    def fails(*_args: Any) -> list[int]:
        raise OSError("the disk is full")

    WorkspacePreferencesRuntime(ws).update_many({"chat.skills_off": ["about_you"]})
    monkeypatch.setattr(skill_uses, "chats_using", fails)
    caplog.set_level(logging.INFO, logger="SKILLS")
    uses.stop_switched_off(ws)
    [line] = [r for r in caplog.records if r.levelno >= logging.WARNING and r.name == "SKILLS"]
    assert line.levelno == logging.ERROR and line.exc_info is not None


@pytest.mark.asyncio
async def test_saving_the_switch_stops_the_use(ws: Path) -> None:
    chat = _chat(ws)
    _turn(ws, chat, "m-1", 20, read=("about_you",))
    prefs = WorkspacePreferencesRuntime(ws)  # the file's first save is said too: before anything listens
    bus = get_domain_event_bus()
    bus.reset()
    bus.attach_loop(asyncio.get_running_loop())
    reactor, done = PreferenceReactor(ws, bus=bus), asyncio.Event()

    async def switched(*args: Any) -> None:
        await uses.switched(*args)
        done.set()

    try:
        reactor.on_change("chat.skills_off", switched, key="skills-switch", debounce_ms=0)
        await asyncio.to_thread(prefs.update_many, {"chat.skills_off": ["about_you"]})
        await asyncio.wait_for(done.wait(), 10)
    finally:
        reactor.close()
        bus.reset()
    assert [how for _, _, how, _ in _kept(ws)] == ["off"]


# -- on the chat's messages -----------------------------------------------------------------------------------------------


def _marked(ws: Path, chat: int) -> dict[str, list[tuple[str, str, str, str]]]:
    shown = marks.with_marks(ws, _sync_history(ws, chat))
    return {m["id"]: [(k["did"], k["skill"], k["why"], k["where"]) for k in m["metadata"]["skills"]]
            for m in shown if (m.get("metadata") or {}).get("skills")}


def test_the_chat_shows_where_hiro_took_up_or_left_a_skill_and_where_one_went_quiet(ws: Path) -> None:
    chat = _chat(ws)
    _starts(ws, chat, "s-1", 3000, "about_you")
    _turn(ws, chat, "m-1", 2990, read=("media",))
    _turn(ws, chat, "m-2", 2980, left=("about_you",))
    _turn(ws, chat, "m-3", 60)
    _on(ws, chat)
    assert _marked(ws, chat) == {
        "s-1": [("took_up", "About you", "", "")],
        "r-m-1": [("took_up", "Media", "", "")],
        "r-m-2": [("left", "About you", "they lost interest", "Asked about his work"), ("quiet", "Media", "", "")],
    }


def test_a_skill_taken_up_and_left_in_one_reply_shows_both_in_order(ws: Path) -> None:
    chat = _chat(ws)
    _turn(ws, chat, "m-1", 60, read=("media",), left=("media",))
    assert [did for did, *_ in _marked(ws, chat)["r-m-1"]] == ["took_up", "left"]


def test_a_chat_with_no_skill_used_is_answered_as_it_is(ws: Path) -> None:
    chat = _chat(ws)
    _turn(ws, chat, "m-1", 60)
    rows = _sync_history(ws, chat)
    assert marks.with_marks(ws, rows) is rows
