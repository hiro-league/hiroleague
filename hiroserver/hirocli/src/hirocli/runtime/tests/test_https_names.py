"""Https on the names the core serves (runtime/site_names.py, tools/https.py): what the front door is given for on, off
and removed, what a refusal does, and the story it tells."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_commons.logging_foundation import line

from hirocli.domain.front_door import parse_admin
from hirocli.domain.https_certificates import HttpsCertificates
from hirocli.domain.site_names import add_other_site
from hirocli.runtime import front_door, site_names
from hirocli.runtime.front_door import NO_HTTPS_RULE, FrontDoor
from hirocli.runtime.tests.fake_caddy import FakeCaddy, goes_to, routes
from hirocli.runtime.tests.test_site_names import _names
from hirocli.tools.https import HttpsCertificateTool, HttpsError, HttpsRemoveTool, HttpsSetTool, HttpsStatusTool

PORT_TAKEN = "loading new config: http app module: start: listening on :443: listen tcp :443: bind: address already in use"


@pytest.fixture
def caddy():
    fake = FakeCaddy()
    yield fake
    fake.close()


@pytest.fixture(autouse=True)
def _no_lookup_on_the_network(monkeypatch: pytest.MonkeyPatch) -> None:
    async def nobody(name: str, own: set[str]) -> str:
        return ""

    monkeypatch.setattr("hirocli.runtime.site_names.another_device", nobody)


class _Stories(logging.Handler):
    """The titles the https story was told with, first to last."""

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.titles: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        told = getattr(record, line.ATTRIBUTES, None) or {}
        if told.get("story.name") == "core.https" and told.get("story.title"):
            self.titles.append(str(told["story.title"]))


@pytest.fixture
def told():
    handler = _Stories()
    root = logging.getLogger()
    before = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    yield handler.titles
    root.removeHandler(handler)
    root.setLevel(before)


def _http_of(caddy: FakeCaddy) -> dict[str, Any]:
    return caddy.servers["http"]


def test_on_off_on_and_removed_and_http_never_changes(tmp_path: Path, caddy, told) -> None:
    async def go() -> None:
        names = _names(tmp_path, caddy)
        await names.claim("ext-home", "home.hiro.local", 8100)
        add_other_site(tmp_path, "192.168.1.10", "8100", ["/tv"], set())
        add_other_site(tmp_path, "frigate.local", "", [], set())
        await names._apply()
        by_http = _http_of(caddy)
        assert list(caddy.servers) == ["http"]
        nothing = await names.https_now()
        assert (nothing.on, nothing.expires, nothing.fingerprint, nothing.problem) == (False, None, None, "")
        assert await names.device_certificate() is None

        on = await names.set_https(True)
        assert (on.on, on.address, on.problem) == (True, "https://hiro.local", "")
        assert on.expires and on.fingerprint and await names.device_certificate()
        https = caddy.servers["https"]
        assert https["listen"] == [":443"] and https["protocols"] == ["h1", "h2"]
        assert https["tls_connection_policies"] == [{}] and https["automatic_https"] == {"disable": True}
        # Every name the front door serves, but not the machine's address, nor a name only announced
        assert list(routes(https)) == ["gate.hiro.local", "hiro.local", "home.hiro.local", ""]
        assert goes_to(https, "home.hiro.local") == "127.0.0.1:8100" == goes_to(by_http, "home.hiro.local")
        loaded = json.loads(caddy.loads[-1][1])["apps"]["tls"]["certificates"]["load_pem"]
        assert len(loaded) == 3 and all("PRIVATE KEY" in c["key"] for c in loaded)
        assert (tmp_path / "https" / "signing.pem").read_text().split("-----BEGIN PRIVATE KEY-----")[1] \
            not in caddy.loads[-1][1]
        assert "Strict-Transport-Security" not in caddy.loads[-1][1]
        assert _http_of(caddy) == by_http

        # An app added later opens at https with nothing to do
        await names.claim("ext-net", "net.hiro.local", 8130)
        assert "net.hiro.local" in routes(caddy.servers["https"])
        assert (await names.https_now()).fingerprint == on.fingerprint
        by_http = _http_of(caddy)

        off = await names.set_https(False)
        assert (off.on, off.fingerprint, off.problem) == (False, on.fingerprint, "")
        assert await names.device_certificate() is None  # nothing to set up while it is off
        (to_http,) = caddy.servers["https"]["routes"]
        assert to_http["handle"] == [{"handler": "static_response", "status_code": 307, "headers": {
            "Location": ["http://{http.request.host}{http.request.uri}"]}}]
        assert _http_of(caddy) == by_http

        again = await names.set_https(True)
        assert again.on and again.fingerprint == on.fingerprint  # the devices stay set up

        gone = await names.remove_https()
        assert (gone.on, gone.expires, gone.problem) == (False, None, "")
        assert list(caddy.servers) == ["http"] and _http_of(caddy) == by_http
        assert "tls" not in json.loads(caddy.loads[-1][1])["apps"]
        assert not (tmp_path / "https").exists()

    asyncio.run(go())
    assert [t for t in told if not t.startswith(("Turning", "Removing"))] == [
        "Https on for hiro.local", "Https off", "Https on for hiro.local", "Certificate removed"]


def test_https_refused_stays_off_says_why_and_leaves_nothing(tmp_path: Path, caddy, told) -> None:
    caddy.refuse_https = PORT_TAKEN

    async def go() -> None:
        names = _names(tmp_path, caddy)
        await names._apply()
        refused = await names.set_https(True)
        assert refused.on is False and refused.expires is None
        assert "Another program" in refused.problem and "443" in refused.problem
        assert not (tmp_path / "https").exists()  # no device has it: the next time makes a new one
        assert (await names.https_now()).problem == ""  # not on: nothing is wrong
        assert (await names.claim("ext-home", "home.hiro.local", 8100))["proxied"] is True  # http goes on

    asyncio.run(go())
    assert "Https not turned on: port 443 is in use" in told


def test_https_refused_later_goes_on_by_http_alone_and_is_tried_again(tmp_path: Path, caddy, caplog, monkeypatch) -> None:
    caplog.set_level(logging.INFO)

    async def go() -> None:
        names = _names(tmp_path, caddy)
        await names.set_https(True)
        assert names._https_due() is False
        caddy.refuse_https = PORT_TAKEN
        answer = await names.claim("ext-home", "home.hiro.local", 8100)
        assert answer["proxied"] is True and answer["note"] == ""  # the app's name works, by http
        assert list(caddy.servers) == ["http"] and "home.hiro.local" in routes(_http_of(caddy))
        now = await names.https_now()
        assert now.on is True and "Another program" in now.problem
        await names._apply()  # refused again: said once

        monkeypatch.setattr(site_names, "HTTPS_RETRY_S", 0.0)
        assert names._https_due() is True
        caddy.refuse_https = ""
        await names._retry()
        assert "home.hiro.local" in routes(caddy.servers["https"]) and (await names.https_now()).problem == ""

        # Off works though its port is taken: nothing answers there either way
        caddy.refuse_https = PORT_TAKEN
        await names.claim("ext-net", "net.hiro.local", 8130)
        off = await names.set_https(False)
        assert off.on is False and off.fingerprint

    asyncio.run(go())
    said = [(r.levelno, r.getMessage()) for r in caplog.records if r.name.endswith("SITE_NAMES")]
    assert (logging.INFO, "✅ Https — answering again") in said
    assert sum(1 for level, m in said if level == logging.WARNING and "Https — not answering" in m) == 2


def test_a_front_door_that_doesnt_take_a_removal_or_off_changes_nothing(tmp_path: Path, caddy) -> None:
    async def go() -> None:
        names = _names(tmp_path, caddy)
        on = await names.set_https(True)
        caddy.refuse = "no"
        kept = await names.remove_https()
        assert kept.on and kept.fingerprint == on.fingerprint and "refused" in kept.problem
        still = await names.set_https(False)
        assert still.on and "refused" in still.problem
        caddy.refuse = ""
        assert (await names.remove_https()).expires is None

    asyncio.run(go())


def test_a_state_that_cant_be_saved_puts_the_front_door_back(tmp_path: Path, caddy, monkeypatch) -> None:
    def full(_path: Path, *_args: Any, **_kw: Any) -> None:
        raise OSError("disk full")

    async def go() -> None:
        names = _names(tmp_path, caddy)
        await names._apply()
        save = HttpsCertificates.set_on

        def broken(self: HttpsCertificates, on: bool) -> None:
            monkeypatch.setattr("hirocli.domain.https_certificates.files.write_text", full)
            try:
                save(self, on)
            finally:
                monkeypatch.undo()

        monkeypatch.setattr(HttpsCertificates, "set_on", broken)
        answer = await names.set_https(True)
        assert answer.on is False and "couldn't be saved" in answer.problem
        assert list(caddy.servers) == ["http"] and not (tmp_path / "https").exists()

    asyncio.run(go())


def test_a_machine_that_cant_serve_https_says_what_to_do(tmp_path: Path, caddy) -> None:
    async def go() -> None:
        none = await _names(tmp_path, None).set_https(True)
        assert none.on is False and "hiro service install" in none.problem
        closed = _names(tmp_path, caddy)
        closed._door = FrontDoor(parse_admin(caddy.address), https_note=NO_HTTPS_RULE)
        answer = await closed.set_https(True)
        assert answer.on is False and answer.problem == NO_HTTPS_RULE and not caddy.loads

    asyncio.run(go())


def test_windows_needs_the_installs_rule_and_the_others_dont(monkeypatch) -> None:
    monkeypatch.setenv("HIRO_FRONT_DOOR", "unix/C:/ProgramData/HiroLeague/caddy/run/admin.sock")
    for name in ("HIRO_FRONT_DOOR_LISTEN", "HIRO_FRONT_DOOR_HTTPS", "HIRO_FRONT_DOOR_HTTPS_PORT"):
        monkeypatch.delenv(name, raising=False)

    def note(system: str) -> str:
        monkeypatch.setattr(front_door.sys, "platform", system)
        door, _ = front_door.from_environment()
        assert door is not None and door.https_port == 443
        return door.https_note

    assert note("linux") == note("darwin") == "" and note("win32") == NO_HTTPS_RULE
    monkeypatch.setenv("HIRO_FRONT_DOOR_HTTPS", "1")
    assert note("win32") == ""


def test_caddys_words_never_carry_a_key(tmp_path: Path, caddy) -> None:
    caddy.refuse_https = "bad value: -----BEGIN PRIVATE KEY----- abc"

    async def go() -> None:
        answer = await _names(tmp_path, caddy).set_https(True)
        assert answer.on is False and answer.problem and "PRIVATE KEY" not in answer.problem

    asyncio.run(go())


def test_the_tools_ask_the_running_core_and_wait_for_its_answer(tmp_path: Path, caddy) -> None:
    async def go() -> None:
        server = SimpleNamespace(site_names=_names(tmp_path, caddy))
        runtime = SimpleNamespace(comm_manager=SimpleNamespace(ctx=server))

        def tool(cls: Any) -> Any:
            made = cls()
            made.attach_runtime(runtime)
            return made

        assert (await tool(HttpsCertificateTool).execute_async()).certificate is None
        assert (await tool(HttpsSetTool).execute_async(on=True)).on is True
        assert (await tool(HttpsStatusTool).execute_async()).on is True
        assert (await tool(HttpsCertificateTool).execute_async()).certificate
        assert (await tool(HttpsRemoveTool).execute_async()).expires is None
        server.site_names = None
        with pytest.raises(HttpsError, match="still starting"):
            await tool(HttpsStatusTool).execute_async()

    asyncio.run(go())
    with pytest.raises(HttpsError, match="isn't running"):
        HttpsSetTool().execute(on=True)
