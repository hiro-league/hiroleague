"""Unit tests across the conversation-side node groups (LLM, Context, Memory, TTS).

After the §1.5 split, ``ConversationNodes`` no longer exists — these tests now exercise
the individual cluster groups directly. The factory helpers below build whichever group
each test needs, keeping the per-test surface narrow.
"""

from __future__ import annotations

import base64
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from hirocli.domain.character import seed_default_characters
from hirocli.domain.data_store import ensure_data_db
from hirocli.runtime.agent_graph.config import ChatGraphConfig
from hirocli.runtime.agent_graph.events import (
    GRAPH_EMOJI_ONLY,
    GRAPH_LLM_USAGE,
    GRAPH_REPLY_COMPLETED,
    GRAPH_TTS_COMPLETED,
)
from hirocli.runtime.agent_graph.nodes.context import ContextNodes
from hirocli.runtime.agent_graph.nodes.llm import LLMNodes
from hirocli.runtime.agent_graph.nodes.memory import MemoryNodes
from hirocli.runtime.agent_graph.nodes import tts as tts_module
from hirocli.runtime.agent_graph.nodes.tts import TTSNodes
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.runtime.tests.graph_fakes import FakeMemory, FakeVoiceEngine, echo_tool, make_agent_services
from hirocli.services.voice.style import told
from hiro_memory.testing import RecordingLedgerSink, ScriptedChatModel, ai_text, ai_tool_call


def _config(
    *,
    responses: list | None = None,
    tools: list | None = None,
) -> ChatGraphConfig:
    return ChatGraphConfig(
        model=ScriptedChatModel(responses=responses or []),
        tools=tools or [],
        model_id="fake:model",
        system_prompt="You are Hiro.",
        temperature=0.5,
        max_tokens=128,
    )


def _llm(
    tmp_path: Path,
    *,
    responses: list | None = None,
    tools: list | None = None,
    prefs: WorkspacePreferencesRuntime | None = None,
    ledger_sink: RecordingLedgerSink | None = None,
) -> LLMNodes:
    services = make_agent_services(tmp_path, preferences=prefs, ledger_sink=ledger_sink)
    return LLMNodes(services, _config(responses=responses, tools=tools))


def _context(
    tmp_path: Path, *, prefs: WorkspacePreferencesRuntime | None = None
) -> ContextNodes:
    return ContextNodes(make_agent_services(tmp_path, preferences=prefs))


def _memory(
    tmp_path: Path,
    *,
    memory=None,
    prefs: WorkspacePreferencesRuntime | None = None,
) -> MemoryNodes:
    return MemoryNodes(make_agent_services(tmp_path, memory=memory, preferences=prefs))


def _tts(
    tmp_path: Path,
    *,
    prefs: WorkspacePreferencesRuntime | None = None,
) -> TTSNodes:
    return TTSNodes(make_agent_services(tmp_path, preferences=prefs))


def _voice(profile_id: str = "hiro-voice"):
    """A resolved voice (Phase 7b step 5: voice replies speak with voice profiles)."""
    from hirocli.domain.preferences import ResolvedVoice, VoiceProfile

    profile = VoiceProfile(label="Hiro's voice", model="google:gemini-3.8-flash-tts", voice="kore", style="warm")
    return ResolvedVoice(profile_id=profile_id, profile=profile, source="hiro")


@pytest.mark.asyncio
async def test_call_model_emits_llm_usage(tmp_path: Path) -> None:
    llm = _llm(tmp_path, responses=[ai_text("hi")])
    events: list[dict] = []
    result = await llm.call_model_node(
        {"messages": [], "inbound_id": "in-1", "chat_channel_id": 1, "model_id": "fake:model"},
        events.append,
    )
    assert result == {}

    llm2 = _llm(tmp_path, responses=[ai_text("hi")])
    events = []
    result = await llm2.call_model_node(
        {
            "messages": [AIMessage(content="prior"), AIMessage(content="ignored")],
            "inbound_id": "in-1",
            "chat_channel_id": 1,
            "model_id": "fake:model",
        },
        events.append,
    )
    # With messages present, model returns scripted reply.
    assert isinstance(result["messages"][0], AIMessage)
    assert any(e.get("event") == GRAPH_LLM_USAGE for e in events)


