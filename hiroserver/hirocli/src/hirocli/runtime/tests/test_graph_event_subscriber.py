from __future__ import annotations

import base64
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from types import MappingProxyType

from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hirocli.domain.conversation_channel import CHAT_CHANNEL_ID_METADATA_KEY, create_channel
from hirocli.domain.data_store import ensure_data_db
from hirocli.domain.message_store import list_message_history, persist_inbound
from hirocli.runtime.agent_graph import (
    GRAPH_INGEST_COMPLETED,
    GRAPH_LLM_USAGE,
    GRAPH_REPLY_COMPLETED,
    GRAPH_RUN_COMPLETED,
    GRAPH_RUN_FAILED,
    GRAPH_TOOL_COMPLETED,
    GRAPH_TTS_COMPLETED,
)
from hiro_commons.llm_usage import (
    gemini_usage_aggregate_fallback as _gemini_tts_usage_aggregate_fallback,
    modality_token_count as _modality_token_count,
)
from hirocli.runtime.graph_event_subscriber import GraphEventSubscriber


class _DeviceNames:
    def resolve(self, device_id: str) -> str:
        return device_id


@dataclass
class _Ctx:
    workspace_path: Path
    device_names: _DeviceNames


@pytest.mark.asyncio
async def test_graph_events_patch_compact_agent_metadata(tmp_path) -> None:
    ensure_data_db(tmp_path)
    channel = create_channel(tmp_path, name="telemetry", character_id="hiro", user_id=1)
    emitted: list[UnifiedMessage] = []

    async def emit(msg: UnifiedMessage) -> None:
        emitted.append(msg)

    inbound = UnifiedMessage(
        routing=MessageRouting(
            id="user-msg-telemetry",
            channel="devices",
            direction="inbound",
            sender_id="admin",
            metadata={CHAT_CHANNEL_ID_METADATA_KEY: f"server-{channel.id}"},
        ),
        content=[ContentItem(content_type="text", body="hello")],
    )
    sub = GraphEventSubscriber(
        ctx=_Ctx(workspace_path=tmp_path, device_names=_DeviceNames()),  # type: ignore[arg-type]
        emit_outbound=emit,
    )

    # The inbound pipeline saves the message before its tick; the run starts with its row
    sub.begin_run(inbound, await persist_inbound(tmp_path, inbound))
    await sub.dispatch(
        inbound,
        GRAPH_INGEST_COMPLETED,
        {
            "inbound_id": inbound.routing.id,
            "chat_channel_id": channel.id,
            "character_id": "hiro",
            "model_id": "openai:gpt-6-luna",
        },
    )
    await sub.dispatch(
        inbound,
        GRAPH_LLM_USAGE,
        {
            "inbound_id": inbound.routing.id,
            "chat_channel_id": channel.id,
            "model_id": "openai:gpt-6-luna",
            "usage_available": True,
            "input_tokens": 10,
            "output_tokens": 4,
            "total_tokens": 14,
        },
    )
    await sub.dispatch(
        inbound,
        GRAPH_LLM_USAGE,
        {
            "inbound_id": inbound.routing.id,
            "chat_channel_id": channel.id,
            "model_id": "openai:gpt-6-luna",
            "usage_available": True,
            "input_tokens": 3,
            "output_tokens": 2,
            "total_tokens": 5,
        },
    )
    await sub.dispatch(
        inbound,
        GRAPH_TOOL_COMPLETED,
        {
            "inbound_id": inbound.routing.id,
            "chat_channel_id": channel.id,
            "tool_call_id": "call-1",
            "tool_name": "files.head",
            "status": "completed",
            "elapsed_ms": 25,
            "error": None,
            "args": '{"path":"/tmp"}',
            "result": '{"ok":true}',
        },
    )
    await sub.dispatch(
        inbound,
        GRAPH_REPLY_COMPLETED,
        {
            "inbound_id": inbound.routing.id,
            "chat_channel_id": channel.id,
            "thread_id": str(channel.id),
            "reply_text": "hi",
            "reply_id": "reply-telemetry",
            "request_voice_reply": False,
        },
    )

    history = await list_message_history(tmp_path, channel.id, limit=None)
    by_id: dict[str, dict[str, Any]] = {str(row["id"]): row for row in history}
    inbound_agent = by_id["user-msg-telemetry"]["metadata"]["agent"]
    reply_agent = by_id["reply-telemetry"]["metadata"]["agent"]

    assert inbound_agent["status"] == "processing"
    assert inbound_agent["current_step"] == "reply_ready"
    assert inbound_agent["last_event"] == GRAPH_REPLY_COMPLETED
    assert inbound_agent["reply_id"] == "reply-telemetry"
    assert "cost" not in inbound_agent
    assert "elapsed_ms" not in inbound_agent
    assert inbound_agent["usage_total"] == {
        "input_tokens": 13,
        "output_tokens": 6,
        "total_tokens": 19,
    }
    assert "llm_calls" not in inbound_agent
    assert inbound_agent["tools"] == [
        {
            "id": "call-1",
            "name": "files.head",
            "status": "completed",
            "elapsed_ms": 25,
            "args": '{"path":"/tmp"}',
            "result": '{"ok":true}',
        }
    ]
    assert reply_agent == inbound_agent

    await sub.dispatch(
        inbound,
        GRAPH_RUN_COMPLETED,
        {
            "inbound_id": inbound.routing.id,
            "chat_channel_id": channel.id,
            "reply_id": "reply-telemetry",
        },
    )
    history = await list_message_history(tmp_path, channel.id, limit=None)
    by_id = {str(row["id"]): row for row in history}
    inbound_agent = by_id["user-msg-telemetry"]["metadata"]["agent"]
    reply_agent = by_id["reply-telemetry"]["metadata"]["agent"]
    assert inbound_agent["status"] == "completed"
    assert inbound_agent["current_step"] is None
    assert inbound_agent["last_event"] == GRAPH_RUN_COMPLETED
    assert isinstance(inbound_agent["elapsed_ms"], int)
    assert inbound_agent["cost"] == {
        "currency": "USD",
        "estimated_total": 0.0000043,  # gpt-6-luna: 13 × $0.10 + 6 × $0.50 per MTok
        "pricing_available": True,
    }
    assert reply_agent == inbound_agent


