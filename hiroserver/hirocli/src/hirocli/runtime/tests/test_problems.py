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
from hirocli.runtime.problems import HEALTH_METHOD, attention, critical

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
    return SimpleNamespace(part_health=PartHealth(tmp_path), extension_manager=manager,
                           channel_links=SimpleNamespace(down=down.get, all_down=lambda: down))


async def test_whatsapp_down_is_critical_and_never_said_twice(tmp_path: Path) -> None:
    link = ChannelLink(seen_at=AGO, down_since=AGO, why="Update Hiro.")
    ctx = _ctx(tmp_path, _Manager({"board": {"items": [_item(1, "down", kind="whatsapp")]}}), {"whatsapp": link})
    [problem] = critical(ctx)
    assert (problem.title, problem.fix, problem.since) == ("WhatsApp is down", "Update Hiro.", AGO)
    assert problem.path == "/extensions?settings=whatsapp"
    assert await attention(ctx, [_row("net")], "p1") == []


async def test_nothing_wrong_shows_nothing(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path, _Manager({"board": {"items": [_item(1, "up"), _item(2, "off"), _item(3, "unknown")]}}))
    ctx.part_health.running("whatsapp")
    assert critical(ctx) == [] and await attention(ctx, [_row("net")], "p1") == []


async def test_a_program_that_keeps_stopping_is_critical_too(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)
    ctx.part_health.down("whatsapp", restarts=6, allowed=5, wait_s=60, reason="it keeps stopping, tried every 60 s")
    ctx.part_health.stopped("site names", reason="it ended with an error")
    assert [p.title for p in critical(ctx)] == ["WhatsApp is down"]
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
