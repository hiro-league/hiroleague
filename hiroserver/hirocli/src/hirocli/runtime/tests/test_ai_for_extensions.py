"""Phase 7a end to end: an extension's declared AI uses, ai.ask / ai.profiles, and Refresh.

The real extension socket and the SDK's client in a temporary workspace: the uses the
extension declares when it pairs are kept, it asks on the profile picked for "home:<use>"
(a fake chat model answers), the app can't call the AI methods, and Refresh reads changed
uses so the Uses list marks the new and the removed ones.
"""

from __future__ import annotations

from hirocli.runtime.tests.approved import approve_every_app

import asyncio
import json
import socket
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from hiro_channel_sdk.constants import METHOD_AI_ASK
from hiro_channel_sdk.extension import (
    STATUS_CONNECTED,
    STATUS_NOT_PAIRED,
    ExtensionClient,
    ExtensionCredentials,
    ExtensionInfo,
    ExtensionRequestError,
    ExtensionUse,
    build_request,
)
from hirocli.domain.config import Config
from hirocli.domain.extensions import list_paired_extensions, start_extension_pairing
from hirocli.domain.preferences import WorkspacePreferences
from hirocli.runtime.ai_for_extensions import AI_REQUEST_HANDLERS
from hirocli.runtime.extension_manager import ExtensionManager
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.runtime.request_handler import CALLER_DEVICE, CALLER_EXTENSION, RequestHandler
from hirocli.runtime.tests.links import links_of
from hirocli.services.ai_ask import providers as providers_mod
from hirocli.services.ai_ask import runner as runner_mod
from hirocli.services.ai_ask import use_rows
from hirocli.runtime.running_work import RunningWork

GEMINI = "google:gemini-3.8-flash"


class _Store:
    def is_configured(self, provider_id: str) -> bool:
        return True

    def get(self, provider_id: str) -> None:
        return None


