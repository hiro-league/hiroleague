"""The initiation turn (Hiro Row 1 - Mind B): the conversation turn's own reasoning with a second way in.

- Its graph is the wake's way in, the reply's own reasoning nodes, and a decision at the end: no intake, no search,
  no reply, no memory write.
- It opens on its own instruction where a reply opens on the person's words, and is shown what every turn is shown,
  plus Hiro's last starts with how each was received; never a knowledge or memory block.
- It follows a skill by reading it with ``skill_read``, as a reply does; the skill it read rides its decision.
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
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_commons.logging_foundation.line import ATTRIBUTES
from hiro_commons.timestamps import utc_now
from hiro_memory.testing import RecordingLedgerSink, ScriptedChatModel, ai_text, ai_tool_call
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool

from hirocli.domain.data_store import ensure_data_db, get_default_user_id
from hirocli.domain.db import ensure_db
from hirocli.domain.message_store import _sync_save
from hirocli.domain.preferences import load_preferences
from hirocli.domain.preferences.resolvers import ResolvedModel
from hirocli.domain.said import SAID_KEY, STARTED, USE_STARTED
from hirocli.runtime import agent_manager as am
from hirocli.runtime.agent_graph import ChatAgentGraph, ChatGraphConfig
from hirocli.runtime.agent_graph.nodes.initiation import (
    Decision,
    UnreadableDecision,
    last_starts,
    read_decision,
    skill_named,
)
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.runtime.tests.chat_graph_topology import chat_topology
from hirocli.runtime.tests.graph_fakes import make_agent_services
from hirocli.services.ai_ask import backups
from hirocli.services.ai_ask.gate import GateLimitReached, current_spender, usage_person
from hirocli.services.initiation import wakes
from hirocli.services.initiation.turn import Ask, InitiationError
from hirocli.services.skills import registry
from hirocli.tools import rights

SKILL_TEXT = "Ask the one thing a friend would be curious about next."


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
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    ensure_db(tmp_path)
    return tmp_path


def _channel(ws: Path) -> int:
    return int(wakes._conversation(ws, get_default_user_id(ws))[0].id)


def _said(ws: Path, ext: str, words: str, *, by: str, minutes_ago: float, start: dict[str, Any] | None = None) -> None:
    """One message of the conversation: the person's (``by="user"``) or Hiro's, a conversation he started when
    ``start`` is its stamp."""
    meta = {SAID_KEY: {"kind": STARTED.name, "by": "hiro", "stamp": start}} if start is not None else None
    _sync_save(ws, external_id=ext, channel_id=_channel(ws), user_id=None, sender_type=by, sender_id="x",
               content_type="text", body=words, metadata=meta,
               created_at=(utc_now() - timedelta(minutes=minutes_ago)).isoformat())


def _a_skill(ws: Path) -> None:
    folder = registry.house_dir(ws) / "about_you"
    folder.mkdir(parents=True)
    (folder / registry.SKILL_FILE).write_text(
        f"name: About you\nwhen: you want to know the person better\n\n{SKILL_TEXT}\n", encoding="utf-8")


def _build(ws: Path, model: ScriptedChatModel, *, tools: tuple = (skill_read,)) -> tuple[Any, RecordingLedgerSink, Any]:
    runtime = WorkspacePreferencesRuntime(ws)
    runtime.update_many({"memory.enabled": True})  # the skills and the person's memories follow memory's setting
    sink = RecordingLedgerSink(ws)
    graph = ChatAgentGraph(make_agent_services(ws, ledger_sink=sink, preferences=runtime))
    compiled = graph.build_initiation(
        ChatGraphConfig(model=model, tools=list(tools), model_id="fake:model", system_prompt="You are Hiro."))
    return compiled, sink, graph


def _state(ws: Path, *, offered: tuple[str, ...] = ("skill_read",)) -> dict[str, Any]:
    return {
        "inbound_id": "",
        "chat_channel_id": _channel(ws),
        "character_id": "hiro",
        "data_user_id": get_default_user_id(ws),
        "model_id": "fake:model",
        "tools_enabled": bool(offered),
        "tools_offered": list(offered),
        "max_tool_rounds": 5,
        "tool_rounds": 0,
        "routing_metadata": {"person_name": "Misho"},
        "reaching_out": REACHING_OUT,
        "errors": [],
        "messages": [],
    }


# -- the graph ----------------------------------------------------------------------------------------------------------


def test_the_graph_is_the_wakes_way_in_the_replys_reasoning_and_a_decision(ws: Path) -> None:
    compiled, _, _ = _build(ws, ScriptedChatModel(responses=[]))
    topology = chat_topology(compiled)
    assert topology["node_order"] == ["wake_in", "decide", "trim_history", "context_build", "compose_context",
                                      "call_model", "last_answer", "tools"]
    assert {(e["source"], e["target"]) for e in topology["edges"]} == {
        ("__start__", "wake_in"), ("wake_in", "trim_history"), ("trim_history", "context_build"),
        ("context_build", "compose_context"), ("compose_context", "call_model"), ("call_model", "tools"),
        ("call_model", "decide"), ("tools", "call_model"), ("tools", "last_answer"), ("last_answer", "decide"),
        ("decide", "__end__"),
    }
    # With no tool to offer, the model's answer goes straight to the decision
    bare, _, _ = _build(ws, ScriptedChatModel(responses=[]), tools=())
    assert {(e["source"], e["target"]) for e in chat_topology(bare)["edges"]} == {
        ("__start__", "wake_in"), ("wake_in", "trim_history"), ("trim_history", "context_build"),
        ("context_build", "compose_context"), ("compose_context", "call_model"), ("call_model", "decide"),
        ("decide", "__end__"),
    }


@pytest.mark.asyncio
async def test_the_turn_opens_on_its_instruction_and_is_shown_its_last_starts_and_no_search(ws: Path) -> None:
    _said(ws, "s1", "How was the dinner?", by="agent", minutes_ago=300, start={"intent": "Ask about the dinner"})
    _said(ws, "u1", "Lovely, thanks", by="user", minutes_ago=290)
    _said(ws, "s2", "Good luck tomorrow", by="agent", minutes_ago=60, start={})
    model = RecordingChatModel(responses=[_decision(speak=False, reason="The last one has no answer yet")])
    compiled, sink, _ = _build(ws, model)

    final = await compiled.ainvoke(_state(ws))

    [sent] = model.sent
    # The conversation's history as every turn reads it, then the turn's own opening where a reply has the person's
    assert [m.content for m in sent[1:-1]] and "Lovely, thanks" in [m.content for m in sent[1:-1]]
    opening = sent[-1]
    assert isinstance(opening, HumanMessage)
    instruction = load_preferences(ws).initiation.prompt.strip()
    assert instruction in opening.content and "Answer with JSON only" in opening.content
    # Its last starts, each with where it was going, and how the character reaches out
    assert '"How was the dinner?" · to: Ask about the dinner · answered' in opening.content
    assert f"## How you reach out\n{REACHING_OUT}" in opening.content
    # The start in the history carries where it was going too, as the turn that answers it reads it
    assert any("— to: Ask about the dinner]" in str(m.content) for m in sent[1:-1])
    assert '"Good luck tomorrow" · no answer' in opening.content
    assert "## Knowledge" not in opening.content and "## Memories" not in opening.content
    # The decision, and what the turn was shown, for the wake's record
    assert final["decision"] == {"speak": False, "reason": "The last one has no answer yet", "message": "",
                                 "intent": "", "why_now": "", "worth_hours": 0, "skill": ""}
    assert [(s["words"], s["intent"], s["answered"]) for s in final["way_in_shown"]["starts"]] == [
        ("How was the dinner?", "Ask about the dinner", True), ("Good luck tomorrow", "", False)]
    assert final["way_in_shown"]["reaching_out"] == REACHING_OUT
    assert [(r["user"], r["words"]) for r in final["way_in_shown"]["recent"]] == [
        (False, "How was the dinner?"), (True, "Lovely, thanks"), (False, "Good luck tomorrow")]
    assert final["turn_shown"]["last_talked"] and final["turn_shown"]["about"] == []
    # Its own two steps are in the run's ledger beside the reply's
    assert {"wake_in", "compose_context", "call_model", "decide"} <= {r["node"] for r in sink.captured}


@pytest.mark.asyncio
async def test_a_skill_is_followed_by_reading_it_and_rides_the_decision(ws: Path) -> None:
    _a_skill(ws)
    model = RecordingChatModel(responses=[
        ai_tool_call("skill_read", {"skill": "About you"}),
        _decision(speak=True, message="What do you do on a free Saturday?", intent="Ask about his weekends",
                  why_now="A quiet evening", worth_hours=6),
    ])
    compiled, _, _ = _build(ws, model)

    final = await compiled.ainvoke(_state(ws))

    first, second = model.sent
    assert "About you" in first[-1].content  # the skills index is shown, as in every turn
    assert isinstance(second[-1], ToolMessage) and second[-1].content == SKILL_TEXT  # it wrote with the skill's text
    assert final["decision"]["skill"] == "about_you" and final["decision"]["speak"] is True
    assert final["decision"]["message"] == "What do you do on a free Saturday?"
    assert final["turn_shown"]["skills"] and "About you" in final["turn_shown"]["skills"][0]


@pytest.mark.asyncio
async def test_a_quiet_decision_carries_no_skill_it_read(ws: Path) -> None:
    # Mind B phase 9: a wake that read About you and stayed quiet showed the skill on its record as if it followed it
    _a_skill(ws)
    model = RecordingChatModel(responses=[ai_tool_call("skill_read", {"skill": "About you"}),
                                          _decision(speak=False, reason="He is busy today")])
    compiled, _, _ = _build(ws, model)
    final = await compiled.ainvoke(_state(ws))
    assert final["decision"]["speak"] is False and final["decision"]["skill"] == ""


@pytest.mark.asyncio
async def test_a_skill_that_isnt_one_leaves_the_decision_with_no_skill(ws: Path, caplog) -> None:
    caplog.set_level(logging.WARNING, logger="AGENT.GRAPH")
    model = ScriptedChatModel(responses=[ai_tool_call("skill_read", {"skill": "Horoscope"}),
                                         _decision(speak=True, message="Good morning!")])
    compiled, _, _ = _build(ws, model)
    final = await compiled.ainvoke(_state(ws))
    assert final["decision"]["skill"] == "" and final["decision"]["message"] == "Good morning!"
    assert any("which isn't one" in r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)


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
    fenced = 'Here it is:\n```json\n{"speak": true, "message": "Hi", "worth_hours": 3}\n```'
    assert read_decision(fenced) == Decision(speak=True, message="Hi", worth_hours=3)
    for words in ("", "I would rather not.", '{"message": "no speak field"}', '{"speak": "maybe"}'):
        with pytest.raises(UnreadableDecision):
            read_decision(words)


def test_the_skill_a_turn_follows_is_the_last_it_read_in_this_turn() -> None:
    earlier = [HumanMessage(content="hi"), ai_tool_call("skill_read", {"skill": "Old one"}),
               ToolMessage(content="…", tool_call_id="c0", name="skill_read"), ai_text("ok")]
    opening = HumanMessage(content="the instruction")
    assert skill_named([*earlier, opening, ai_text("{}")]) == ""  # an earlier turn's read is not this turn's
    read = [ai_tool_call("skill_read", {"skill": "About you"}), ToolMessage(content="…", tool_call_id="c1")]
    assert skill_named([*earlier, opening, *read, ai_text("{}")]) == "About you"
    another = [ai_tool_call("skill_read", {"skill": "Evening wind-down"}), ToolMessage(content="…", tool_call_id="c2")]
    assert skill_named([*earlier, opening, *read, *another, ai_text("{}")]) == "Evening wind-down"


def test_the_last_starts_are_the_newest_few() -> None:
    rows = [{"sender_type": "agent", "body": f"start {n}", "created_at": f"2026-01-0{n}T10:00:00Z",
             "metadata": {SAID_KEY: {"kind": STARTED.name}}} for n in range(1, 8)]
    assert [s.words for s in last_starts(rows, most=3)] == ["start 5", "start 6", "start 7"]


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
                 "why_now": "It was this morning", "worth_hours": 6, "reason": "", "skill": "about_you"},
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
        ai_profiles=[], name="Hiro", reaching_out=REACHING_OUT))
    monkeypatch.setattr(mgr, "_compile_initiation", lambda resolved, prompt: compiled)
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
    assert ran["state"]["reaching_out"] == REACHING_OUT  # the character's own text, for the way in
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