@pytest.mark.asyncio
async def test_tts_cost_accumulates_with_existing_llm_cost(tmp_path) -> None:
    ensure_data_db(tmp_path)
    channel = create_channel(tmp_path, name="tts-cost", character_id="hiro", user_id=1)
    emitted: list[UnifiedMessage] = []

    async def emit(msg: UnifiedMessage) -> None:
        emitted.append(msg)

    inbound = UnifiedMessage(
        routing=MessageRouting(
            id="user-msg-tts-cost",
            channel="devices",
            direction="inbound",
            sender_id="admin",
            metadata={CHAT_CHANNEL_ID_METADATA_KEY: f"server-{channel.id}"},
        ),
        content=[ContentItem(content_type="text", body="speak")],
    )
    sub = GraphEventSubscriber(
        ctx=_Ctx(workspace_path=tmp_path, device_names=_DeviceNames()),  # type: ignore[arg-type]
        emit_outbound=emit,
    )

    # The inbound pipeline saves the message before its tick; the run starts with its row
    sub.begin_run(inbound, await persist_inbound(tmp_path, inbound))
    await sub.dispatch(
        inbound,
        GRAPH_INGEST_COMPLETED,
        {
            "inbound_id": inbound.routing.id,
            "chat_channel_id": channel.id,
            "character_id": "hiro",
            "model_id": "openai:gpt-6-luna",
        },
    )
    await sub.dispatch(
        inbound,
        GRAPH_LLM_USAGE,
        {
            "inbound_id": inbound.routing.id,
            "chat_channel_id": channel.id,
            "model_id": "openai:gpt-6-luna",
            "usage_available": True,
            "input_tokens": 10,
            "output_tokens": 4,
            "total_tokens": 14,
        },
    )
    await sub.dispatch(
        inbound,
        GRAPH_REPLY_COMPLETED,
        {
            "inbound_id": inbound.routing.id,
            "chat_channel_id": channel.id,
            "thread_id": str(channel.id),
            "reply_text": "spoken reply",
            "reply_id": "reply-tts-cost",
            "request_voice_reply": True,
        },
    )
    audio_bytes = b"audio"
    await sub.dispatch(
        inbound,
        GRAPH_TTS_COMPLETED,
        {
            "inbound_id": inbound.routing.id,
            "chat_channel_id": channel.id,
            "reply_id": "reply-tts-cost",
            "media_type": "audio/mpeg",
            "size": len(audio_bytes),
            "duration_ms": 1000,
            "audio_b64": base64.b64encode(audio_bytes).decode(),
            "provider": "google",
            "model": "gemini-3.8-flash-tts",
            "voice": "kore",
            "input_characters": 1_000,
            "input_text_tokens": 100,
            "output_audio_tokens": 200,
        },
    )
    await sub.dispatch(
        inbound,
        GRAPH_RUN_COMPLETED,
        {
            "inbound_id": inbound.routing.id,
            "chat_channel_id": channel.id,
            "reply_id": "reply-tts-cost",
        },
    )

    history = await list_message_history(tmp_path, channel.id, limit=None)
    by_id = {str(row["id"]): row for row in history}
    agent = by_id["reply-tts-cost"]["metadata"]["agent"]
    assert agent["cost"] == {
        "currency": "USD",
        "estimated_total": 0.001853,  # Gemini Flash TTS $0.00185 + gpt-6-luna $0.000003
        "pricing_available": True,
    }