@pytest.mark.asyncio
async def test_tools_node_produces_tool_message(tmp_path: Path) -> None:
    sink = RecordingLedgerSink(tmp_path)
    llm = _llm(
        tmp_path,
        responses=[ai_tool_call("echo_tool", {"text": "ping"}), ai_text("done")],
        tools=[echo_tool],
        ledger_sink=sink,
    )
    state = {
        "messages": [
            AIMessage(
                content="",
                tool_calls=[{"name": "echo_tool", "args": {"text": "ping"}, "id": "c1"}],
            )
        ],
        "inbound_id": "in-1",
        "chat_channel_id": 1,
        "tools_offered": ["echo_tool"],  # the turn's person may use it (Permissions phase 4)
    }
    result = await llm.tools_node(state, lambda _e: None)
    assert result["messages"][0].content == "echo: ping"
    assert "tools/echo_tool" in sink.nodes()


@pytest.mark.asyncio
async def test_compose_context_writes_turn_context_not_messages(tmp_path: Path) -> None:
    ensure_data_db(tmp_path)
    runtime = WorkspacePreferencesRuntime(tmp_path)
    context = _context(tmp_path, prefs=runtime)
    result = await context.compose_context_node(
        {
            "retrieved_memories": [{"memory": "likes tea"}],
            "knowledge_sources": [],
        },
        lambda _e: None,
    )
    assert "turn_context" in result
    assert "messages" not in result
    assert "Memories retrieved" in result["turn_context_after"]


@pytest.mark.asyncio
async def test_memory_recall_with_fake_memory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Phase 2: the node runs the agentic loop. Stub the model builder + the loop with a canned
    # result so the node test stays focused (the loop itself is covered by test_retrieval_agent).
    from hiro_memory.conversation.agent import MemoryRetriever
    from hiro_memory.conversation.agent.accumulator import Accumulator
    from hiro_memory.conversation.agent.retrieval_agent import RetrievalResult

    ensure_data_db(tmp_path)
    runtime = WorkspacePreferencesRuntime(tmp_path)
    runtime.update_many({"memory.enabled": True})
    acc = Accumulator()
    acc.merge(
        [{"kind": "fact", "uuid": "e1", "memory": "recalled fact", "fact": "recalled fact"}],
        search_id=1,
        goal="",
    )

    asked: dict = {}

    async def _fake_retrieve(query, **kw):
        asked.update(kw, query=query)
        return RetrievalResult(
            accumulator=acc,
            answer_text="draft",
            note="a note",
            transcript=[{"event": "final", "cumulative_agent_turns": 1}],
        )

    monkeypatch.setattr(
        "hirocli.services.memory.models.MemoryRetrievalModelCache.get",
        lambda self, *a, **k: (object(), "fake:model"),
    )
    monkeypatch.setattr(MemoryRetriever, "retrieve", staticmethod(_fake_retrieve))
    monkeypatch.setattr("hirocli.runtime.agent_graph.nodes.memory.house_now",
                        lambda: datetime(2026, 12, 22, 15, 15).astimezone())

    memory = _memory(tmp_path, memory=FakeMemory(), prefs=runtime)
    result = await memory.memory_recall_node(
        {"user_text": "hello", "character_id": "hiro"},
        lambda _e: None,
    )
    assert len(result.get("retrieved_memories") or []) >= 1
    assert result.get("memory_note") == "a note"
    assert asked["query"] == "hello"
    assert asked["now_line"] == "Now (the house's time): Tuesday, December 22, 2026, 3:15 PM."


@pytest.mark.asyncio
async def test_tts_gate_routing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hirocli.domain.preferences.resolve_character_voice", lambda *a, **k: _voice())
    tts = _tts(tmp_path)
    assert tts.tts_gate({"reply_text": "hi", "request_voice_reply": True}) == "tts"
    assert tts.tts_gate({"reply_text": "hi", "request_voice_reply": False}) == "finalize"
    assert tts.tts_gate({"reply_text": None}) == "finalize"
    assert tts.tts_gate({"reply_text": None, "request_voice_reply": True}) == "finalize"
    # A reply that is only a link has nothing to say
    assert tts.tts_gate({"reply_text": "https://example.com/a", "request_voice_reply": True}) == "finalize"


@pytest.mark.asyncio
async def test_tts_gate_no_voice_profile_means_no_voice_reply(tmp_path: Path) -> None:
    # No character voice profile and no voice.hiro_profile → no voice reply.
    tts = _tts(tmp_path)
    assert tts.tts_gate({"reply_text": "hi", "request_voice_reply": True, "character_id": "hiro"}) == "finalize"


