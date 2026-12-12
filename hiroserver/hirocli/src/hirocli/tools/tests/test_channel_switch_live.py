"""A channel switched on or off takes effect at once in the running core, from the CLI (the control port) as from the
admin: the tool saves the switch, then starts or stops the plugin (a fix: the CLI's switch waited for a restart)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from hirocli.domain.channel_config import ChannelConfig, load_channel_config, save_channel_config
from hirocli.tools import channel as channel_tools
from hirocli.tools.channel import ChannelDisableTool, ChannelEnableTool
from hirocli.tools.registry import RuntimeContext, ToolExecutionError, ToolRegistry


@pytest.fixture(autouse=True)
def _owner_at_this_machine():
    """These calls stand for the control port and the hiro command, which name the owner at this machine (Ground B
    phase 11: a call that names nobody is refused)."""
    from hirocli.domain.callers import OWNER_AT_THIS_MACHINE, acting

    with acting(OWNER_AT_THIS_MACHINE):
        yield


class _Manager:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.starts: bool | Exception = True  # what activate does: starts, couldn't start, or raises
        self.stops: Exception | None = None

    async def activate(self, name: str) -> bool:
        self.calls.append(("activate", name))
        if isinstance(self.starts, Exception):
            raise self.starts
        return self.starts

    async def deactivate(self, name: str) -> None:
        self.calls.append(("deactivate", name))
        if self.stops is not None:
            raise self.stops


@pytest.fixture
def core(tmp_path, monkeypatch):
    monkeypatch.setattr(channel_tools, "_resolve_path", lambda _ws: tmp_path)
    manager = _Manager()
    server = SimpleNamespace(extension_manager=manager, channel_status={})
    registry = ToolRegistry(runtime=RuntimeContext(comm_manager=SimpleNamespace(ctx=server), loop=None))
    registry.register_all([ChannelEnableTool(), ChannelDisableTool()])
    return SimpleNamespace(path=tmp_path, manager=manager, server=server, registry=registry)


def test_enabling_through_the_core_saves_it_and_starts_the_plugin(core) -> None:
    save_channel_config(core.path, ChannelConfig(name="telegram", enabled=False))
    asyncio.run(core.registry.invoke_async("channel_enable", {"channel_name": "telegram"}))
    assert load_channel_config(core.path, "telegram").enabled is True
    assert core.manager.calls == [("activate", "telegram")]


def test_disabling_through_the_core_saves_it_and_stops_the_plugin(core) -> None:
    save_channel_config(core.path, ChannelConfig(name="telegram", enabled=True))
    asyncio.run(core.registry.invoke_async("channel_disable", {"channel_name": "telegram"}))
    assert load_channel_config(core.path, "telegram").enabled is False
    assert core.manager.calls == [("deactivate", "telegram")]
    assert core.server.channel_status["telegram"]["state"] == "disabled"


def test_with_no_core_the_switch_is_only_saved(tmp_path, monkeypatch) -> None:
    # The command's own process (the core stopped): it starts with the core
    monkeypatch.setattr(channel_tools, "_resolve_path", lambda _ws: tmp_path)
    save_channel_config(tmp_path, ChannelConfig(name="telegram", enabled=False))
    assert ChannelEnableTool().execute("telegram").enabled is True
    assert load_channel_config(tmp_path, "telegram").enabled is True


def _refusal(core, tool: str) -> str:
    """The tool's refusal, as the control port answers it: a ValueError's words (an expected "no")."""
    with pytest.raises(ToolExecutionError) as raised:
        asyncio.run(core.registry.invoke_async(tool, {"channel_name": "telegram"}))
    assert isinstance(raised.value.cause, ValueError)
    return str(raised.value.cause)


@pytest.mark.parametrize("starts, reason", [(False, "its program didn't start"),
                                            (ValueError("Channel 'telegram' is not configured."), "not configured")])
def test_a_plugin_that_doesnt_start_leaves_its_switch_off_in_words(core, caplog, starts, reason) -> None:
    # A fix: the switch was saved on though the plugin never started
    save_channel_config(core.path, ChannelConfig(name="telegram", enabled=False))
    core.manager.starts = starts
    caplog.set_level("WARNING", logger="CHANNELS")
    words = _refusal(core, "channel_enable")
    assert words.startswith("telegram couldn't start: ") and reason in words and words.endswith("it stays off.")
    assert load_channel_config(core.path, "telegram").enabled is False
    assert core.manager.calls == [("activate", "telegram"), ("deactivate", "telegram")]  # no try again left
    if isinstance(starts, Exception):
        [line] = [r for r in caplog.records if "couldn't start" in r.getMessage()]
        assert line.levelname == "WARNING"


def test_a_bug_while_starting_answers_without_its_text(core, caplog) -> None:
    save_channel_config(core.path, ChannelConfig(name="telegram", enabled=False))
    core.manager.starts = RuntimeError("secret detail")
    caplog.set_level("ERROR", logger="CHANNELS")
    words = _refusal(core, "channel_enable")
    assert "something went wrong" in words and "secret detail" not in words
    assert load_channel_config(core.path, "telegram").enabled is False
    assert [r.levelname for r in caplog.records if "couldn't start" in r.getMessage()] == ["ERROR"]


def test_a_plugin_that_wont_stop_is_said_in_words(core) -> None:
    save_channel_config(core.path, ChannelConfig(name="telegram", enabled=True))
    core.manager.stops = OSError("access denied")
    assert "switched off, but its program couldn't be stopped" in _refusal(core, "channel_disable")
    assert load_channel_config(core.path, "telegram").enabled is False
