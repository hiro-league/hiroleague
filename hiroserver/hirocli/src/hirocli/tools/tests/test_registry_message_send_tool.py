"""Tests for ToolRegistry async dispatch / runtime injection and MessageSendTool."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from hiro_commons.constants.domain import MANDATORY_CHANNEL_NAME
from hiro_commons.sqlite import Busy
from hirocli.domain.data_store import ensure_data_db
from hirocli.domain.conversation_channel import (
    CHAT_CHANNEL_LOCAL_ID_PREFIX,
    create_channel,
)
from hirocli.runtime import chat_writer
from hirocli.tools.base import Tool, ToolParam
from hirocli.tools.conversation import (
    SYNTHETIC_ADMIN_ORIGIN,
    SYNTHETIC_ADMIN_SENDER_ID,
    MessageSendResult,
    MessageSendTool,
)
from hirocli.tools.registry import (
    RuntimeContext,
    ToolAsyncOnlyError,
    ToolExecutionError,
    ToolRefusedHere,
    ToolRegistry,
)


@pytest.fixture(autouse=True)
def _owner_at_this_machine():
    """These calls stand for the control port and the hiro command, which name the owner at this machine (Ground B
    phase 11: a call that names nobody is refused)."""
    from hirocli.domain.callers import OWNER_AT_THIS_MACHINE, acting

    with acting(OWNER_AT_THIS_MACHINE):
        yield


class FakeCommManager:
    """Minimal stand-in — ``MessageSendTool`` only needs ``ctx.workspace_path`` and ``receive()``."""

    def __init__(self, workspace_path: Path, *, takes_in: bool = True) -> None:
        self.ctx = SimpleNamespace(workspace_path=workspace_path)
        self.calls: list[dict[str, Any]] = []
        self._takes_in = takes_in

    async def receive(
        self,
        data: dict[str, Any],
        *,
        person_id: str | None = None,
    ) -> bool:
        self.calls.append({"data": data, "person_id": person_id})
        return self._takes_in


class EchoTool(Tool):
    runtime = False
    name = "echo_registry_test"
    description = "Test sync tool"
    params = {"s": ToolParam(str, "string to echo")}

    def execute(self, s: str) -> dict[str, str]:
        return {"echo": s}


class TracksRuntimeTool(Tool):
    runtime = True
    name = "tracks_runtime_registry_test"
    description = "Records attach_runtime ctx"
    params = {}

    def __init__(self) -> None:
        self.seen_runtime: RuntimeContext | None = None

    def attach_runtime(self, ctx: Any) -> None:
        self.seen_runtime = ctx

    def execute(self, **_: Any) -> str:
        return "unused"

    async def execute_async(self) -> dict[str, str]:
        rt = self.seen_runtime
        ok = rt is not None and rt.comm_manager is not None
        return {"attached": str(ok)}


@pytest.mark.asyncio
async def test_registry_invoke_async_uses_execute_async_when_present(tmp_path: Path) -> None:
    ensure_data_db(tmp_path)
    ch = create_channel(tmp_path, name="RegTestCh", character_id="c1")

    fake = FakeCommManager(tmp_path)
    loop = asyncio.get_running_loop()
    rctx = RuntimeContext(comm_manager=fake, loop=loop)

    reg = ToolRegistry(runtime=rctx)
    reg.register(MessageSendTool())

    out = await reg.invoke_async(
        "message_send",
        {"channel_id": ch.id, "text": " hello "},
    )
    assert isinstance(out.result, MessageSendResult)
    assert out.result.channel_id == ch.id

    assert len(fake.calls) == 1
    call = fake.calls[0]

    routing = call["data"]["routing"]
    assert routing["channel"] == MANDATORY_CHANNEL_NAME
    assert routing["sender_id"] == SYNTHETIC_ADMIN_SENDER_ID
    assert routing["metadata"]["origin"] == SYNTHETIC_ADMIN_ORIGIN
    # Wire ``chat_channel_id`` matches the form Flutter clients send
    # (``server-<id>``) so the live broadcast mirror is filed against the
    # device's local channel row, not against the raw int.
    assert (
        routing["metadata"]["chat_channel_id"]
        == f"{CHAT_CHANNEL_LOCAL_ID_PREFIX}{ch.id}"
    )
    assert call["data"]["content"][0]["content_type"] == "text"
    assert call["data"]["content"][0]["body"] == "hello"


@pytest.mark.asyncio
async def test_registry_invoke_async_to_thread_for_sync_tool() -> None:
    reg = ToolRegistry()
    reg.register(EchoTool())
    out = await reg.invoke_async("echo_registry_test", {"s": "ping"})
    assert out.result == {"echo": "ping"}


def test_registry_invoke_raises_tool_async_only_for_message_send() -> None:
    reg = ToolRegistry()
    reg.register(MessageSendTool())
    with pytest.raises(ToolAsyncOnlyError, match="invoke_async"):
        reg.invoke("message_send", {"channel_id": 1, "text": "x"})


@pytest.mark.asyncio
async def test_registry_invoke_async_wraps_missing_runtime_as_tool_execution_error(
    tmp_path: Path,
) -> None:
    ensure_data_db(tmp_path)
    ch = create_channel(tmp_path, name="NoRuntimeCh", character_id="c2")

    reg = ToolRegistry()
    reg.register(MessageSendTool())
    with pytest.raises(ToolExecutionError) as exc_info:
        await reg.invoke_async("message_send", {"channel_id": ch.id, "text": "x"})
    assert "runtime context" in str(exc_info.value.cause).lower()


@pytest.mark.asyncio
async def test_registry_register_attaches_runtime_for_runtime_tools(tmp_path: Path) -> None:
    fake = FakeCommManager(tmp_path)
    loop = asyncio.get_running_loop()
    rctx = RuntimeContext(comm_manager=fake, loop=loop)

    tool = TracksRuntimeTool()
    reg = ToolRegistry(runtime=rctx)
    reg.register(tool)

    assert tool.seen_runtime is rctx
    out = await reg.invoke_async("tracks_runtime_registry_test", {})
    assert out.result == {"attached": "True"}


@pytest.mark.asyncio
async def test_message_send_execute_async_audio_payload_metadata(tmp_path: Path) -> None:
    ensure_data_db(tmp_path)
    ch = create_channel(tmp_path, name="AudioCh", character_id="c3")

    fake = FakeCommManager(tmp_path)
    loop = asyncio.get_running_loop()
    tool = MessageSendTool()
    tool.attach_runtime(RuntimeContext(comm_manager=fake, loop=loop))

    raw = b"\x00\x01\x02"
    b64 = base64.b64encode(raw).decode("ascii")

    result = await tool.execute_async(
        ch.id,
        audio_base64=b64,
        audio_mime_type="audio/webm",
        audio_duration_ms=500,
    )

    assert result.message_id
    assert result.channel_id == ch.id

    assert len(fake.calls) == 1
    item = fake.calls[0]["data"]["content"][0]
    assert item["content_type"] == "audio"
    assert "blob_id" in item["metadata"]
    assert item["metadata"]["mime_type"] == "audio/webm"
    assert item["metadata"]["duration_ms"] == 500
    assert item["metadata"]["size"] == len(raw)
    assert item["metadata"]["chunk_count"] >= 1


@pytest.mark.asyncio
async def test_a_message_the_core_didnt_take_in_is_not_reported_as_sent(tmp_path: Path) -> None:
    # The core's database was busy past its wait at its own check: the tool answered "sent" for a dropped message
    ensure_data_db(tmp_path)
    ch = create_channel(tmp_path, name="BusyCh", character_id="c4")
    tool = MessageSendTool()
    tool.attach_runtime(RuntimeContext(comm_manager=FakeCommManager(tmp_path, takes_in=False),
                                       loop=asyncio.get_running_loop()))

    with pytest.raises(ValueError, match="Not sent: Hiro couldn't take the message in just now"):
        await tool.execute_async(ch.id, text="hello")


@pytest.mark.asyncio
async def test_a_message_sent_while_the_database_is_busy_is_refused_in_words(tmp_path: Path, monkeypatch) -> None:
    ensure_data_db(tmp_path)
    ch = create_channel(tmp_path, name="BusyCheckCh", character_id="c6")
    fake = FakeCommManager(tmp_path)
    tool = MessageSendTool()
    tool.attach_runtime(RuntimeContext(comm_manager=fake, loop=asyncio.get_running_loop()))

    def busy_database(*_args: Any, **_kwargs: Any) -> None:
        raise Busy("data.db's writers' turn didn't come in 30 s")

    monkeypatch.setattr(chat_writer, "writer_of", busy_database)  # the tool's own check, before the core's
    with pytest.raises(ValueError, match="Not sent: Hiro couldn't take the message in just now"):
        await tool.execute_async(ch.id, text="hello")
    assert fake.calls == []


@pytest.mark.asyncio
async def test_message_send_execute_async_requires_exactly_one_body_source(tmp_path: Path) -> None:
    ensure_data_db(tmp_path)
    ch = create_channel(tmp_path, name="DupCh", character_id="c5")

    fake = FakeCommManager(tmp_path)
    loop = asyncio.get_running_loop()
    tool = MessageSendTool()
    tool.attach_runtime(RuntimeContext(comm_manager=fake, loop=loop))

    with pytest.raises(ValueError, match="exactly one"):
        await tool.execute_async(ch.id, text="a", audio_base64="eA==")


def test_tool_registry_tool_instances_sorted_by_name() -> None:
    """tool_instances returns tools sorted by name regardless of registration order."""
    reg = ToolRegistry()
    reg.register(TracksRuntimeTool())
    reg.register(EchoTool())
    assert [t.name for t in reg.tool_instances()] == ["echo_registry_test", "tracks_runtime_registry_test"]


@pytest.mark.asyncio
async def test_a_registry_call_that_names_nobody_is_refused() -> None:
    """Ground B phase 11: a registry with no policy ran anything for anyone; a call now runs only for a caller."""
    from hirocli.domain.callers import _CURRENT

    reg = ToolRegistry()
    reg.register(EchoTool())
    token = _CURRENT.set(None)
    try:
        with pytest.raises(ToolRefusedHere) as refused:
            await reg.invoke_async("echo_registry_test", {"s": "ping"})
        with pytest.raises(ToolRefusedHere):
            reg.invoke("echo_registry_test", {"s": "ping"})
    finally:
        _CURRENT.reset(token)
    assert refused.value.reason == "no_caller"