def test_modality_token_count_accepts_mapping_proxy_detail_rows() -> None:
    meta = {
        "promptTokensDetails": (
            MappingProxyType({"modality": "TEXT", "tokenCount": 110}),
        ),
        "candidatesTokensDetails": (
            MappingProxyType({"modality": "AUDIO", "tokenCount": 370}),
        ),
    }
    assert (
        _modality_token_count(
            meta,
            detail_keys=("promptTokensDetails",),
            modality="TEXT",
        )
        == 110
    )
    assert (
        _modality_token_count(
            meta,
            detail_keys=("candidatesTokensDetails",),
            modality="AUDIO",
        )
        == 370
    )


def test_gemini_aggregate_fallback_fills_missing_modality_totals() -> None:
    meta = {"promptTokenCount": 92, "candidatesTokenCount": 89}
    assert _gemini_tts_usage_aggregate_fallback(
        meta,
        input_text_tokens=0,
        output_audio_tokens=0,
    ) == (92, 89)


@pytest.mark.asyncio
async def test_graph_run_failed_sets_friendly_error_metadata(tmp_path) -> None:
    ensure_data_db(tmp_path)
    channel = create_channel(tmp_path, name="failures", character_id="hiro", user_id=1)
    emitted: list[UnifiedMessage] = []

    async def emit(msg: UnifiedMessage) -> None:
        emitted.append(msg)

    inbound = UnifiedMessage(
        routing=MessageRouting(
            id="user-msg-failed",
            channel="devices",
            direction="inbound",
            sender_id="admin",
            metadata={CHAT_CHANNEL_ID_METADATA_KEY: f"server-{channel.id}"},
        ),
        content=[ContentItem(content_type="text", body="hello")],
    )
    sub = GraphEventSubscriber(
        ctx=_Ctx(workspace_path=tmp_path, device_names=_DeviceNames()),  # type: ignore[arg-type]
        emit_outbound=emit,
    )

    # The inbound pipeline saves the message before its tick; the run starts with its row
    sub.begin_run(inbound, await persist_inbound(tmp_path, inbound))
    await sub.dispatch(
        inbound,
        GRAPH_INGEST_COMPLETED,
        {
            "inbound_id": inbound.routing.id,
            "chat_channel_id": channel.id,
            "character_id": "hiro",
            "model_id": "openai:gpt-test",
        },
    )
    await sub.dispatch(
        inbound,
        GRAPH_RUN_FAILED,
        {
            "inbound_id": inbound.routing.id,
            "chat_channel_id": channel.id,
            "code": "reply_generation_failed",
            "message": "I couldn't finish generating a reply.",
            "node": "finalize",
        },
    )

    history = await list_message_history(tmp_path, channel.id, limit=None)
    by_id = {str(row["id"]): row for row in history}
    agent = by_id["user-msg-failed"]["metadata"]["agent"]
    assert agent["status"] == "failed"
    assert agent["current_step"] is None
    assert agent["last_event"] == GRAPH_RUN_FAILED
    assert agent["error"] == {
        "message": "I couldn't finish generating a reply.",
        "code": "reply_generation_failed",
        "node": "finalize",
    }
    assert isinstance(agent["elapsed_ms"], int)


@pytest.mark.asyncio
async def test_the_reaction_is_written_on_the_persons_message_and_sent_nowhere(tmp_path) -> None:
    # Hiro Row 1 - Body, phase 10: the chat page reads it from the row at its next poll; no frame carries it
    from hirocli.domain.expression import NOT_SHOWN_KEY, REACTION_KEY
    from hirocli.runtime.agent_graph import GRAPH_REACTION_COMPLETED

    ensure_data_db(tmp_path)
    channel = create_channel(tmp_path, name="reacting", character_id="hiro", user_id=1)
    emitted: list[UnifiedMessage] = []

    async def emit(msg: UnifiedMessage) -> None:
        emitted.append(msg)

    inbound = UnifiedMessage(
        routing=MessageRouting(id="user-msg-react", channel="devices", direction="inbound", sender_id="admin",
                               metadata={CHAT_CHANNEL_ID_METADATA_KEY: f"server-{channel.id}"}),
        content=[ContentItem(content_type="text", body="My cat died this morning.")],
    )
    sub = GraphEventSubscriber(ctx=_Ctx(workspace_path=tmp_path, device_names=_DeviceNames()),  # type: ignore[arg-type]
                               emit_outbound=emit)
    row = await persist_inbound(tmp_path, inbound)
    sub.begin_run(inbound, row)
    reaction = {"feeling": "heartbroken", "strength": 1.0, "by": "model"}
    await sub.dispatch(inbound, GRAPH_REACTION_COMPLETED,
                       {"inbound_id": inbound.routing.id, "inbound_msg_pk": row, "chat_channel_id": channel.id,
                        "reaction": reaction,
                        "not_shown": {"action": {"why": "none"}}})

    history = await list_message_history(tmp_path, channel.id, limit=None)
    by_id = {str(row["id"]): row for row in history}
    assert by_id["user-msg-react"]["metadata"][REACTION_KEY] == reaction
    assert by_id["user-msg-react"]["metadata"][NOT_SHOWN_KEY] == {"action": {"why": "none"}}
    assert emitted == []


