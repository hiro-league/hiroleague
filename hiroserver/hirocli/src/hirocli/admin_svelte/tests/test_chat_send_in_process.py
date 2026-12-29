"""The admin's chat sends inside the core as its signed-in person, never as a writer named through the control port."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from hirocli.admin.features.chat_channels import service as chat
from hirocli.tools.registry import ToolRegistry, port_policy


@dataclass
class _Sent:
    message_id: str
    writer: str


class _MessageSend:
    def __init__(self, name: str = "message_send") -> None:
        self.name = name
        self.calls: list[dict[str, Any]] = []

    async def execute_async(self, **params: Any) -> _Sent:
        self.calls.append(params)
        return _Sent("m1", params.get("person_id") or "the owner")


@pytest.fixture
def core_loop() -> Iterator[asyncio.AbstractEventLoop]:
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    yield loop
    loop.call_soon_threadsafe(loop.stop)
    thread.join(timeout=5)
    loop.close()


def _server(tmp_path: Path, loop: asyncio.AbstractEventLoop, tool: _MessageSend) -> Any:
    registry = ToolRegistry(policy=port_policy)
    registry._tools[tool.name] = tool  # type: ignore[assignment]  # a stand-in for the real tool
    return SimpleNamespace(workspace_path=tmp_path, tool_registry=registry, loop=loop)


def _service(monkeypatch: pytest.MonkeyPatch, path: Path, through_port: list[dict[str, Any]]) -> chat.ChatChannelsService:
    svc = chat.ChatChannelsService()
    monkeypatch.setattr(svc, "_workspace_path", lambda _wid: path)

    def post(_wp: Path, tool: str, params: dict[str, Any]) -> dict[str, Any]:
        through_port.append({"tool": tool, **params})
        return {"message_id": "m2"}

    monkeypatch.setattr(chat, "post_invoke_sync", post)
    return svc


def test_in_its_own_workspace_the_admin_sends_in_process_as_the_person(
        tmp_path: Path, core_loop: asyncio.AbstractEventLoop, monkeypatch: pytest.MonkeyPatch) -> None:
    tool, port = _MessageSend(), []
    svc = _service(monkeypatch, tmp_path, port)
    out = svc.send_chat_message("ws", 3, text="hello", person_id="kid", owner=False,
                                server=_server(tmp_path, core_loop, tool))
    assert out.ok and out.data == {"message_id": "m1", "writer": "kid"}
    assert port == [] and tool.calls[0]["person_id"] == "kid" and tool.calls[0]["text"] == "hello"


def test_another_workspace_goes_through_its_port_as_its_owner_and_only_for_the_owner(
        tmp_path: Path, core_loop: asyncio.AbstractEventLoop, monkeypatch: pytest.MonkeyPatch) -> None:
    other = tmp_path / "other"
    other.mkdir()
    tool, port = _MessageSend(), []
    svc = _service(monkeypatch, other, port)
    server = _server(tmp_path, core_loop, tool)
    refused = svc.send_chat_message("ws2", 3, text="hi", person_id="kid", owner=False, server=server)
    assert not refused.ok and "owner" in (refused.error or "")
    sent = svc.send_chat_message("ws2", 3, text="hi", person_id="me", owner=True, server=server)
    assert sent.ok and tool.calls == []
    assert port[0]["tool"] == "message_send" and "person_id" not in port[0]


def test_an_emoji_goes_as_a_message_does_and_a_refusal_comes_back_in_its_words(
        tmp_path: Path, core_loop: asyncio.AbstractEventLoop, monkeypatch: pytest.MonkeyPatch) -> None:
    tool, port = _MessageSend("message_react"), []
    svc = _service(monkeypatch, tmp_path, port)
    server = _server(tmp_path, core_loop, tool)
    assert svc.put_emoji("ws", 3, "h-1", "😂", person_id="kid", server=server).ok
    assert port == [] and tool.calls == [
        {"channel_id": 3, "message_id": "h-1", "emoji": "😂", "workspace": "ws", "person_id": "kid"}]

    async def refused(**_params: Any) -> None:
        raise ValueError("Pick one emoji.")

    async def broken(**_params: Any) -> None:
        raise KeyError("a secret of the code")

    monkeypatch.setattr(tool, "execute_async", refused)
    assert svc.put_emoji("ws", 3, "h-1", "ok", person_id="kid", server=server).error == "Pick one emoji."
    monkeypatch.setattr(tool, "execute_async", broken)
    assert svc.put_emoji("ws", 3, "h-1", "x", person_id="kid", server=server).error == "Something went wrong. The emoji wasn't saved."

    other = tmp_path / "other"
    other.mkdir()
    svc = _service(monkeypatch, other, port)
    assert not svc.put_emoji("ws2", 3, "h-1", "", person_id="kid", server=server).ok
    assert svc.put_emoji("ws2", 3, "h-1", "", person_id="me", owner=True, server=server).ok
    assert port[0]["tool"] == "message_react" and "person_id" not in port[0]