class _Chat:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def with_structured_output(self, schema: Any, include_raw: bool = False, **kwargs: Any) -> "_Chat":
        return self

    async def ainvoke(self, messages: list[Any]) -> dict[str, Any]:
        self.prompts.append(messages[0].content[-1]["text"])
        raw = AIMessage(content='{"kind": "news"}', usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15})
        return {"raw": raw, "parsed": {"kind": "news"}, "parsing_error": None}


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def _wait_for(predicate: Any, timeout: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not reached in time")
        await asyncio.sleep(0.02)


def _core(workspace: Path, port: int) -> tuple[ExtensionManager, RequestHandler, SimpleNamespace]:
    prefs = WorkspacePreferences.model_validate(
        {"ai": {"profiles": {"sites": {"label": "Short texts", "model": GEMINI}}, "uses": {"home:sites": "sites"}}}
    )
    ctx = SimpleNamespace(
        workspace_path=workspace,
        workspace_name="test",
        config=Config(extension_host="127.0.0.1", extension_port=port),
        channel_links=links_of(workspace),
        stop_event=asyncio.Event(),
        running_work=RunningWork(),
        preferences=WorkspacePreferencesRuntime(workspace, initial=prefs),
        extension_manager=None,
    )
    handler = RequestHandler(ctx)  # type: ignore[arg-type]
    for name, fn, callers in AI_REQUEST_HANDLERS:
        handler.register(name, fn, callers=callers)
    manager = ExtensionManager(ctx, handler)  # type: ignore[arg-type]
    ctx.extension_manager = manager
    return manager, handler, ctx


def _info(*uses: ExtensionUse) -> ExtensionInfo:
    return ExtensionInfo(name="home", version="1.0.0", uses=list(uses))


ASK = ExtensionUse(id="ask", name="Ask a camera", pictures=4)
SITES = ExtensionUse(id="sites", name="Sorting sites")
WAKE = ExtensionUse(id="wakeword", name="Wake word check", sound=True)


def test_uses_are_kept_asks_answer_and_refresh_marks_new_and_removed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    chat = _Chat()
    monkeypatch.setattr(providers_mod, "build_chat_model_from_tuning", lambda model_id, **kw: chat)
    monkeypatch.setattr(runner_mod, "_credential_store", lambda path: _Store())

    async def scenario() -> None:
        workspace = tmp_path / "ws"
        port = _free_port()
        manager, handler, ctx = _core(workspace, port)
        server = asyncio.create_task(manager.run())
        await _wait_for(lambda: manager.listen_state()["listening"])
        client = ExtensionClient(f"ws://127.0.0.1:{port}", _info(ASK, SITES), ExtensionCredentials(tmp_path / "home"))
        running = asyncio.create_task(client.run())
        await _wait_for(lambda: client.status == STATUS_NOT_PAIRED)
        client.pair(start_extension_pairing(workspace, code_length=6, ttl_seconds=60).code)
        await _wait_for(lambda: client.status == STATUS_CONNECTED)
        approve_every_app(workspace)  # Permissions phase 8: not what this test is about

        # The declared uses are kept with the paired extension ("json" on the wire).
        [paired] = list_paired_extensions(workspace)
        assert [(u["id"], u["pictures"], u["json"]) for u in paired.declared_uses()] == [("ask", 4, True), ("sites", 0, True)]

        # ai.profiles: the profiles and this extension's use → profile map.
        listed = await client.request("ai.profiles")
        assert listed["uses"] == {"sites": "sites"}
        [row] = listed["profiles"]
        assert (row["id"], row["kind"], row["provider"], row["budget_hint"]) == ("sites", "api", "google", "$1 a day")

        # ai.ask on the use's profile; the answer has the contract's shape.
        answer = await client.request(
            METHOD_AI_ASK, {"use": "sites", "prompt": "Sort example.com", "schema": {"type": "object"}}, timeout=10
        )
        assert json.loads(answer["text"]) == {"kind": "news"}
        assert (answer["profile_id"], answer["tokens"], answer["plan"]) == ("sites", 15, False)
        assert chat.prompts == ["Sort example.com"]
        # A use with no profile picked: no_profile. A bad picture: invalid.
        with pytest.raises(ExtensionRequestError) as err:
            await client.request(METHOD_AI_ASK, {"use": "ask", "prompt": "Anyone there?"})
        assert err.value.code == "no_profile"
        with pytest.raises(ExtensionRequestError) as err:
            await client.request(METHOD_AI_ASK, {"use": "sites", "prompt": "x", "pictures": ["not base64!"]})
        assert err.value.code == "invalid"

        # The app (a device) can't call the AI methods: they look unknown to it.
        device_msg = build_request(METHOD_AI_ASK, {"use": "sites", "prompt": "x"}, sender_id="phone", direction="inbound")
        refused = await handler.handle(device_msg, emit_outbound=_Sink(), caller=CALLER_DEVICE)
        assert refused is not None and json.loads(refused.content[0].body)["error"]["code"] == "method_not_found"

        # Refresh: the extension now declares wakeword and no longer sites.
        client._info = _info(ASK, WAKE)
        info = await manager.refresh_info(paired.extension_id)
        assert [u["id"] for u in info["uses"]] == ["ask", "wakeword"]
        [ext] = use_rows(workspace, ctx.preferences.current)
        status = {u["key"]: u["status"] for u in ext["uses"]}
        assert status == {"home:ask": "ok", "home:wakeword": "new", "home:sites": "removed"}
        assert manager.snapshot()[paired.extension_id]["info"]["uses"][1]["sound"] is True

        # Refresh never renames: the name is fixed at pairing, so a declaration under another name is refused
        client._info = client._info.model_copy(update={"name": "house"})
        with pytest.raises(ExtensionRequestError) as caught:
            await manager.refresh_info(paired.extension_id)
        assert caught.value.code == "name_fixed" and "paired as “home”" in caught.value.message
        assert [e.name for e in list_paired_extensions(workspace)] == ["home"]

        await client.stop()
        ctx.stop_event.set()
        await asyncio.wait_for(asyncio.gather(server, running, return_exceptions=True), timeout=5)

    asyncio.run(scenario())


class _Sink:
    def __init__(self) -> None:
        self.sent: list[Any] = []

    async def __call__(self, msg: Any) -> None:
        self.sent.append(msg)


def test_request_methods_are_extensions_only() -> None:
    from hirocli.runtime.request_methods import _REGISTERED_HANDLERS

    callers = {name: who for name, _, who in _REGISTERED_HANDLERS}
    assert callers["ai.ask"] == frozenset({CALLER_EXTENSION})
    assert callers["ai.profiles"] == frozenset({CALLER_EXTENSION})
    assert callers["ai.usage"] == frozenset({CALLER_EXTENSION})


def test_ai_usage_answers_every_askers_questions_per_hour(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    from hirocli.runtime.ai_for_extensions import handle_ai_usage
    from hirocli.services.ai_usage.store import UsageCall, record_strict

    at = datetime(2026, 11, 27, 10, 15, tzinfo=UTC)
    plan = dict(kind="question", provider="claude-code", model="claude-opus-5-5", billing="plan")
    # two people's asks of one use in one hour add up; the person and the label stay in the core
    record_strict(tmp_path, UsageCall(source="study", use="tutor", person_id="p1", tokens_in=100, estimate=1.5, **plan), at)
    record_strict(tmp_path, UsageCall(source="study", use="tutor", person_id="p2", tokens_in=50, estimate=0.5, **plan), at)
    record_strict(tmp_path, UsageCall(source="code", use="review", kind="question", billing="api", cost=2.0), at)
    record_strict(tmp_path, UsageCall(source="home", kind="speech", billing="api", cost=0.1), at)  # not a question
    ctx = SimpleNamespace(workspace_path=tmp_path)

    def ask(**params: Any) -> dict[str, Any]:
        return asyncio.run(handle_ai_usage({"start": "2026-11-26T09:00:00Z", "end": "2026-12-03T09:00:00Z", **params}, ctx))  # type: ignore[arg-type]

    [row] = ask(billing="plan")["rows"]
    assert row | {"hour": "2026-11-27T10:00:00Z"} == row
    assert (row["source"], row["use"], row["model"], row["requests"], row["tokens_in"], row["estimate"]) == (
        "study", "tutor", "claude-opus-5-5", 2, 150, 2.0)
    assert {r["source"] for r in ask()["rows"]} == {"study", "code"}


@pytest.mark.parametrize("params", [
    {"start": "yesterday", "end": "2026-12-03T09:00:00Z"},
    {"start": "2026-12-03T09:00:00Z", "end": "2026-11-26T09:00:00Z"},
    {"start": "2026-01-01T00:00:00Z", "end": "2026-12-03T09:00:00Z"},
    {"start": "2026-11-26T09:00:00Z", "end": "2026-12-03T09:00:00Z", "billing": "free"},
])
def test_ai_usage_refuses_a_span_it_cant_read(tmp_path: Path, params: dict[str, Any]) -> None:
    from hirocli.runtime.ai_for_extensions import handle_ai_usage
    from hirocli.runtime.request_handler import RequestRefused

    with pytest.raises(RequestRefused) as refused:
        asyncio.run(handle_ai_usage(params, SimpleNamespace(workspace_path=tmp_path)))  # type: ignore[arg-type]
    assert refused.value.code == "invalid"


def test_ai_plans_answers_each_plan_tools_sign_in_for_apps_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`ai.plans` (NetHiro's System health): one row per plan tool, read off the loop, never its account; open to every
    paired app on its own (APP_METHODS)."""
    from hiro_channel_sdk.approvals import ALWAYS, APP_METHODS

    from hirocli.runtime.ai_for_extensions import handle_ai_plans
    from hirocli.services.plans import ops

    rows = [{"id": "claude_code", "name": "Claude Code", "signed_in": True, "attention": False}]
    monkeypatch.setattr(ops, "health", lambda ws: rows if ws == tmp_path else [])
    answer = asyncio.run(handle_ai_plans({}, SimpleNamespace(workspace_path=tmp_path)))  # type: ignore[arg-type]
    assert answer == {"tools": rows}
    callers = {name: c for name, _fn, c in AI_REQUEST_HANDLERS}
    assert callers["ai.plans"] == frozenset({CALLER_EXTENSION}) and APP_METHODS["ai.plans"].app == ALWAYS
