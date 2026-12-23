"""End to end: the core's ExtensionManager and the SDK's ExtensionClient.

Runs the real extension socket on a free local port with a temporary workspace,
and the real client against it: pairing with a code, both Phase 3 test calls,
a devices-only method refused, a wrong code, removal, and signing in again.
"""

from __future__ import annotations

import asyncio
import logging
import socket
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from hiro_channel_sdk import extension as extension_sdk
from hiro_channel_sdk.constants import METHOD_EXTENSION_PICTURE
from hiro_channel_sdk.extension import (
    STATUS_CONNECTED,
    STATUS_NOT_PAIRED,
    ExtensionClient,
    ExtensionCredentials,
    ExtensionInfo,
    ExtensionRequestError,
)
from hiro_channel_sdk.pictures import AppPicture
from hirocli.domain import app_pictures
from hirocli.domain.config import Config
from hirocli.domain.extensions import (
    list_paired_extensions,
    load_extension_pairing,
    remove_paired_extension,
    start_extension_pairing,
)
from hirocli.runtime.extension_manager import ExtensionManager
from hirocli.runtime.request_handler import ALL_CALLERS, DEVICES_ONLY, RequestHandler
from hirocli.runtime.request_methods import handle_core_info
from hirocli.runtime.tests.links import links_of


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def _secret_history(params: dict[str, Any], ctx: Any) -> dict[str, Any]:
    return {"history": "only for the app"}


def _core(workspace: Path, port: int, core_name: str = "hiro") -> tuple[ExtensionManager, SimpleNamespace]:
    ctx = SimpleNamespace(
        workspace_path=workspace,
        workspace_name="test",
        config=Config(extension_host="127.0.0.1", extension_port=port, core_name=core_name),
        channel_links=links_of(workspace),
        stop_event=asyncio.Event(),
    )
    handler = RequestHandler(ctx)  # type: ignore[arg-type]
    handler.register("core.info", handle_core_info, callers=ALL_CALLERS)
    handler.register("messages.history", _secret_history, callers=DEVICES_ONLY)
    return ExtensionManager(ctx, handler), ctx  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def _short_reconnect_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """A client that failed a few tries waits 1, 2, 4, 8, 16 s between them: under the full check, where every core
    runs a test at once, it slept through the whole wait below (seen twice, December 5, 2026). Its tries stay a second
    apart here, so a client that can connect does so within the wait."""
    monkeypatch.setattr(extension_sdk, "RECONNECT_BACKOFF_MAX", 1.0)


