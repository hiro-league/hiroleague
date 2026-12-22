"""An app's switch (services/app_switch.py): off stops it without removing it, and it stays off through a restart until
the owner turns it on. The system's services are faked."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from hirocli import app_system
from hirocli.domain import installs
from hirocli.domain.config import Config, save_config
from hirocli.domain.extensions import (
    add_paired_extension,
    app_named,
    rekey_paired_extension,
    set_app_enabled,
    switched_off,
)
from hirocli.domain.front_door import parse_admin, render
from hirocli.domain.site_names import Site
from hirocli.runtime import sign_in_for_extensions as sign_in
from hirocli.runtime.asks_between_extensions import handle_extensions_ask
from hirocli.runtime.request_handler import RequestRefused
from hirocli.services import app_switch
from hirocli.tools import extension as extension_tools
from hirocli.tools import extension_install

INFO = {"name": "train", "offers": {"shows": [{"kind": "site", "title": "Fine tuning", "url": "http://train.hiro.local"}]}}


class System:
    """The system's services: which run, and what the core did to them."""

    def __init__(self, monkeypatch) -> None:
        self.running: dict[str, bool] = {"hiro-train": True}
        self.did: list[str] = []
        self.fails = False
        monkeypatch.setattr(app_system, "is_running", self.running.get)
        monkeypatch.setattr(app_system, "start", lambda s: self._set(s, True))
        monkeypatch.setattr(app_system, "stop", lambda s: self._set(s, False))

    def _set(self, service: str, on: bool) -> None:
        if self.fails:
            raise app_system.ServiceError("the system said no")
        self.running[service] = on
        self.did.append("start" if on else "stop")


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch) -> Path:
    save_config(tmp_path, Config(http_port=7491, admin_port=7492, extension_port=7493))
    monkeypatch.setattr(extension_install, "_resolve_path", lambda _w: tmp_path)
    monkeypatch.setattr(extension_tools, "_resolve_path", lambda _w: tmp_path)
    installs.add_install(tmp_path, key="train", kind="app", title="Fine tuning", version="0.1.0", port=8160,
                         service="hiro-train", account="hiro-train", home=str(tmp_path / "home"))
    installs.code_used(tmp_path, "train")  # running
    add_paired_extension(tmp_path, name="train", public_key="k", info=INFO)
    add_paired_extension(tmp_path, name="home", public_key="k", info={"name": "home"})  # it runs another way
    return tmp_path


def _enabled(workspace: Path) -> dict[str, bool | None]:
    return {r["name"]: r["enabled"] for r in extension_tools.ExtensionListTool().execute().extensions}


def test_off_stops_the_app_and_is_kept_and_on_starts_it(workspace: Path, monkeypatch) -> None:
    system = System(monkeypatch)
    assert _enabled(workspace) == {"train": True, "home": None}  # an app the core didn't install has no switch
    assert extension_install.ExtensionStopTool().execute(key="train").step == "stopped"
    assert system.did == ["stop"] and _enabled(workspace)["train"] is False
    assert extension_install.ExtensionStartTool().execute(key="train").step == "started"
    assert system.did == ["stop", "start"] and _enabled(workspace)["train"] is True


def test_a_service_that_refuses_leaves_the_switch_as_it_was(workspace: Path, monkeypatch) -> None:
    system = System(monkeypatch)
    system.fails = True
    refused = extension_install.ExtensionStopTool().execute(key="train")
    assert refused.refused == "failed" and refused.words == "the system said no" and _enabled(workspace)["train"] is True
    system.fails = False
    extension_install.ExtensionStopTool().execute(key="train")
    system.fails = True
    assert extension_install.ExtensionStartTool().execute(key="train").refused == "failed"
    assert _enabled(workspace)["train"] is False


def test_an_app_that_is_off_is_stopped_again_when_the_machine_started_it(workspace: Path, monkeypatch, caplog) -> None:
    system = System(monkeypatch)
    assert app_switch.keep_off(workspace) == [] and system.running["hiro-train"]  # on: left alone
    extension_install.ExtensionStopTool().execute(key="train")
    system.running["hiro-train"] = True  # the machine restarted
    assert app_switch.keep_off(workspace) == ["train"] and not system.running["hiro-train"]

    installs.set_upgrade(workspace, "train", step="checking the new version answers")
    system.running["hiro-train"] = True  # its upgrade runs it for the health check, and stops it itself
    assert app_switch.keep_off(workspace, "train") == []

    installs.end_upgrade(workspace, "train")
    system.fails = True
    with caplog.at_level(logging.WARNING):
        assert app_switch.keep_off(workspace) == []
    assert "still runs" in caplog.text


def test_pairing_again_keeps_it_off(workspace: Path, monkeypatch) -> None:
    System(monkeypatch)
    extension_install.ExtensionStopTool().execute(key="train")
    ext = app_named(workspace, "train")
    assert ext is not None and not ext.enabled
    again = rekey_paired_extension(workspace, ext.extension_id, public_key="k2", info=INFO)
    assert again is not None and not again.enabled


def test_an_app_that_is_off_is_in_no_list_to_open_and_an_ask_says_so(workspace: Path, monkeypatch) -> None:
    System(monkeypatch)
    sites = sign_in.list_sites(None, workspace)
    assert [s.title for s in sign_in.apps_to_open(sites, ["owner"])] == ["Fine tuning"]  # on, away: still there
    extension_install.ExtensionStopTool().execute(key="train")
    sites = sign_in.list_sites(None, workspace)
    assert sign_in.apps_to_open(sites, ["owner"]) == []
    assert [s.extension for s in sites] == ["train"]  # its site is still known (a link to it, signing out)

    async def asker(_ctx) -> str:
        return "home"

    monkeypatch.setattr("hirocli.runtime.asks_between_extensions._caller_name", asker)
    ctx = SimpleNamespace(server_ctx=SimpleNamespace(workspace_path=workspace, extension_manager=None), caller=None)
    with pytest.raises(RequestRefused) as refused:
        asyncio.run(handle_extensions_ask({"to": "train", "method": "train.x"}, ctx))
    assert refused.value.code == "not_connected" and refused.value.message == "train is switched off in HiroLeague."


def test_an_app_the_core_didnt_install_is_never_off(workspace: Path) -> None:
    # An environment's copy of the data holds every row as switched off (data.toml), and nothing there could turn it on
    home = app_named(workspace, "home")
    assert home is not None and set_app_enabled(workspace, home.extension_id, False)
    assert switched_off(workspace) == {} and _enabled(workspace)["home"] is None


def test_its_name_answers_with_a_page_that_says_it_is_off() -> None:
    site = Site("train.hiro.local", "ext-train", "127.0.0.1:8160", switched_off="Tune <b> {env.SECRET}")
    config = json.loads(render([site], parse_admin("unix//run/x.sock")))
    route = config["apps"]["http"]["servers"]["http"]["routes"][0]
    [answer] = route["handle"]
    assert route["match"] == [{"host": ["train.hiro.local"]}] and answer["status_code"] == 503
    assert "http://hiro.local/extensions" in answer["body"]
    # The title is the app's own words: no HTML of its own, and nothing Caddy would fill in
    assert "Tune &lt;b&gt; &#123;env.SECRET&#125; is off" in answer["body"] and "{" not in answer["body"]