@pytest.mark.asyncio
async def test_tts_node_speaks_mp3_with_the_voice_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hirocli.services.voice import engine

    ensure_data_db(tmp_path)
    seed_default_characters(tmp_path)
    runtime = WorkspacePreferencesRuntime(tmp_path)
    monkeypatch.setattr("hirocli.domain.preferences.resolve_character_voice", lambda *a, **k: _voice())
    fake = FakeVoiceEngine(seconds=1.0)
    monkeypatch.setattr(engine, "synthesize", fake.synthesize)
    tts = _tts(tmp_path, prefs=runtime)
    events: list[dict] = []
    result = await tts.tts_node(
        {
            "inbound_id": "in-tts",
            "chat_channel_id": 3,
            "character_id": "hiro",
            "reply_text": "hello there\nhttps://example.com/a",
            "reply_id": "reply-1",
        },
        events.append,
    )
    assert fake.calls and fake.calls[0][1] == "hello there."
    assert result["reply_audio"]["media_type"] == "audio/mpeg"
    tts_events = [e for e in events if e.get("event") == GRAPH_TTS_COMPLETED]
    assert len(tts_events) == 1
    payload = tts_events[0]["payload"]
    assert payload["reply_id"] == "reply-1"
    assert payload["media_type"] == "audio/mpeg"
    assert payload["provider"] == "google"
    assert payload["model"] == "gemini-3.8-flash-tts"
    assert payload["voice"] == "kore"
    assert payload["duration_ms"] == 1000
    mp3 = base64.b64decode(payload["audio_b64"])
    # An MP3 stream: an ID3 tag or an MPEG frame sync (11 set bits).
    assert mp3[:3] == b"ID3" or (mp3[0] == 0xFF and (mp3[1] & 0xE0) == 0xE0)
    assert payload["size"] == len(mp3)


@pytest.mark.asyncio
async def test_tts_node_fills_usage_for_the_ledger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from hirocli.runtime.agent_graph.nodes.tts_support import build_tts_attachment_and_payload
    from hirocli.services.voice.kit import Speech

    speech = Speech(b"\x00\x00" * 24000, 24000, 2.0, 0.01, True, tokens_in=9, tokens_out=50)
    built = build_tts_attachment_and_payload(b"mp3", speech, _voice().profile, "hello there", reply_id="r",
                                             pieces=[])
    assert built.usage_counts["tts_text_tokens"] == 9
    assert built.usage_counts["tts_audio_tokens"] == 50
    assert built.usage_counts["tts_audio_seconds"] == 2.0
    assert built.payload["input_characters"] == len("hello there")
    assert built.payload["output_audio_tokens"] == 50


@pytest.mark.asyncio
async def test_tts_node_no_voice_profile_skips(tmp_path: Path) -> None:
    ensure_data_db(tmp_path)
    seed_default_characters(tmp_path)
    tts = _tts(tmp_path, prefs=WorkspacePreferencesRuntime(tmp_path))
    events: list[dict] = []
    result = await tts.tts_node(
        {"inbound_id": "in-novoice", "chat_channel_id": 3, "character_id": "hiro", "reply_text": "hello"},
        events.append,
    )
    assert result == {}
    assert not any(e.get("event") == GRAPH_TTS_COMPLETED for e in events)


@pytest.mark.asyncio
async def test_tts_node_engine_failure_degrades(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from hirocli.services.voice import engine

    monkeypatch.setattr("hirocli.domain.preferences.resolve_character_voice", lambda *a, **k: _voice())
    monkeypatch.setattr(engine, "synthesize", FakeVoiceEngine(mode="fail").synthesize)
    tts = _tts(tmp_path)
    events: list[dict] = []
    result = await tts.tts_node(
        {"inbound_id": "in-fail", "chat_channel_id": 3, "character_id": "hiro", "reply_text": "hello"},
        events.append,
    )
    assert result == {}
    assert not any(e.get("event") == GRAPH_TTS_COMPLETED for e in events)


async def _spoken_reply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, felt: dict | None = None, late: bool = False,
                        engine_=None, prefs: dict | None = None, **state) -> tuple[FakeVoiceEngine, dict, list[dict]]:
    """One reply through the voice step: what the engine was asked, the step's answer, its events. ``felt`` is what
    the reply was kept with (None: nothing), unless it is ``late``."""
    from hirocli.services.voice import engine

    ensure_data_db(tmp_path)
    runtime = WorkspacePreferencesRuntime(tmp_path)
    if prefs:
        runtime.update_many(prefs)
    monkeypatch.setattr("hirocli.domain.preferences.resolve_character_voice", lambda *a, **k: _voice())
    fake = engine_ or FakeVoiceEngine(seconds=0.2)
    monkeypatch.setattr(engine, "synthesize", fake.synthesize)
    tts = _tts(tmp_path, prefs=runtime)
    if not late:
        tts.services.felt.give("reply-1", felt)
    events: list[dict] = []
    result = await tts.tts_node({"inbound_id": "in-1", "chat_channel_id": 3, "character_id": "hiro", "reply_id": "reply-1",
                                 "reply_text": "All done.", "voice_feels": True, **state}, events.append)
    return fake, result, events


