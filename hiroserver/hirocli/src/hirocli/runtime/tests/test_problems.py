"""What the admin's bar and its Needs attention card show (runtime/problems.py)."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_channel_sdk.constants import FOR_PERSON
from hiro_channel_sdk.extension import ExtensionRequestError
from hiro_commons.timestamps import utc_iso, utc_now

from hirocli.domain.config import ChannelLink
from hirocli.runtime import problems
from hirocli.runtime.part_health import PartHealth
from hirocli.runtime.problems import HEALTH_METHOD, attention, critical, of_hiro
from hirocli.services.ai_ask.limit_warning import LimitWarning

pytestmark = pytest.mark.asyncio

AGO = utc_iso(utc_now() - timedelta(hours=2))


class _Manager:
    """The apps connected now: NetHiro, answering with a board or an error."""

    def __init__(self, answer: Any) -> None:
        self.answer = answer
        self.asked: list[dict[str, Any]] = []

    def snapshot(self) -> dict[str, Any]:
        return {"e-net": {"name": "net", "info": {"offers": {"knows": [{"method": HEALTH_METHOD}]}}}}

    async def request(self, _extension_id: str, _method: str, params: dict[str, Any], *, timeout: float) -> Any:
        self.asked.append(params)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def _item(n: int, state: str, kind: str = "ping", since: str = AGO) -> dict[str, Any]:
    return {"id": n, "kind": kind, "name": f"Thing {n}", "state": state, "since": since, "reason": "no answer"}


def _row(name: str, **over: Any) -> dict[str, Any]:
    return {"extension_id": f"e-{name}", "name": name, "label": name.title(), "kind": "app", "enabled": None,
            "last_seen": AGO, **over}


def _ctx(tmp_path: Path, manager: Any = None, links: dict[str, ChannelLink] | None = None) -> Any:
    down = links or {}
    return SimpleNamespace(workspace_path=tmp_path, part_health=PartHealth(tmp_path), extension_manager=manager,
                           channel_links=SimpleNamespace(down=down.get, all_down=lambda: down))


async def test_whatsapp_down_is_critical_and_never_said_twice(tmp_path: Path) -> None:
    link = ChannelLink(seen_at=AGO, down_since=AGO, why="Update Hiro.")
    ctx = _ctx(tmp_path, _Manager({"board": {"items": [_item(1, "down", kind="whatsapp")]}}), {"whatsapp": link})
    [problem] = await critical(ctx)
    assert (problem.title, problem.fix, problem.since) == ("WhatsApp is down", "Update Hiro.", AGO)
    assert problem.path == "/extensions?settings=whatsapp"
    assert await attention(ctx, [_row("net")], "p1") == []


async def test_nothing_wrong_shows_nothing(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path, _Manager({"board": {"items": [_item(1, "up"), _item(2, "off"), _item(3, "unknown")]}}))
    ctx.part_health.running("whatsapp")
    assert await critical(ctx) == [] and await attention(ctx, [_row("net")], "p1") == []


async def test_a_program_that_keeps_stopping_is_critical_too(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)
    ctx.part_health.down("whatsapp", restarts=6, allowed=5, wait_s=60, reason="it keeps stopping, tried every 60 s")
    ctx.part_health.stopped("site names", reason="it ended with an error")
    assert [p.title for p in await critical(ctx)] == ["WhatsApp is down"]
    assert [p.id for p in await attention(ctx, [], "p1")] == ["part:site names"]


async def test_the_card_puts_what_is_down_first_and_asks_for_the_person(tmp_path: Path) -> None:
    later = utc_iso(utc_now() - timedelta(hours=1))
    manager = _Manager({"board": {"items": [_item(1, "attention", since=later), _item(2, "down")]}})
    rows = [_row("net", label="Network"), _row("study"), _row("eval", enabled=False), _row("new", last_seen=None),
            _row("home", last_seen=utc_iso(utc_now())), _row("whatsapp", kind="channel")]
    found = await attention(_ctx(tmp_path, manager), rows, "p1")
    assert [p.title for p in found] == ["Thing 2 is down", "Thing 1 needs attention", "Study is not connected"]
    assert (found[0].source, found[0].app, found[0].fix) == ("Network", "net", "no answer")
    assert manager.asked[0][FOR_PERSON] == "p1"


async def test_a_health_app_that_does_not_answer_is_said(
        tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(problems, "_silent", set())
    caplog.set_level("INFO", logger="PROBLEMS")
    for answer in (ExtensionRequestError("timeout", "no answer in 6 s"), {"board": {}}):
        [problem] = await attention(_ctx(tmp_path, _Manager(answer)), [_row("net", label="Network")], "p1")
        assert problem.title == "Network did not say how the house is"
    # The page asks every minute: the log says it when it starts, and when it ends
    assert caplog.text.count("Problems: Network didn't say how the house is") == 1
    assert await attention(_ctx(tmp_path, _Manager({"board": {"items": []}})), [_row("net", label="Network")], "p1") == []
    assert "Problems: Network says how the house is again" in caplog.text


async def test_someone_without_the_right_there_sees_nothing_of_it(tmp_path: Path) -> None:
    manager = _Manager(ExtensionRequestError("not_allowed", "ask the owner"))
    assert await attention(_ctx(tmp_path, manager), [_row("net")], "p1") == []


@pytest.mark.parametrize("used_up, goes_on_with, bar", [(False, "", False), (False, "Neon", False),
                                                        (True, "Neon", False), (True, "", True)])
async def test_the_chats_daily_limit_is_a_warning_until_it_stops_hiro(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, used_up: bool, goes_on_with: str, bar: bool) -> None:
    from hirocli.runtime import preferences_runtime

    chat = LimitWarning("hiro-chat", "Hiro's chat", 4.1, 5.0, used_up, goes_on_with, "key", utc_now())
    prefs = SimpleNamespace(llm=SimpleNamespace(chat_profile="hiro-chat"))
    monkeypatch.setattr(problems, "warnings_now", lambda _path: [chat])
    monkeypatch.setattr(preferences_runtime, "preferences_runtime_for", lambda _path: SimpleNamespace(current=prefs))
    ctx = _ctx(tmp_path)
    on_the_bar, on_the_card = await critical(ctx), await attention(ctx, [], "p1")
    [shown] = on_the_bar if bar else on_the_card
    assert len(on_the_bar) + len(on_the_card) == 1
    assert shown.tone == ("error" if bar else "warn") and shown.path == "/catalog?tab=profiles"
    assert shown.title == chat.title and shown.fix == f"$4.10 of $5 used today. {chat.then}"


async def test_a_chat_page_says_what_is_wrong_with_hiro_never_the_apps_or_the_house(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from hirocli.runtime import preferences_runtime

    used_up = LimitWarning("hiro-chat", "Hiro's chat", 5.1, 5.0, True, "", "key", utc_now())
    close = LimitWarning("hiro-background", "Background", 1.7, 2.0, False, "", "key2", utc_now())
    prefs = SimpleNamespace(llm=SimpleNamespace(chat_profile="hiro-chat"))
    monkeypatch.setattr(problems, "warnings_now", lambda _path: [close, used_up])
    monkeypatch.setattr(preferences_runtime, "preferences_runtime_for", lambda _path: SimpleNamespace(current=prefs))
    manager = _Manager({"board": {"items": [_item(1, "down")]}})
    ctx = _ctx(tmp_path, manager, {"whatsapp": ChannelLink(seen_at=AGO, down_since=AGO, why="Update Hiro.")})
    ctx.part_health.stopped("site names", reason="it ended with an error")
    waiting = ["part:site names", "limit:hiro-background"]
    assert [p.id for p in await of_hiro(ctx, with_critical=False)] == waiting
    assert [p.id for p in await of_hiro(ctx, with_critical=True)] == ["part:whatsapp", "limit:hiro-chat", *waiting]
    assert manager.asked == []  # a chat page asks no app


async def test_limits_that_cant_be_read_hide_no_other_problem(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    def broken(_path: Path) -> Any:
        raise OSError("disk gone")

    monkeypatch.setattr(problems, "warnings_now", broken)
    ctx = _ctx(tmp_path, links={"whatsapp": ChannelLink(seen_at=AGO, down_since=AGO, why="Update Hiro.")})
    assert [p.title for p in await critical(ctx)] == ["WhatsApp is down"]
    assert any("daily limits couldn't be read" in r.getMessage() for r in caplog.records)