@pytest.mark.asyncio
@pytest.mark.parametrize("turn_over", [False, True])  # the reply is out, or the whole turn has ended meanwhile
async def test_a_reaction_that_comes_once_the_reply_is_out_is_kept_as_a_reason_only(tmp_path, turn_over: bool) -> None:
    # The face shows a reaction only while no reply has come: kept as one, it would count as an action that played
    from hirocli.domain.expression import NOT_SHOWN_KEY, REACTION_KEY
    from hirocli.runtime.agent_graph import GRAPH_REACTION_COMPLETED

    ensure_data_db(tmp_path)
    channel = create_channel(tmp_path, name="late", character_id="hiro", user_id=1)

    async def emit(msg: UnifiedMessage) -> None:
        raise AssertionError("no frame carries a reaction")

    inbound = UnifiedMessage(
        routing=MessageRouting(id="user-msg-late", channel="devices", direction="inbound", sender_id="admin",
                               metadata={CHAT_CHANNEL_ID_METADATA_KEY: f"server-{channel.id}"}),
        content=[ContentItem(content_type="text", body="Ha!")],
    )
    sub = GraphEventSubscriber(ctx=_Ctx(workspace_path=tmp_path, device_names=_DeviceNames()),  # type: ignore[arg-type]
                               emit_outbound=emit)
    saved = await persist_inbound(tmp_path, inbound)
    sub.begin_run(inbound, saved)
    sub._run_state[inbound.routing.id]["reply_pk"] = 99  # the reply is out
    if turn_over:
        await sub.end_run(inbound.routing.id)
    await sub.dispatch(inbound, GRAPH_REACTION_COMPLETED, {
        "inbound_id": inbound.routing.id, "inbound_msg_pk": saved, "chat_channel_id": channel.id, "not_shown": {},
        "reaction": {"feeling": "amused", "strength": 1.0, "by": "model", "action": {"name": "laughing"}}})

    [row] = await list_message_history(tmp_path, channel.id, limit=None)
    assert REACTION_KEY not in row["metadata"]
    assert row["metadata"][NOT_SHOWN_KEY] == {"feeling": {"why": "late", "name": "amused"},
                                              "action": {"why": "late", "name": "laughing"}}


@pytest.mark.asyncio
async def test_while_hiro_tries_again_the_persons_message_says_so(tmp_path) -> None:
    # The admin's chat page reads the step from the row and says it beside the typing dots; no frame is sent for it
    from hirocli.runtime.agent_graph import GRAPH_LLM_TRYING_AGAIN

    ensure_data_db(tmp_path)
    channel = create_channel(tmp_path, name="again", character_id="hiro", user_id=1)

    async def emit(msg: UnifiedMessage) -> None:
        raise AssertionError("trying again is no message")

    inbound = UnifiedMessage(
        routing=MessageRouting(id="user-msg-again", channel="devices", direction="inbound", sender_id="admin",
                               metadata={CHAT_CHANNEL_ID_METADATA_KEY: f"server-{channel.id}"}),
        content=[ContentItem(content_type="text", body="hi")],
    )
    sub = GraphEventSubscriber(ctx=_Ctx(workspace_path=tmp_path, device_names=_DeviceNames()),  # type: ignore[arg-type]
                               emit_outbound=emit)
    sub.begin_run(inbound, await persist_inbound(tmp_path, inbound))
    who = {"inbound_id": inbound.routing.id, "chat_channel_id": channel.id}
    await sub.dispatch(inbound, GRAPH_LLM_TRYING_AGAIN, who)
    [row] = await list_message_history(tmp_path, channel.id, limit=None)
    assert row["metadata"]["agent"]["current_step"] == "trying_again"
    await sub.dispatch(inbound, GRAPH_LLM_USAGE, {**who, "model_id": "fake:model", "usage_available": False})
    [row] = await list_message_history(tmp_path, channel.id, limit=None)
    assert row["metadata"]["agent"]["current_step"] == "thinking"