@pytest.mark.asyncio
async def test_a_long_reply_is_said_in_pieces_each_with_the_replys_feeling(tmp_path, monkeypatch) -> None:
    text = ("The match starts at nine tonight, and the whole street is coming over. "
            "Bring your red scarf, the lucky one, and tell your cousin to come early.")
    fake, result, events = await _spoken_reply(tmp_path, monkeypatch, reply_text=text,
                                               felt={"feeling": "excited", "strength": 0.8})
    assert len(fake.calls) == 2 and " ".join(said for _, said in fake.calls) == text
    assert {told(p) for p, _ in fake.calls} == {"# Feeling\nvery excited, thrilled"}
    [payload] = [e["payload"] for e in events if e["event"] == GRAPH_TTS_COMPLETED]
    assert [p["text"] for p in payload["pieces"]] == [said for _, said in fake.calls]
    assert [(p["start_ms"], p["end_ms"]) for p in payload["pieces"]] == [(0, 200), (700, 900)]
    assert payload["duration_ms"] == 900 and result["reply_audio"]["pieces"] == payload["pieces"]
    # What both pieces used: 14 tokens in, 50 out, 0.4 s
    assert (payload["input_text_tokens"], payload["output_audio_tokens"], payload["generated_audio_seconds"]) == (14, 50, 0.4)


@pytest.mark.asyncio
async def test_one_piece_that_fails_leaves_the_reply_with_no_voice(tmp_path, monkeypatch, caplog) -> None:
    class SecondFails(FakeVoiceEngine):
        async def synthesize(self, workspace_path, profile, text, payer=None):
            self._mode = "fail" if self.calls else "ok"
            return await super().synthesize(workspace_path, profile, text, payer)

    _fake, result, events = await _spoken_reply(
        tmp_path, monkeypatch, engine_=SecondFails(seconds=0.2),
        reply_text=("The first half of this reply was made without any trouble at all, as always. "
                    "The second half of it was not made at all, because the provider stopped."))
    assert result == {} and [e["event"] for e in events] == ["graph.error"]
    [line] = [r for r in caplog.records if r.levelname == "ERROR"]
    assert "tts" in line.getMessage()


