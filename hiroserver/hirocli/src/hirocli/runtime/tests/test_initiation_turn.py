"""The initiation turn (Hiro Row 1 - Mind B): the conversation turn's own reasoning with a second way in.

- Its graph is the wake's way in, the reply's own reasoning nodes, and a decision at the end: no intake, no search,
  no history as live turns, no reply, no memory write.
- It has its own prompt (Mind B, phase 12): a system message (the character's text, then how it reaches out) and one
  user message (its instruction, then its inputs: About, Recent events, Skills, Conversation status, Conversation
  history), then its own tool rounds. None of a reply's text reaches it.
- Its answer names the skill its message comes from; a known skill rides its decision, a name that is no skill is a
  WARNING and none. A quiet decision carries no skill.
- Its last words are read as a decision; words that hold none fail the turn.
- It writes nothing to the chat.
- The agent manager runs it as it runs a reply: under the person's rights, on the turn's time limit, with its run in
  the ledger, its calls spent as something Hiro started for the person. It is offered the skill tool alone.
- A turn with no decision is an ``InitiationError`` with words for a person, logged once.

The model is a scripted stand-in: nothing beyond this computer is reached.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_commons.logging_foundation.line import ATTRIBUTES
from hiro_commons.timestamps import dated_datetime
from hiro_memory.testing import RecordingLedgerSink, ScriptedChatModel, ai_text, ai_tool_call
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool

from hirocli.domain import skill_records, skill_uses
from hirocli.domain.data_store import ensure_data_db, get_default_user_id
from hirocli.domain.db import ensure_db
from hirocli.domain.message_store import _sync_save
from hirocli.domain.person_memory import Fact, Group, Item
from hirocli.domain.preferences import load_preferences
from hirocli.domain.preferences.resolvers import ResolvedModel
from hirocli.domain.said import SAID_KEY, STARTED, USE_STARTED
from hirocli.runtime import agent_manager as am
from hirocli.runtime.agent_graph import ChatAgentGraph, ChatGraphConfig
from hirocli.runtime.agent_graph.context_assembly import instructions_block, now_words
from hirocli.runtime.agent_graph.nodes import context as context_nodes
from hirocli.runtime.agent_graph.nodes import initiation as initiation_nodes
from hirocli.runtime.agent_graph.nodes.initiation import (
    Decision,
    UnreadableDecision,
    last_message,
    last_starts,
    read_decision,
)
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.runtime.tests.chat_graph_topology import chat_topology
from hirocli.runtime.tests.graph_fakes import make_agent_services
from hirocli.services.ai_ask import backups
from hirocli.services.ai_ask.gate import GateLimitReached, current_spender, usage_person
from hirocli.services.initiation import wakes
from hirocli.services.initiation.turn import Ask, InitiationError
from hirocli.services.skills import registry, uses
from hirocli.tools import rights

SKILL_TEXT = "Ask the one thing a friend would be curious about next."
# The house's clock, frozen for the turn: this year's, so a day reads with no year
NOW = datetime.now().astimezone().replace(hour=15, minute=0, second=0, microsecond=0)


@tool("skill_read")
def skill_read(skill: str = "") -> str:
    """Read one of your skills in full (the test's stand-in for Hiro's tool)."""
    return SKILL_TEXT if skill else "No skill is in use now."


class RecordingChatModel(ScriptedChatModel):
    """The scripted model, keeping what each call was sent."""

    def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any) -> Any:
        self.__dict__.setdefault("sent", []).append(list(messages))
        return super()._generate(messages, stop, run_manager, **kwargs)


# The character's own text on how it starts a conversation
REACHING_OUT = "Write first the way a close friend does, and never ask twice."


def _decision(**fields: Any) -> AIMessage:
    return ai_text(json.dumps(fields))


@pytest.fixture
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    ensure_data_db(tmp_path)
    ensure_db(tmp_path)
    # The turn reads the house's clock: frozen, so the day's counts and the times shown are known
    monkeypatch.setattr(initiation_nodes, "house_now", lambda: NOW)
    monkeypatch.setattr(context_nodes, "house_now", lambda: NOW)
    return tmp_path


def _channel(ws: Path) -> int:
    return int(wakes._conversation(ws, get_default_user_id(ws))[0].id)


def _at(minutes_ago: float) -> datetime:
    return NOW - timedelta(minutes=minutes_ago)


def _said(ws: Path, ext: str, words: str, *, by: str, minutes_ago: float, start: dict[str, Any] | None = None) -> None:
    """One message of the conversation: the person's (``by="user"``) or Hiro's, a conversation he started when
    ``start`` is its stamp."""
    meta = {SAID_KEY: {"kind": STARTED.name, "by": "hiro", "stamp": start}} if start is not None else None
    _sync_save(ws, external_id=ext, channel_id=_channel(ws), user_id=None, sender_type=by, sender_id="x",
               content_type="text", body=words, metadata=meta, created_at=_at(minutes_ago).isoformat())


def _a_skill(ws: Path) -> None:
    folder = registry.house_dir(ws) / "about_you"
    folder.mkdir(parents=True)
    (folder / registry.SKILL_FILE).write_text(
        f"name: About you\nwhen: you want to know the person better\n\n{SKILL_TEXT}\n", encoding="utf-8")


def _build(ws: Path, model: ScriptedChatModel, *, tools: tuple = (skill_read,),
           prefs: dict[str, Any] | None = None, model_id: str = "fake:model") -> tuple[Any, RecordingLedgerSink, Any]:
    runtime = WorkspacePreferencesRuntime(ws)
    # the skills and the person's memories follow memory's setting
    runtime.update_many({"memory.enabled": True, **(prefs or {})})
    sink = RecordingLedgerSink(ws)
    graph = ChatAgentGraph(make_agent_services(ws, ledger_sink=sink, preferences=runtime))
    compiled = graph.build_initiation(
        ChatGraphConfig(model=model, tools=list(tools), model_id=model_id,
                        system_prompt=f"You are Hiro.\n\n## Reaching out\n{REACHING_OUT}"))
    return compiled, sink, graph


def _state(ws: Path, *, offered: tuple[str, ...] = ("skill_read",), model_id: str = "fake:model") -> dict[str, Any]:
    return {
        "inbound_id": "",
        "chat_channel_id": _channel(ws),
        "character_id": "hiro",
        "data_user_id": get_default_user_id(ws),
        "person_id": "",
        "model_id": model_id,
        "tools_enabled": bool(offered),
        "tools_offered": list(offered),
        "max_tool_rounds": 5,
        "tool_rounds": 0,
        "routing_metadata": {"person_name": "Misho"},
        "reaching_out": REACHING_OUT,
        "errors": [],
        "messages": [],
    }


def _in_order(text: str, *parts: str) -> bool:
    """Whether every part is in ``text``, each after the one before."""
    at = [text.find(p) for p in parts]
    return -1 not in at and at == sorted(at)


# -- the graph ----------------------------------------------------------------------------------------------------------


def test_the_graph_is_the_wakes_way_in_the_replys_reasoning_and_a_decision(ws: Path) -> None:
    compiled, _, _ = _build(ws, ScriptedChatModel(responses=[]))
    topology = chat_topology(compiled)
    # No trim_history: the history is a transcript inside the wake's message, never live turns
    assert topology["node_order"] == ["wake_in", "decide", "context_build", "compose_context", "call_model",
                                      "last_answer", "tools"]
    assert {(e["source"], e["target"]) for e in topology["edges"]} == {
        ("__start__", "wake_in"), ("wake_in", "context_build"), ("context_build", "compose_context"),
        ("compose_context", "call_model"), ("call_model", "tools"), ("call_model", "decide"),
        ("tools", "call_model"), ("tools", "last_answer"), ("last_answer", "decide"), ("decide", "__end__"),
    }
    # With no tool to offer, the model's answer goes straight to the decision
    bare, _, _ = _build(ws, ScriptedChatModel(responses=[]), tools=())
    assert {(e["source"], e["target"]) for e in chat_topology(bare)["edges"]} == {
        ("__start__", "wake_in"), ("wake_in", "context_build"), ("context_build", "compose_context"),
        ("compose_context", "call_model"), ("call_model", "decide"), ("decide", "__end__"),
    }


@pytest.mark.asyncio
async def test_the_wake_is_sent_a_system_message_and_one_user_message_of_its_own(ws: Path) -> None:
    _said(ws, "s1", "How was the dinner?", by="agent", minutes_ago=300,
          start={"intent": "Ask about the dinner", "skill": "about_you", "skill_name": "About you"})
    _said(ws, "u1", "Lovely, thanks", by="user", minutes_ago=290)
    _said(ws, "s2", "Good luck tomorrow", by="agent", minutes_ago=60, start={})
    model = RecordingChatModel(responses=[_decision(speak=False, silence_reason="The last one has no answer yet")])
    compiled, sink, _ = _build(ws, model, prefs={"limits.gap_hours": 3, "limits.most_per_day": 2,
                                                 "limits.most_unanswered": 1})

    final = await compiled.ainvoke(_state(ws))

    # Exactly a system message and one user message: no history as live turns
    [sent] = model.sent
    assert [type(m) for m in sent] == [SystemMessage, HumanMessage]
    assert sent[0].content == f"You are Hiro.\n\n## Reaching out\n{REACHING_OUT}"
    user = sent[1].content
    # None of the reply's text: no Last User Message, no reply instructions, no clock line, no search blocks
    chat = load_preferences(ws).chat
    assert "## Replying" in chat.instructions and "## Using what you are given" in chat.instructions
    for absent in ("Last User Message", "## Replying", "## Using what you are given",
                   "Now (the house's time)", "## Knowledge", "## Memories"):
        assert absent not in user
    # Hiro's manners, word for word the text a reply reads (the harness plan, phase 4)
    manners = chat.manners.strip().replace("{name}", "Misho")
    assert manners.startswith("## Manners\n\n") and user.count(manners) == 1 and "{manners}" not in user
    reply = instructions_block(chat.instructions, "Misho", manners=chat.manners)
    assert reply is not None and reply.body.count(manners) == 1
    # Its sections in the approved order
    assert _in_order(user, "## Objective", "## Initiation", "## Manners", "## Topic selection", "## The message", "## Answer",
                     "## Conversation history", "## Conversation status")
    # The answer's form, built from the model with the person's name: the eight fields, in order
    assert _in_order(user, "Answer with this form only:\n\n{", '"speak":', '"message":', '"intent":', '"asks":', '"skill":',
                     '"why_now":', '"worth_hours":', '"silence_reason":')
    assert "Whether to write to Misho now" in user and "{name}" not in user and "{answer_form}" not in user
    # The status: now, the last message (Hiro's counts too), the house's limits with today's counts as the gate counts
    assert f"- **Now:** {now_words(NOW)}" in user
    assert f"- **Last message:** written by you, on {dated_datetime(_at(60))} (1 hour ago)" in user
    assert ("- **The house's limits on the conversations you start:** 3 hours or more between two of them; 2 a day "
            "at most (2 so far today); 1 left unanswered in a day at most (1 so far today)") in user
    # The conversations Hiro started lately, with the skill each came from and whether it was answered
    assert (f"| {dated_datetime(_at(300))} | How was the dinner? | Ask about the dinner | About you | yes |"
            in user)
    assert f"| {dated_datetime(_at(60))} | Good luck tomorrow |  |  | no |" in user
    # The history as a transcript, oldest first, each message with its day and time and who wrote it
    assert _in_order(
        user,
        f"- {dated_datetime(_at(300))} · you: [I started this — to: Ask about the dinner] How was the dinner?",
        f"- {dated_datetime(_at(290))} · Misho: Lovely, thanks",
        f"- {dated_datetime(_at(60))} · you: [I started this] Good luck tomorrow")
    # The decision, and what the turn was shown, for the wake's record
    assert final["decision"] == {"speak": False, "silence_reason": "The last one has no answer yet", "message": "",
                                 "intent": "", "asks": "", "why_now": "", "worth_hours": 0, "skill": ""}
    assert [(s["words"], s["intent"], s["answered"]) for s in final["way_in_shown"]["starts"]] == [
        ("How was the dinner?", "Ask about the dinner", True), ("Good luck tomorrow", "", False)]
    assert final["way_in_shown"]["reaching_out"] == REACHING_OUT
    assert [(r["user"], r["words"]) for r in final["way_in_shown"]["recent"]] == [
        (False, "How was the dinner?"), (True, "Lovely, thanks"), (False, "Good luck tomorrow")]
    assert final["turn_shown"]["last_talked"] and final["turn_shown"]["about"] == []
    # Its own two steps are in the run's ledger beside the reply's
    assert {"wake_in", "compose_context", "call_model", "decide"} <= {r["node"] for r in sink.captured}


@pytest.mark.asyncio
@pytest.mark.parametrize("every_min, model_id, marked", [
    (30, "anthropic:claude-sonnet-5-6", True), (55, "anthropic:claude-sonnet-5-6", True),
    (60, "anthropic:claude-sonnet-5-6", False), (30, "google:gemini-4-neon", False)])
async def test_the_next_wake_starts_with_what_claude_kept_of_the_last_one(
        ws: Path, monkeypatch: pytest.MonkeyPatch, every_min: int, model_id: str, marked: bool) -> None:
    _a_skill(ws)
    _said(ws, "u1", "Lovely, thanks", by="user", minutes_ago=290)
    sent = []
    for later in (0, every_min):
        now = NOW + timedelta(minutes=later)
        monkeypatch.setattr(initiation_nodes, "house_now", lambda now=now: now)
        monkeypatch.setattr(context_nodes, "house_now", lambda now=now: now)
        model = RecordingChatModel(responses=[_decision(speak=False, silence_reason="Quiet")])
        compiled, _, _ = _build(ws, model, prefs={"initiation.wake_every_min": every_min}, model_id=model_id)
        await compiled.ainvoke(_state(ws, model_id=model_id))
        sent.append(model.sent[0])

    if not marked:
        assert all(isinstance(m.content, str) for wake in sent for m in wake)
        return
    (first_system, first), (second_system, second) = sent
    assert first_system.content == second_system.content  # a string: the first mark of the message covers it
    # An hour's mark after the instruction, the skills (nothing is known about the person) and the history: the same,
    # byte for byte, in both wakes; then the status, with the time, alone and unmarked
    assert [p.get("cache_control") for p in first.content] == [{"type": "ephemeral", "ttl": "1h"}] * 3 + [None]
    assert first.content[:-1] == second.content[:-1] and first.content[-1] != second.content[-1]
    assert "Lovely, thanks" in first.content[2]["text"] and "## Conversation status" in first.content[3]["text"]


@pytest.mark.asyncio
async def test_the_skills_the_person_and_their_events_are_tables_in_order_and_the_status_comes_last(
        ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _a_skill(ws)
    wife = Fact(id=1, fact="Wife is Dina", said_on="2026-01-10", last_spoken_of="2026-01-17", person_days=2)
    exam = Item(id=1, kind="coming", what="Youssef's math exam", own_date=(NOW.date() + timedelta(days=2)).isoformat(),
                said_on="2026-01-15", last_spoken_of="2026-01-15", person_days=1)
    monkeypatch.setattr(context_nodes, "turn_person", lambda *a, **k: context_nodes.TurnPerson(
        groups=[Group(id=1, name="Family", facts=[wife])], items=[exam]))
    model = RecordingChatModel(responses=[_decision(speak=False, silence_reason="Busy day")])
    compiled, _, _ = _build(ws, model)

    await compiled.ainvoke(_state(ws))

    user = model.sent[0][1].content
    assert _in_order(user, "## Answer", "## Skills", "## About Misho", "## Recent events", "## Conversation status")
    assert ("### Family\n\n| Fact | Misho spoke of it | You spoke of it |\n|---|---|---|\n"
            "| Wife is Dina | 2 days, last Jan 17 | not yet |") in user
    assert ("| Event | Kind | Its day | Note | Misho spoke of it | You spoke of it |\n|---|---|---|---|---|---|\n"
            "| Youssef's math exam | coming | ") in user and "(in 2 days) |  | 1 day (Jan 15) | not yet |" in user
    assert ("once, before you write a message: its text then stays with you.\n\n"
            "| Skill | When it applies | Status | Last used |") in user
    assert "| About you | " in user and "| not yet |" in user
    # No history yet: no section for it, and no last message
    assert "## Conversation history" not in user and "**Last message:**" not in user


@pytest.mark.asyncio
async def test_the_skill_the_answer_names_rides_the_decision_as_the_wakes_stamp(ws: Path) -> None:
    _a_skill(ws)
    model = RecordingChatModel(responses=[
        ai_tool_call("skill_read", {"skill": "About you"}),
        _decision(speak=True, message="What do you do on a free Saturday?", intent="his weekends",
                  skill="About you", why_now="A quiet evening", worth_hours=6),
    ])
    compiled, _, _ = _build(ws, model)

    final = await compiled.ainvoke(_state(ws))

    first, second = model.sent
    assert [type(m) for m in first] == [SystemMessage, HumanMessage]  # before any tool round
    assert "| About you |" in first[1].content  # the skills list is shown
    # Then the model's own tool round: its call and the skill's text
    assert [type(m) for m in second] == [SystemMessage, HumanMessage, AIMessage, ToolMessage]
    assert second[-1].content == SKILL_TEXT
    assert final["decision"]["skill"] == "about_you" and final["decision"]["speak"] is True
    assert final["decision"]["message"] == "What do you do on a free Saturday?"
    assert final["turn_shown"]["skills"] and "About you" in final["turn_shown"]["skills"][0]


@pytest.mark.asyncio
async def test_a_quiet_decision_carries_no_skill(ws: Path) -> None:
    # Mind B phase 9: a wake that read About you and stayed quiet showed the skill on its record as if it followed it
    _a_skill(ws)
    model = RecordingChatModel(responses=[ai_tool_call("skill_read", {"skill": "About you"}),
                                          _decision(speak=False, skill="About you", silence_reason="He is busy")])
    compiled, _, _ = _build(ws, model)
    final = await compiled.ainvoke(_state(ws))
    assert final["decision"]["speak"] is False and final["decision"]["skill"] == ""


@pytest.mark.asyncio
async def test_a_skill_that_isnt_one_is_a_warning_and_the_decision_has_no_skill(ws: Path, caplog) -> None:
    caplog.set_level(logging.WARNING, logger="AGENT.GRAPH")
    model = ScriptedChatModel(responses=[_decision(speak=True, message="Good morning!", skill="Horoscope")])
    compiled, _, _ = _build(ws, model)
    final = await compiled.ainvoke(_state(ws))
    assert final["decision"]["skill"] == "" and final["decision"]["message"] == "Good morning!"
    assert any("'Horoscope', which isn't one" in r.getMessage() for r in caplog.records
               if r.levelno == logging.WARNING)


@pytest.mark.asyncio
async def test_a_skill_in_use_in_the_conversation_shows_its_text_in_the_transcript(ws: Path) -> None:
    about_you = registry.find(registry.load(ws), "About you")  # the built-in skill
    assert about_you is not None
    first_line = about_you.text.splitlines()[0]
    _said(ws, "s1", "What do you do on weekends?", by="agent", minutes_ago=20,
          start={"intent": "his weekends", "skill": "about_you", "skill_name": "About you"})
    uses.keep_start(ws, "s1", timedelta(minutes=120))
    _said(ws, "u1", "Football, mostly", by="user", minutes_ago=10)
    model = RecordingChatModel(responses=[_decision(speak=False, silence_reason="We are talking")])
    compiled, _, _ = _build(ws, model)

    final = await compiled.ainvoke(_state(ws))

    user = model.sent[0][1].content
    # The skill's whole text once, at the message where it was read, inside Hiro's line
    assert _in_order(user, f"- {dated_datetime(_at(20))} · you: [I read my skill \"About you\" here. It stays with me "
                           "until I leave it. Its text:]", f"  {first_line}",
                     "  [The skill's text ends here.]", "  [I started this — to: his weekends] What do you do on "
                     "weekends?", f"- {dated_datetime(_at(10))} · Misho: Football, mostly")
    assert user.count(first_line) == 1
    # skill_read answers "already loaded" for it: the conversation's set holds it
    assert final["skills_loaded"] == ["about_you"]


@pytest.mark.asyncio
async def test_a_skill_read_in_a_wake_opens_no_use_and_a_wake_is_shown_every_question_that_waits(ws: Path) -> None:
    _a_skill(ws)
    user, character = get_default_user_id(ws), wakes._conversation(ws, get_default_user_id(ws))[0].character_id
    for n in range(8):
        skill_records.start(ws, user, character, "about_you", f"question {n}", at=_at(600 - n))
    model = RecordingChatModel(responses=[ai_tool_call("skill_read", {"skill": "About you"}),
                                          _decision(speak=False, silence_reason="He is busy")])
    compiled, _, _ = _build(ws, model)

    await compiled.ainvoke(_state(ws))

    shown = model.sent[0][1].content
    assert all(f"question {n} (" in shown for n in range(8)) and "older" not in shown
    assert skill_uses.of_person(ws, user, character) == []


@pytest.mark.asyncio
async def test_a_wake_shows_nothing_of_a_skill_switched_off_and_cant_follow_it(ws: Path) -> None:
    _a_skill(ws)
    _said(ws, "s1", "What do you do on weekends?", by="agent", minutes_ago=20,
          start={"intent": "his weekends", "skill": "about_you", "skill_name": "About you"})
    uses.keep_start(ws, "s1", timedelta(minutes=120))
    model = RecordingChatModel(responses=[_decision(speak=True, message="Hi", skill="About you", worth_hours=2)])
    compiled, _, _ = _build(ws, model, prefs={"chat.skills_off": ["about_you"]})

    final = await compiled.ainvoke(_state(ws))

    user = model.sent[0][1].content
    assert "What do you do on weekends?" in user and "About you" not in user and SKILL_TEXT not in user
    assert final["decision"]["skill"] == "" and final["skills_loaded"] == []


@pytest.mark.asyncio
async def test_words_that_hold_no_decision_fail_the_turn(ws: Path) -> None:
    compiled, sink, _ = _build(ws, ScriptedChatModel(responses=[ai_text("Good morning! How are you?")]))
    with pytest.raises(UnreadableDecision):
        await compiled.ainvoke(_state(ws))
    [row] = [r for r in sink.captured if r["node"] == "decide"]
    assert row["status"] == "error"


@pytest.mark.asyncio
async def test_the_turn_writes_nothing_to_the_chat(ws: Path) -> None:
    from hirocli.runtime.agent_graph import chat_history

    _said(ws, "u1", "Good night", by="user", minutes_ago=600)
    compiled, _, _ = _build(ws, ScriptedChatModel(responses=[_decision(speak=True, message="Good morning!")]))
    await compiled.ainvoke(_state(ws))
    assert [r["body"] for r in chat_history.read_rows(ws, _channel(ws), "")] == ["Good night"]


# -- its pure rules ---------------------------------------------------------------------------------------------------


def test_a_decision_is_read_out_of_a_code_fence_or_a_word_around_it() -> None:
    fenced = 'Here it is:\n```json\n{"speak": true, "message": "Hi", "skill": "About you", "worth_hours": 3}\n```'
    assert read_decision(fenced) == Decision(speak=True, message="Hi", skill="About you", worth_hours=3)
    for words in ("", "I would rather not.", '{"message": "no speak field"}', '{"speak": "maybe"}'):
        with pytest.raises(UnreadableDecision):
            read_decision(words)


def test_the_last_starts_are_the_newest_few_each_with_its_skill() -> None:
    rows = [{"sender_type": "agent", "body": f"start {n}", "created_at": f"2026-01-0{n}T10:00:00Z",
             "metadata": {SAID_KEY: {"kind": STARTED.name, "stamp": {"skill_name": "About you" if n == 7 else ""}}}}
            for n in range(1, 8)]
    assert [(s.words, s.skill) for s in last_starts(rows, most=3)] == [
        ("start 5", ""), ("start 6", ""), ("start 7", "About you")]


def test_the_last_message_is_either_sides() -> None:
    rows = [{"sender_type": "user", "created_at": "2026-01-01T10:00:00Z"},
            {"sender_type": "agent", "created_at": "2026-01-01T10:05:00Z"}]
    last = last_message(rows)
    assert last is not None and last.by_person is False and last.at.minute == 5
    assert last_message(rows[:1]).by_person is True  # type: ignore[union-attr]
    assert last_message([]) is None and last_message([{"sender_type": "user", "created_at": "soon"}]) is None


# -- the agent manager runs it as it runs a reply -----------------------------------------------------------------------


class _Compiled:
    """The turn's graph, standing in: keeps what it was run with and under, and gives the scripted final state,
    after ``before`` (the state a step left on the way) when it has one."""

    def __init__(self, final: Any, *, before: dict[str, Any] | None = None) -> None:
        self.final = final
        self.before = before
        self.ran: dict[str, Any] = {}

    async def astream(self, state: dict[str, Any], config: dict[str, Any], stream_mode: str = "") -> Any:
        assert stream_mode == "values"
        self.ran = {"state": state, "config": config, "spender": current_spender(), "person": usage_person.get(),
                    "acting": rights.current(), "clock": backups.clock.get()}
        if self.before is not None:
            yield self.before
        if isinstance(self.final, BaseException):
            raise self.final
        yield await self.final() if callable(self.final) else self.final


FINAL = {
    "decision": {"speak": True, "message": "How did the interview go?", "intent": "Ask about the interview",
                 "why_now": "It was this morning", "worth_hours": 6, "silence_reason": "", "skill": "about_you"},
    "turn_shown": {"last_talked": "", "about": [{"group": "Work", "facts": ["He is a teacher"]}], "mind": [],
                   "skills": ["About you: when curious"]},
    "way_in_shown": {"starts": [], "recent": [{"user": True, "at": "2026-12-08T09:05:00+00:00", "words": "Hi"},
                                             {"user": False, "at": "2026-12-08T09:06:00+00:00", "words": "Hello"}]},
}


def _runs(sink: RecordingLedgerSink) -> list[dict[str, Any]]:
    """The run rows the ledger kept: one per turn."""
    return [r for r in sink.captured if r.get("node") == "@run"]


def _manager(ws: Path, monkeypatch: pytest.MonkeyPatch, compiled: _Compiled, *, time_limit_s: float = 30
             ) -> tuple[Any, RecordingLedgerSink]:
    prefs = load_preferences(ws)
    prefs.chat.turn_time_limit_s = time_limit_s
    sink = RecordingLedgerSink(ws)
    ctx = SimpleNamespace(workspace_path=ws, preferences=None, device_names=SimpleNamespace(resolve=lambda d: d))
    mgr = am.AgentManager(ctx, SimpleNamespace(graph_subscriber=None, enqueue_outbound=None))
    mgr._graph = SimpleNamespace(services=SimpleNamespace(ledger_sink=sink))
    monkeypatch.setattr(mgr, "_current_preferences", lambda: prefs)
    monkeypatch.setattr(mgr, "_load_character_for_channel", lambda cid: SimpleNamespace(
        ai_profiles=[], name="Hiro", reaching_out=REACHING_OUT, emotions_enabled=False))
    monkeypatch.setattr(mgr, "_compile_initiation",
                        lambda resolved, text, reaching_out: compiled.__dict__.update(system=(text, reaching_out))
                        or compiled)
    monkeypatch.setattr(am, "tools_offered", lambda *a: ["echo_tool", "skill_read"])  # every always-on tool of theirs
    monkeypatch.setattr("hirocli.domain.preferences.resolve_job_model", lambda *a, **k: ResolvedModel(
        model_id="fake:model", temperature=0.0, max_tokens=128))
    monkeypatch.setattr("hirocli.domain.character.effective_character_system_prompt", lambda ch: "You are Hiro.")
    return mgr, sink


def _ask(ws: Path) -> Ask:
    user = get_default_user_id(ws)
    return Ask(user_id=user, person_id="", person="Misho", owner=True, channel_id=_channel(ws), character_id="hiro",
               wake_id=f"{user}-2026-12-09T10:00:00.000000Z")


@pytest.mark.asyncio
async def test_the_manager_runs_the_turn_under_the_persons_rights_and_clock_with_its_run_kept(
        ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _a_skill(ws)
    compiled = _Compiled(FINAL)
    mgr, sink = _manager(ws, monkeypatch, compiled)
    ask = _ask(ws)

    answer = await mgr.initiation_turn(ask)

    assert answer.decision.message == "How did the interview go?" and answer.character == "Hiro"
    assert answer.skill is not None and answer.skill.id == "about_you"
    assert answer.shown["about"] == [{"group": "Work", "facts": ["He is a teacher"]}]
    assert [(r["who"], r["words"]) for r in answer.shown["recent"]] == [("Misho", "Hi"), ("Hiro", "Hello")]
    ran = compiled.ran
    # Of the tools a turn of this person is offered, the one that reads a skill, and nobody's message
    assert ran["state"]["tools_offered"] == ["skill_read"] and ran["state"]["inbound_id"] == ""
    assert ran["state"]["chat_channel_id"] == ask.channel_id and ran["state"]["data_user_id"] == ask.user_id
    # The character's text and how it reaches out make the wake's system message; the record keeps the second
    assert compiled.system == ("You are Hiro.", REACHING_OUT) and ran["state"]["reaching_out"] == REACHING_OUT
    # The gate's counts the prompt shows are this person's, and the reply's tool lines aren't sent
    assert ran["state"]["person_id"] == ask.person_id and "tool_lines" not in ran["state"]
    # As a reply runs: the person's rights, the turn's clock, its run in the ledger
    assert ran["acting"].owner is True and ran["acting"].name == "Misho" and ran["clock"] is not None
    assert ran["config"]["configurable"]["run_id"] == f"wake-{ask.wake_id}"
    # Spent as something Hiro started for the person: the gate's most-spent limit counts it
    assert ran["spender"].use == USE_STARTED and ran["spender"].label == "Initiation turn"
    [run] = _runs(sink)
    assert run["run_id"] == f"wake-{ask.wake_id}" and run["status"] == "completed"
    assert run["decision_detail"] == "speak"
    # The model and tuning it ran with, for the wake's record (a fix: the record didn't say)
    assert answer.tuning == {"profile": "", "model": "fake:model", "temperature": 0.0, "max_tokens": 128,
                             "thinking": "default"}
    # And nothing of it is left once the turn ended
    assert rights.current() is None and backups.clock.get() is None and usage_person.get() == ""


@pytest.mark.asyncio
async def test_a_turn_whose_ai_fails_is_one_warning_and_no_decision(ws: Path, monkeypatch: pytest.MonkeyPatch,
                                                                    caplog) -> None:
    caplog.set_level(logging.WARNING, logger="AGENT")
    mgr, sink = _manager(ws, monkeypatch, _Compiled(RuntimeError("the provider is down")))
    with pytest.raises(InitiationError) as failed:
        await mgr.initiation_turn(_ask(ws))
    assert failed.value.waits is False and "couldn't be reached" in failed.value.words
    assert "provider is down" not in failed.value.words  # the error's own text never reaches a person
    warned = [r for r in caplog.records if r.name == "AGENT" and "Initiation" in r.getMessage()]
    assert len(warned) == 1 and (getattr(warned[0], ATTRIBUTES, {}) or {}).get("error_type") == "RuntimeError"
    assert _runs(sink)[0]["status"] == "failed"
    assert failed.value.shown == {}  # it stopped before it was shown anything
    assert failed.value.tuning["model"] == "fake:model"  # what it ran with, kept on the failed wake's record too


@pytest.mark.asyncio
async def test_a_turn_that_fails_after_its_context_keeps_what_it_was_shown(ws: Path,
                                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    shown = {k: FINAL[k] for k in ("turn_shown", "way_in_shown")}  # the state its context step left
    mgr, _ = _manager(ws, monkeypatch, _Compiled(RuntimeError("the provider is down"), before=shown))
    with pytest.raises(InitiationError) as failed:
        await mgr.initiation_turn(_ask(ws))
    assert failed.value.shown["about"] == [{"group": "Work", "facts": ["He is a teacher"]}]
    assert [(r["who"], r["words"]) for r in failed.value.shown["recent"]] == [("Misho", "Hi"), ("Hiro", "Hello")]


@pytest.mark.asyncio
async def test_an_answer_that_cant_be_read_and_a_used_limit_say_so(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mgr, _ = _manager(ws, monkeypatch, _Compiled(UnreadableDecision("the answer holds no JSON object")))
    with pytest.raises(InitiationError, match="couldn't be read") as unread:
        await mgr.initiation_turn(_ask(ws))
    assert unread.value.waits is False
    mgr, _ = _manager(ws, monkeypatch, _Compiled(GateLimitReached("Main: its $1 for today is used")))
    with pytest.raises(InitiationError, match="its AI limit is used") as limited:
        await mgr.initiation_turn(_ask(ws))
    assert limited.value.waits is True and limited.value.limit is True


@pytest.mark.asyncio
async def test_a_turn_past_its_time_limit_is_stopped_and_nothing_is_decided(ws: Path,
                                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    async def never_ends() -> dict[str, Any]:
        await asyncio.sleep(30)
        return FINAL

    mgr, sink = _manager(ws, monkeypatch, _Compiled(never_ends), time_limit_s=0.2)
    with pytest.raises(InitiationError, match="took longer than a turn is allowed"):
        await mgr.initiation_turn(_ask(ws))
    assert _runs(sink)[0]["decision_detail"] == "time_limit"


@pytest.mark.asyncio
async def test_with_no_model_for_the_job_the_turn_waits(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    compiled = _Compiled(FINAL)
    mgr, _ = _manager(ws, monkeypatch, compiled)
    monkeypatch.setattr("hirocli.domain.preferences.resolve_job_model", lambda *a, **k: None)
    with pytest.raises(InitiationError, match="no AI profile") as none:
        await mgr.initiation_turn(_ask(ws))
    assert none.value.waits is True and compiled.ran == {}  # the graph never ran
    mgr._graph = None  # the core is still starting
    with pytest.raises(InitiationError, match="still starting"):
        await mgr.initiation_turn(_ask(ws))
