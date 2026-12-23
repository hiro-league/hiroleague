"""The setup tools (Onboarding, phase 3): `hiro setup` and the admin list the same items, the core's and each
connected app's; filling one is the core.setup story, titled by its outcome; an app's value is checked and saved by
the app, and its answer comes back with no value in it."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_channel_sdk import ExtensionRequestError
from hiro_channel_sdk.constants import METHOD_EXTENSION_SETUP, METHOD_EXTENSION_SETUP_SAVE
from hiro_commons.logging_foundation.line import ATTRIBUTES

from hirocli.services.setup.core_items import Context, SetupError
from hirocli.services.setup.test_setup import GOOD_KEY, ctx, provider  # noqa: F401 (the fixtures)
from hirocli.tools import setup_items
from hirocli.tools.setup_items import SetupFillTool, SetupListTool

HA_ITEM = {"id": "ha", "title": "Home Assistant", "level": "needed", "group": "Reach Home Assistant", "done": False,
           "fields": [{"key": "token", "label": "Its token", "kind": "secret"}],
           "link": {"app": "home", "path": "/settings/ha"}}


class FakeManager:
    """The running server's ExtensionManager: HomeHiro connected, its one item, and what it was asked."""

    def __init__(self, workspace_path: Any) -> None:
        self.asked: list[tuple[str, str, dict[str, Any]]] = []
        self.workspace_path = workspace_path

    def snapshot(self) -> dict[str, dict[str, Any]]:
        return {"ext-home": {"name": "home", "info": {}}, "ext-old": {"name": "old", "info": {}}}

    async def request(self, eid: str, method: str, params: dict[str, Any], *, timeout: float) -> dict[str, Any]:
        self.asked.append((eid, method, params))
        if eid == "ext-old":
            raise ExtensionRequestError("method_not_found", f"Unknown method: {method}")
        if method == METHOD_EXTENSION_SETUP:
            return {"items": [HA_ITEM]}
        assert method == METHOD_EXTENSION_SETUP_SAVE
        if params["values"].get("token") == GOOD_KEY:
            return {"saved": True, "done": True, "field": "", "fix": ""}
        return {"saved": False, "done": False, "field": "token", "fix": "Home Assistant refused this token."}


@pytest.fixture
def running(ctx: Context, monkeypatch: pytest.MonkeyPatch) -> FakeManager:  # noqa: F811 (the fixture)
    """The tools as the running server has them: its runtime, serving this test's workspace."""
    monkeypatch.setattr(setup_items, "_context", lambda workspace: ctx)
    return FakeManager(ctx.path)


def _attach(tool: Any, manager: FakeManager) -> Any:
    tool.attach_runtime(SimpleNamespace(comm_manager=SimpleNamespace(
        ctx=SimpleNamespace(extension_manager=manager, workspace_path=manager.workspace_path))))
    return tool


def test_the_terminal_and_the_server_list_the_same_core_items(running: FakeManager) -> None:
    here = SetupListTool().execute()
    served = asyncio.run(_attach(SetupListTool(), running).execute_async())
    assert served.sources[0] == here.sources[0]  # hiro setup without the server == the admin's list
    assert [s["name"] for s in served.sources] == ["hiroleague", "home", "old"]
    assert served.sources[1]["items"][0]["id"] == "ha"
    assert served.sources[2]["items"] == [] and served.sources[2]["error"] == ""  # an app from before: nothing
    assert served.needed_left == 3  # the owner, the AI key, Home Assistant
    assert "apps weren't asked" in here.note and served.note == ""


def test_filling_the_ai_key_is_the_setup_story_and_answers_its_next_step(running: FakeManager, provider: list,  # noqa: F811
                                                                         caplog) -> None:
    caplog.set_level(logging.DEBUG)
    out = SetupFillTool().execute(item="ai", values={"provider": "openai", "api_key": GOOD_KEY})
    assert (out.saved, out.done, out.next["words"]) == (True, True, "Say hi to Hiro")
    fields = [getattr(r, ATTRIBUTES, {}) or {} for r in caplog.records]
    assert any(f.get("story.name") == "core.setup" for f in fields)
    assert "AI provider: saved" in [f.get("story.title") for f in fields]
    assert GOOD_KEY not in caplog.text and GOOD_KEY not in str(asdict(out))


def test_an_apps_item_is_checked_and_saved_by_the_app(running: FakeManager) -> None:
    tool = _attach(SetupFillTool(), running)
    refused = asyncio.run(tool.execute_async(item="ha", values={"token": "typo"}, app="home"))
    assert (refused.saved, refused.field, refused.fix) == (False, "token", "Home Assistant refused this token.")
    saved = asyncio.run(tool.execute_async(item="ha", values={"token": GOOD_KEY}, app="home"))
    assert (saved.source, saved.saved, saved.done) == ("home", True, True)
    assert running.asked[-1] == ("ext-home", METHOD_EXTENSION_SETUP_SAVE, {"id": "ha", "values": {"token": GOOD_KEY}})


def test_an_app_is_set_only_through_the_running_server(running: FakeManager) -> None:
    with pytest.raises(SetupError, match="isn't running"):
        SetupFillTool().execute(item="ha", values={"token": "x"}, app="home")
    with pytest.raises(SetupError, match="isn't connected"):
        asyncio.run(_attach(SetupFillTool(), running).execute_async(item="ha", values={}, app="garden"))
    with pytest.raises(SetupError, match="as text"):
        SetupFillTool().execute(item="ai", values={"api_key": 5})


# --- hiro setup ---------------------------------------------------------------------------------------------------


def test_hiro_setup_lists_then_fills_the_ai_key_asking_for_the_secret(running: FakeManager, provider: list,  # noqa: F811
                                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from hirocli.commands import setup as setup_cmd
    from hirocli.commands.app import app
    from hirocli.domain import workspace_server_client

    monkeypatch.setattr(setup_cmd, "_workspace", lambda console, workspace: ("wid", running.workspace_path))
    # No server: the core's items, here
    monkeypatch.setattr(workspace_server_client, "run_tool", lambda tool, **params: tool.execute(**params))
    asked: list[str] = []

    def answer(console: Any, f: dict[str, Any], options: list[dict[str, Any]]) -> str:
        asked.append(f["key"])  # a model: Enter, the recommended one of the options shown
        return GOOD_KEY if f["key"] == "api_key" else next(o["value"] for o in options if o["recommended"])

    monkeypatch.setattr(setup_cmd, "_ask", answer)
    listed = CliRunner().invoke(app, ["setup"], env={"COLUMNS": "200"})
    assert listed.exit_code == 0, listed.output
    assert "AI provider" in listed.output and "2 needed items left" in listed.output

    refused = CliRunner().invoke(app, ["setup", "fill", "ai", "--set", f"api_key={GOOD_KEY}"])
    assert refused.exit_code == 1 and "never typed on the command line" in refused.output

    filled = CliRunner().invoke(app, ["setup", "fill", "ai", "--set", "provider=openai"])
    assert filled.exit_code == 0, filled.output
    # The provider was given; the secret was asked for, then each model, shown with the one recommended.
    assert asked == ["api_key", "chat_model", "listen_model", "memory_model"]
    assert "AI provider: saved" in filled.output and "Say hi to Hiro" in filled.output
    assert "Hiro chats with" in filled.output and "AI Models & Profiles page" in filled.output
    assert GOOD_KEY not in filled.output
    assert "1 needed item left" in CliRunner().invoke(app, ["setup"], env={"COLUMNS": "200"}).output