@pytest.mark.asyncio
async def test_a_voice_that_cant_speak_hands_the_reply_to_its_fallback(tmp_path, monkeypatch, caplog) -> None:
    from hirocli.domain.preferences import VoiceProfile
    from hirocli.domain.preferences.resolvers import ResolvedVoice
    from hirocli.services.voice import VoiceError, engine

    class NoLettersLeft(FakeVoiceEngine):
        async def synthesize(self, workspace_path, profile, text, payer=None):
            if profile.provider == "elevenlabs":
                self.refused = (told(profile), payer.profile_id)
                raise VoiceError("ElevenLabs: no letters left this month")
            return await super().synthesize(workspace_path, profile, text, payer)

    eleven = {"label": "Hiro", "model": "elevenlabs:eleven_v4_turbo", "voice": "v1", "style": "bright", "fallback": "gemini"}
    runtime = WorkspacePreferencesRuntime(tmp_path)
    runtime.update_many({"voice.profiles": {
        "gemini": {"label": "Gemini", "model": "google:gemini-3.8-flash-tts", "voice": "kore"}, "hiro": eleven}})
    ensure_data_db(tmp_path)
    picked = ResolvedVoice(profile_id="hiro", profile=VoiceProfile.model_validate(eleven), source="hiro")
    monkeypatch.setattr("hirocli.domain.preferences.resolve_character_voice", lambda *a, **k: picked)
    fake = NoLettersLeft(seconds=0.2)
    monkeypatch.setattr(engine, "synthesize", fake.synthesize)
    tts = _tts(tmp_path, prefs=runtime)
    tts.services.felt.give("reply-1", {"feeling": "excited", "strength": 0.8})
    events: list[dict] = []
    result = await tts.tts_node({"inbound_id": "in-1", "chat_channel_id": 3, "character_id": "hiro", "reply_id": "reply-1",
                                 "reply_text": "All done.", "voice_feels": True}, events.append)
    # Each voice is told the feeling in its own way
    assert fake.refused == ("[very excited]", "hiro")
    assert told(fake.calls[0][0]) == "# Feeling\nvery excited, thrilled"
    [payload] = [e["payload"] for e in events if e["event"] == GRAPH_TTS_COMPLETED]
    assert (payload["provider"], payload["voice"]) == ("google", "kore") and result["reply_audio"]
    assert any("Gemini speaks instead" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_a_feeling_that_comes_too_late_leaves_the_voice_without_one(tmp_path, monkeypatch) -> None:
    import time

    started = time.monotonic()
    fake, result, _ = await _spoken_reply(tmp_path, monkeypatch, late=True, prefs={"feelings.time_limit_s": 0.5})
    assert told(fake.calls[0][0]) == "warm" and result["reply_audio"]
    assert 0.4 < time.monotonic() - started < 5


@pytest.mark.asyncio
async def test_a_voice_carries_no_feeling_with_the_switch_or_the_characters_feelings_off(tmp_path, monkeypatch) -> None:
    fake, _, _ = await _spoken_reply(tmp_path, monkeypatch, voice_feels=False, felt={"feeling": "excited", "strength": 1.0})
    assert told(fake.calls[0][0]) == "warm"


@pytest.mark.asyncio
@pytest.mark.parametrize(("way", "said"), [
    ("silent", "You won again."), ("laugh", "You won again. <laugh>"), ("written", "You won again. 😂😂")])
async def test_the_emojis_in_a_voice_follow_the_setting(tmp_path, monkeypatch, way, said) -> None:
    fake, _, _ = await _spoken_reply(tmp_path, monkeypatch, reply_text="You won again 😂😂", prefs={"voice.emoji": way})
    assert fake.calls[0][1] == said


@pytest.mark.asyncio
async def test_tts_node_skips_missing_character(tmp_path: Path) -> None:
    tts = _tts(tmp_path)
    events: list[dict] = []
    result = await tts.tts_node(
        {
            "inbound_id": "in-tts-skip",
            "chat_channel_id": 3,
            "character_id": "missing-char",
            "reply_text": "hello",
        },
        events.append,
    )
    assert result == {}
    assert not any(e.get("event") == GRAPH_TTS_COMPLETED for e in events)


# --- Hiro Row 1 - Body: the reply's answer form, while the character's feelings are on ---


@pytest.mark.asyncio
async def test_with_the_characters_feelings_on_the_reply_is_asked_for_its_output_format(tmp_path: Path) -> None:
    ensure_data_db(tmp_path)
    context = _context(tmp_path, prefs=WorkspacePreferencesRuntime(tmp_path))
    on = await context.compose_context_node({"knowledge_sources": [], "feelings": True}, lambda _e: None)
    section = on["turn_context"].split("## Output format", 1)[1]
    assert section.startswith("\n\nAnswer with this form only:\n\n{\n")
    assert '"reply":       "string: Your reply to the person, exactly as the person reads it; empty when' in section
    assert '"feeling":' in section and '"strength":' in section


@pytest.mark.asyncio
async def test_with_the_feelings_off_the_form_asks_for_the_reply_the_emoji_and_the_quote(tmp_path: Path) -> None:
    ensure_data_db(tmp_path)
    context = _context(tmp_path, prefs=WorkspacePreferencesRuntime(tmp_path))
    off = await context.compose_context_node({"knowledge_sources": []}, lambda _e: None)
    section = off["turn_context"].split("## Output format\n\n", 1)[1].split("\n\n## ", 1)[0]
    assert section == (
        'Answer with this form only:\n\n{\n'
        '  "reply": "string: Your reply to the person, exactly as the person reads it; empty when the emoji says it all",\n'
        '  "emoji": "string: The emoji you put on the person\'s message; empty when you put none",\n'
        '  "quote": "string: The earlier message your reply goes back to, so the person sees which one you mean: a few '
        'words of it, exactly as they stand in the conversation; empty when there is none"\n}')


@pytest.mark.asyncio
async def test_memory_out_reads_the_reply_and_its_feeling_from_the_answer(tmp_path: Path) -> None:
    ensure_data_db(tmp_path)
    events: list = []
    memory = _memory(tmp_path, prefs=WorkspacePreferencesRuntime(tmp_path))
    answer = AIMessage(content='{"reply": "Well done!", "feeling": "happy", "strength": 0.8}')
    out = await memory.memory_out_node({"messages": [answer], "inbound_id": "in-1", "feelings": True}, events.append)
    assert out["reply_text"] == "Well done!"
    completed = [e for e in events if isinstance(e, dict) and e.get("event") == "reply.completed"]
    payload = completed[0]["payload"] if completed else events[-1]
    assert "Well done!" in str(payload) and "'feeling': 'happy'" in str(payload)


@pytest.mark.asyncio
async def test_memory_out_sends_an_answer_that_isnt_the_form_as_plain_words(
        tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    ensure_data_db(tmp_path)
    memory = _memory(tmp_path, prefs=WorkspacePreferencesRuntime(tmp_path))
    caplog.set_level("WARNING")
    out = await memory.memory_out_node(
        {"messages": [AIMessage(content="Well done!")], "inbound_id": "in-1", "feelings": True}, lambda _e: None)
    assert out["reply_text"] == "Well done!"
    assert any("no feeling read from its answer" in r.getMessage() and r.levelname == "WARNING"
               for r in caplog.records)


@pytest.mark.asyncio
async def test_memory_out_reads_the_form_without_its_feeling_while_the_feelings_are_off(tmp_path: Path) -> None:
    ensure_data_db(tmp_path)
    memory = _memory(tmp_path, prefs=WorkspacePreferencesRuntime(tmp_path))
    text = '{"reply": "x", "emoji": "😂", "quote": "a duck", "feeling": "happy"}'
    events: list = []
    out = await memory.memory_out_node({"messages": [AIMessage(content=text)], "inbound_id": "in-1"}, events.append)
    assert out["reply_text"] == "x"
    [payload] = [e["payload"] for e in events if e.get("event") == GRAPH_REPLY_COMPLETED]
    assert (payload["emoji"], payload["quote"]) == ("😂", "a duck") and not payload.get("expression")


@pytest.mark.asyncio
async def test_an_answer_that_is_an_emoji_alone_ends_the_turn_with_no_reply(tmp_path: Path) -> None:
    ensure_data_db(tmp_path)
    memory = _memory(tmp_path, prefs=WorkspacePreferencesRuntime(tmp_path))
    events: list = []
    out = await memory.memory_out_node(
        {"messages": [AIMessage(content='{"reply": "", "emoji": "❤️", "quote": ""}')], "inbound_id": "in-1",
         "feelings": True}, events.append)
    assert not out.get("reply_text") and out["emoji_alone"] == "❤️"
    assert [e["payload"]["emoji"] for e in events if e.get("event") == GRAPH_EMOJI_ONLY] == ["❤️"]
    assert not [e for e in events if e.get("event") == GRAPH_REPLY_COMPLETED]


# --- the chat's voice asks the place's switch before it pays ---


@pytest.mark.parametrize(("mode", "goes"), [("off", "finalize"), ("fake", "tts")])
@pytest.mark.asyncio
async def test_voices_off_or_a_stand_in_here_never_pay_for_a_voice(tmp_path: Path, monkeypatch, mode: str, goes: str) -> None:
    ensure_data_db(tmp_path)
    monkeypatch.setattr(tts_module.switchboard, "mode", lambda _system: mode)

    async def paid(*_a: Any, **_k: Any) -> None:
        raise AssertionError("a voice was paid for")

    monkeypatch.setattr("hirocli.services.voice.in_pieces.say", paid)
    monkeypatch.setattr("hirocli.services.voice.audio.to_mp3", lambda pcm, _rate: pcm[:4])
    node = _tts(tmp_path, prefs=WorkspacePreferencesRuntime(tmp_path))
    state = {"inbound_id": "in-1", "character_id": "hiro", "reply_id": "r-1", "reply_text": "It opens at eight.",
             "request_voice_reply": True}
    assert node.tts_gate(state) == goes
    if mode != "fake":
        return
    events: list = []
    out = await node.tts_node(state, events.append)
    [payload] = [e["payload"] for e in events if e.get("event") == GRAPH_TTS_COMPLETED]
    assert payload["provider"] == "fake" and out["reply_audio"]["audio_b64"]
    assert [piece["text"] for piece in payload["pieces"]] == ["It opens at eight."]