# Long enough for the full check's load; a condition met returns at once, so a passing test is no slower and a broken
# one still fails
async def _wait_for(predicate: Any, timeout: float = 30.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not reached in time")
        await asyncio.sleep(0.02)


# The core's socket stops only once each app's handler has returned, and a handler first records when its app was last
# seen in workspace.db, in a thread: a few ms on the PC, past 5 s on the lab's loaded Windows 10 VM (December 9, 2026),
# where the same suite ran tests up to 60 times slower. A stop that ends returns at once, so a passing test is no
# slower, and a stop that never ends still fails.
STOP_WAIT_S = 30.0


def _client(port: int, folder: Path) -> ExtensionClient:
    return ExtensionClient(
        f"ws://127.0.0.1:{port}",
        ExtensionInfo(name="home", version="9.9.9"),
        ExtensionCredentials(folder),
    )


def test_pair_call_both_ways_remove_and_sign_in_again(tmp_path: Path) -> None:
    async def scenario() -> None:
        workspace = tmp_path / "ws"
        port = _free_port()
        manager, ctx = _core(workspace, port)
        server = asyncio.create_task(manager.run())
        await _wait_for(lambda: manager.listen_state()["listening"])

        client = _client(port, tmp_path / "home")
        runner = asyncio.create_task(client.run())
        await _wait_for(lambda: client.status == STATUS_NOT_PAIRED)

        # A wrong code is refused and the client waits for a new one.
        start_extension_pairing(workspace, code_length=6, ttl_seconds=60)
        client.pair("000000x")
        await _wait_for(lambda: client.status == STATUS_NOT_PAIRED and "error" in client.status_detail)

        session = start_extension_pairing(workspace, code_length=6, ttl_seconds=60)
        client.pair(session.code)
        await _wait_for(lambda: client.status == STATUS_CONNECTED)
        [paired] = list_paired_extensions(workspace)
        assert paired.name == "home"
        assert client.status_detail["core"]["name"] == "HiroLeague"
        assert client.status_detail["core"]["domain"] == "hiro.local"  # the default core's

        # Test call 1: the extension asks the core.
        core = await client.request("core.info")
        assert core["name"] == "HiroLeague" and core["workspace"] == "test"
        # A devices-only method looks unknown to an extension.
        with pytest.raises(ExtensionRequestError) as err:
            await client.request("messages.history")
        assert err.value.code == "method_not_found"

        # Test call 2: the core asks the extension.
        info = await manager.request(paired.extension_id, "extension.info")
        # The whole self-description, uses included (Phase 7a's Uses page Refresh reads it).
        assert {k: info[k] for k in ("name", "version", "description", "uses")} == {
            "name": "home",
            "version": "9.9.9",
            "description": "",
            "uses": [],
        }

        # Restart of the extension: it signs in again with its key, no code.
        await client.stop()
        await runner
        client = _client(port, tmp_path / "home")
        runner = asyncio.create_task(client.run())
        await _wait_for(lambda: client.status == STATUS_CONNECTED)
        assert len(list_paired_extensions(workspace)) == 1

        # Removed in the admin: disconnected and refused; it waits for a new code.
        assert remove_paired_extension(workspace, paired.extension_id)
        await manager.disconnect(paired.extension_id)
        await _wait_for(lambda: client.status == STATUS_NOT_PAIRED)
        assert manager.snapshot() == {}

        await client.stop()
        await runner
        ctx.stop_event.set()
        await asyncio.wait_for(server, STOP_WAIT_S)

    asyncio.run(scenario())


def test_an_app_that_connects_with_a_picture_has_it_kept(tmp_path: Path) -> None:
    """Over the real socket: the core asks for it while the app's connection is just starting."""
    picture = AppPicture.of(b"\x89PNG\r\n\x1a\n" + b"home" * 10_000)

    async def give(_params: dict[str, Any]) -> dict[str, Any]:
        return picture.wire()

    async def scenario() -> None:
        workspace, port = tmp_path / "ws", _free_port()
        manager, ctx = _core(workspace, port)
        server = asyncio.create_task(manager.run())
        await _wait_for(lambda: manager.listen_state()["listening"])
        client = _client(port, tmp_path / "home")
        client.update_info(ExtensionInfo(name="home", version="9.9.9", picture=picture.hash))
        client.register_request(METHOD_EXTENSION_PICTURE, give)
        runner = asyncio.create_task(client.run())
        client.pair(start_extension_pairing(workspace, code_length=6, ttl_seconds=60).code)
        await _wait_for(lambda: list(app_pictures.hashes(workspace).values()) == [picture.hash])
        await client.stop()
        await runner
        ctx.stop_event.set()
        await asyncio.wait_for(server, STOP_WAIT_S)

    asyncio.run(scenario())


def test_a_second_app_with_a_taken_name_is_refused_and_the_code_stays(tmp_path: Path, caplog) -> None:
    """Installing apps, phase 2: one name is one app (a second ``home`` would take HomeHiro's rights, picks and asks).
    The refusal says why in the app, the core logs it, and the code still pairs the app it was made for."""
    caplog.set_level(logging.WARNING)

    async def scenario() -> None:
        workspace = tmp_path / "ws"
        port = _free_port()
        manager, ctx = _core(workspace, port)
        server = asyncio.create_task(manager.run())
        await _wait_for(lambda: manager.listen_state()["listening"])

        home = _client(port, tmp_path / "home")
        runner = asyncio.create_task(home.run())
        home.pair(start_extension_pairing(workspace, code_length=6, ttl_seconds=60).code)
        await _wait_for(lambda: home.status == STATUS_CONNECTED)

        # A second "home" with a good code: refused, in words; its code dropped, nothing stored.
        session = start_extension_pairing(workspace, code_length=6, ttl_seconds=60)
        second = _client(port, tmp_path / "second")
        second_runner = asyncio.create_task(second.run())
        second.pair(session.code)
        await _wait_for(lambda: second.status == STATUS_NOT_PAIRED and "error" in second.status_detail)
        assert "already paired as “home”" in second.status_detail["error"]
        assert [e.name for e in list_paired_extensions(workspace)] == ["home"]
        assert home.status == STATUS_CONNECTED

        # The code wasn't burned: the app it was made for still pairs with it.
        net = ExtensionClient(f"ws://127.0.0.1:{port}", ExtensionInfo(name="net"), ExtensionCredentials(tmp_path / "net"))
        net_runner = asyncio.create_task(net.run())
        net.pair(session.code)
        await _wait_for(lambda: net.status == STATUS_CONNECTED)

        # The core's own name is no app's.
        start_extension_pairing(workspace, code_length=6, ttl_seconds=60)
        core = ExtensionClient(f"ws://127.0.0.1:{port}", ExtensionInfo(name="hiroleague"),
                               ExtensionCredentials(tmp_path / "core"))
        core_runner = asyncio.create_task(core.run())
        core.pair(load_extension_pairing(workspace).code)
        await _wait_for(lambda: core.status == STATUS_NOT_PAIRED and "error" in core.status_detail)
        assert "HiroLeague's own name" in core.status_detail["error"]

        for client, task in ((home, runner), (second, second_runner), (net, net_runner), (core, core_runner)):
            await client.stop()
            await task
        ctx.stop_event.set()
        await asyncio.wait_for(server, STOP_WAIT_S)

    asyncio.run(scenario())
    refused = [r for r in caplog.records if "Extension refused" in r.getMessage() and "name_taken" in r.getMessage()]
    assert len(refused) == 2 and all(r.levelno == logging.WARNING for r in refused)


def test_a_paired_apps_name_is_fixed_at_pairing(tmp_path: Path) -> None:
    async def scenario() -> None:
        workspace = tmp_path / "ws"
        port = _free_port()
        manager, ctx = _core(workspace, port)
        server = asyncio.create_task(manager.run())
        await _wait_for(lambda: manager.listen_state()["listening"])
        clients = []
        for name in ("home", "net"):
            client = ExtensionClient(f"ws://127.0.0.1:{port}", ExtensionInfo(name=name),
                                     ExtensionCredentials(tmp_path / name))
            clients.append((client, asyncio.create_task(client.run())))
            client.pair(start_extension_pairing(workspace, code_length=6, ttl_seconds=60).code)
            await _wait_for(lambda c=client: c.status == STATUS_CONNECTED)
        net, net_runner = clients[1]
        await net.stop()
        await net_runner

        # NetHiro starts again declaring another app's name, then a free one: both refused, and it keeps its key (it
        # is still NetHiro); its record keeps its name.
        for other in ("home", "network"):
            renamed = ExtensionClient(f"ws://127.0.0.1:{port}", ExtensionInfo(name=other),
                                      ExtensionCredentials(tmp_path / "net"))
            renamed_runner = asyncio.create_task(renamed.run())
            await _wait_for(lambda r=renamed: "name is fixed at pairing" in str(r.status_detail.get("error", "")))
            assert f"paired as “net” and now calls itself “{other}”" in renamed.status_detail["error"]
            assert ExtensionCredentials(tmp_path / "net").extension_id() is not None
            assert sorted(e.name for e in list_paired_extensions(workspace)) == ["home", "net"]
            await renamed.stop()
            await renamed_runner

        # Its name back: it connects as before
        back = ExtensionClient(f"ws://127.0.0.1:{port}", ExtensionInfo(name="net"), ExtensionCredentials(tmp_path / "net"))
        back_runner = asyncio.create_task(back.run())
        await _wait_for(lambda: back.status == STATUS_CONNECTED)
        await back.stop()
        await back_runner
        home, home_runner = clients[0]
        await home.stop()
        await home_runner
        ctx.stop_event.set()
        await asyncio.wait_for(server, STOP_WAIT_S)

    asyncio.run(scenario())


def test_an_app_that_lost_its_key_pairs_again_on_its_own_record(tmp_path: Path) -> None:
    """Pair again: a code made for one paired app; only that app takes it, and its new key goes on its record, so its
    id (and with it its name, rights and AI picks) stays."""

    async def scenario() -> None:
        workspace = tmp_path / "ws"
        port = _free_port()
        manager, ctx = _core(workspace, port)
        server = asyncio.create_task(manager.run())
        await _wait_for(lambda: manager.listen_state()["listening"])

        home = _client(port, tmp_path / "home")
        runner = asyncio.create_task(home.run())
        home.pair(start_extension_pairing(workspace, code_length=6, ttl_seconds=60).code)
        await _wait_for(lambda: home.status == STATUS_CONNECTED)
        await home.stop()
        await runner
        [paired] = list_paired_extensions(workspace)

        # Its data folder was reset: a new key. A code for "home" again; another app can't take it.
        session = start_extension_pairing(workspace, code_length=6, ttl_seconds=60, extension_id=paired.extension_id)
        net = ExtensionClient(f"ws://127.0.0.1:{port}", ExtensionInfo(name="net"), ExtensionCredentials(tmp_path / "net"))
        net_runner = asyncio.create_task(net.run())
        net.pair(session.code)
        await _wait_for(lambda: net.status == STATUS_NOT_PAIRED and "error" in net.status_detail)
        assert "pairs “home” again" in net.status_detail["error"]

        again = _client(port, tmp_path / "home-reset")
        again_runner = asyncio.create_task(again.run())
        again.pair(session.code)
        await _wait_for(lambda: again.status == STATUS_CONNECTED)
        assert ExtensionCredentials(tmp_path / "home-reset").extension_id() == paired.extension_id
        [record] = list_paired_extensions(workspace)
        assert record.extension_id == paired.extension_id and record.public_key != paired.public_key
        assert load_extension_pairing(workspace) is None  # one code, one pairing

        for client, task in ((net, net_runner), (again, again_runner)):
            await client.stop()
            await task
        ctx.stop_event.set()
        await asyncio.wait_for(server, STOP_WAIT_S)

    asyncio.run(scenario())


def test_listen_failure_does_not_raise(tmp_path: Path) -> None:
    async def scenario() -> None:
        port = _free_port()
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", port))
            busy.listen()
            manager, _ = _core(tmp_path / "ws", port)
            await asyncio.wait_for(manager.run(), 5)  # returns instead of raising
            state = manager.listen_state()
            assert state["listening"] is False and state["error"]

    asyncio.run(scenario())


def test_the_welcome_says_the_cores_own_domain(tmp_path: Path) -> None:
    """A core the house named testpc tells its apps so: their names are <label>.testpc.local."""

    async def scenario() -> None:
        workspace = tmp_path / "ws"
        port = _free_port()
        manager, ctx = _core(workspace, port, core_name="testpc")
        server = asyncio.create_task(manager.run())
        await _wait_for(lambda: manager.listen_state()["listening"])
        client = _client(port, tmp_path / "home")
        runner = asyncio.create_task(client.run())
        await _wait_for(lambda: client.status == STATUS_NOT_PAIRED)
        client.pair(start_extension_pairing(workspace, code_length=6, ttl_seconds=60).code)
        await _wait_for(lambda: client.status == STATUS_CONNECTED)
        assert client.status_detail["core"]["domain"] == "testpc.local"

        await client.stop()
        await runner
        ctx.stop_event.set()
        await asyncio.wait_for(server, STOP_WAIT_S)

    asyncio.run(scenario())


def test_the_welcome_says_the_cores_version_and_the_core_keeps_the_apps(tmp_path: Path, monkeypatch) -> None:
    """Versioning: the welcome and core.info carry the core's version, build and where the kits last changed; the core
    keeps the version, build and built-with an app says, and its row says whether it is behind or needs a newer core."""
    from hirocli.domain import core_version
    from hirocli.tools.extension import extension_row

    monkeypatch.setattr(core_version, "__version__", "0.3.16+b90")
    monkeypatch.setenv("HIRO_KITS", "0.3.15")

    async def scenario() -> None:
        workspace = tmp_path / "ws"
        port = _free_port()
        manager, ctx = _core(workspace, port)
        server = asyncio.create_task(manager.run())
        await _wait_for(lambda: manager.listen_state()["listening"])
        client = ExtensionClient(
            f"ws://127.0.0.1:{port}",
            ExtensionInfo(name="home", version="0.1.7+b12", build=12, built_with="0.3.14+b88"),
            ExtensionCredentials(tmp_path / "home"),
        )
        runner = asyncio.create_task(client.run())
        await _wait_for(lambda: client.status == STATUS_NOT_PAIRED)
        client.pair(start_extension_pairing(workspace, code_length=6, ttl_seconds=60).code)
        await _wait_for(lambda: client.status == STATUS_CONNECTED)
        said = client.status_detail["core"]
        assert (said["version"], said["build"], said["kits"]) == ("0.3.16+b90", 90, "0.3.15")
        core = await client.request("core.info")
        assert (core["version"], core["build"], core["kits"]) == ("0.3.16+b90", 90, "0.3.15")

        [paired] = list_paired_extensions(workspace)
        row = extension_row(paired, workspace, {})
        assert {k: row[k] for k in ("version", "build", "built_with", "behind", "needs_core")} == {
            "version": "0.1.7+b12", "build": 12, "built_with": "0.3.14+b88", "behind": True, "needs_core": None}

        await client.stop()
        await runner
        ctx.stop_event.set()
        await asyncio.wait_for(server, STOP_WAIT_S)

    asyncio.run(scenario())


def test_an_extensions_version_says_behind_and_the_core_it_needs(monkeypatch) -> None:
    from hirocli.domain import core_version

    monkeypatch.setattr(core_version, "__version__", "0.3.16.dev4+gabc.dirty")
    monkeypatch.delenv("HIRO_KITS", raising=False)
    # No kits release handed: nobody is said to be behind. Built with a newer core: the release it needs.
    assert core_version.of_extension({"version": "0.1.1+b2", "built_with": "0.3.17+b91"}) == {
        "version": "0.1.1+b2", "build": 2, "built_with": "0.3.17+b91", "behind": None, "needs_core": "0.3.17"}
    # A channel says no built-with: it carries the core's version
    assert core_version.of_extension({"version": "0.3.16.dev4+gabc"})["behind"] is None


def test_an_installed_app_pairs_with_its_install_code_approved_for_what_the_person_approved(
    tmp_path: Path, monkeypatch
) -> None:
    """Installing apps, phase 5: the install's code pairs only the app it was made for, once, before the admin's
    code is tried (an installed app's tries never use the admin's code up). The app is approved for what the person
    approved at install that it asks, its name included; anything more waits for the owner."""
    from hiro_channel_sdk.approvals import PEOPLE_NOTIFY, PEOPLE_SEE, SITE_NAME, VOICE_SPEAK, AppAsk, ApprovedItem

    from hirocli.domain import approvals, installs
    from hirocli.services import app_install

    rewritten: list[str] = []
    monkeypatch.setattr(app_install, "paired", lambda workspace_path, key: rewritten.append(key))

    async def scenario() -> None:
        workspace = tmp_path / "ws"
        port = _free_port()
        manager, ctx = _core(workspace, port)
        code = installs.new_code()
        consent = [ApprovedItem(permission=PEOPLE_SEE),
                   ApprovedItem(permission=SITE_NAME, subject="example-hello.hiro.local:8190")]
        installs.add_install(workspace, key="example.hello", kind="app", title="Hello", version="0.1.0", port=8190,
                             service="hiro-example-hello", account="hiro-example-hello", home=str(tmp_path),
                             consent=consent, command="example-hello", code=code)
        admin_code = start_extension_pairing(workspace, code_length=6, ttl_seconds=60).code
        server = asyncio.create_task(manager.run())
        await _wait_for(lambda: manager.listen_state()["listening"])

        # Another app with the install's code: refused, and the code stays for Hello.
        other = _client(port, tmp_path / "home")
        other_runner = asyncio.create_task(other.run())
        other.pair(code)
        await _wait_for(lambda: other.status == STATUS_NOT_PAIRED and "error" in other.status_detail)
        assert "example.hello" in other.status_detail["error"]

        # people.notify required here (never shown at install: it waits); voice.speak optional and left off at
        # install (answered: it doesn't wait)
        asks = [AppAsk(permission=PEOPLE_SEE), AppAsk(permission=PEOPLE_NOTIFY),
                AppAsk(permission=VOICE_SPEAK, required=False)]
        hello = ExtensionClient(f"ws://127.0.0.1:{port}", ExtensionInfo(name="example.hello", asks=asks),
                                ExtensionCredentials(tmp_path / "hello"))
        hello_runner = asyncio.create_task(hello.run())
        hello.pair(code)
        await _wait_for(lambda: hello.status == STATUS_CONNECTED)
        [paired] = [e for e in list_paired_extensions(workspace) if e.name == "example.hello"]
        approved = approvals.read(workspace, paired.extension_id).approved
        assert {(i.permission, i.subject) for i in approved} == {(PEOPLE_SEE, ""),
                                                                 (SITE_NAME, "example-hello.hiro.local:8190")}
        view = approvals.view(workspace, paired.extension_id)
        assert [i.permission for i in view.items if i.waiting] == [PEOPLE_NOTIFY]  # required beyond the install: waits
        assert installs.get_install(workspace, "example.hello").state == installs.RUNNING
        assert installs.install_for_code(workspace, code) is None  # used once
        assert rewritten == ["example.hello"]
        assert load_extension_pairing(workspace).code == admin_code  # the admin's code untouched

        for client, task in ((other, other_runner), (hello, hello_runner)):
            await client.stop()
            await task
        ctx.stop_event.set()
        await asyncio.wait_for(server, STOP_WAIT_S)

    asyncio.run(scenario())
