"""The core's control port takes its token, and runs only what a port call may run.

Before: any program on the machine (every app included) ran any tool through ``POST /invoke`` as the owner, set the
owner's password, handed in a package or stopped the core, and named any person as a message's writer.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from hirocli.runtime import http_server
from hirocli.tools import all_tools
from hirocli.tools.base import Tool, ToolParam
from hirocli.tools.registry import ToolRefusedHere, ToolRegistry, port_policy

TOKEN = "this-starts-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
SRC = Path(__file__).resolve().parents[2]  # hirocli/src/hirocli


@dataclass
class _Said:
    text: str


class _Echo(Tool):
    name = "echo"
    description = "answers its text"
    params = {"text": ToolParam(str, "the text", required=False)}
    surfaces = frozenset({"cli", "http"})

    def execute(self, text: str = "") -> _Said:
        return _Said(text)


class _CliOnly(_Echo):
    name = "cli_only"
    surfaces = frozenset({"cli"})


class _Written(_Echo):
    name = "written"
    params = {"text": ToolParam(str, "the text", required=False),
              "person_id": ToolParam(str, "the writer", required=False)}
    writer_param = "person_id"

    def execute(self, text: str = "", person_id: str = "") -> _Said:
        return _Said(f"{person_id or 'the owner'}: {text}")


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    registry = ToolRegistry(policy=port_policy)
    registry.register_all([_Echo(), _CliOnly(), _Written()])
    monkeypatch.setattr(http_server.app.state, "control_token", TOKEN)
    monkeypatch.setattr(http_server.app.state, "tool_registry", registry)
    monkeypatch.setattr(http_server.app.state, "ctx", None)
    return TestClient(http_server.app)


CALLS: list[tuple[str, str, dict[str, Any]]] = [
    ("GET", "/status", {}),
    ("GET", "/tools", {}),
    ("GET", "/channels", {}),
    ("GET", "/characters", {}),
    ("POST", "/invoke", {"json": {"tool": "echo", "params": {"text": "hi"}}}),
    ("PUT", "/packages?file=app.whl", {"content": b"wheel"}),
    ("POST", "/_shutdown", {}),
    ("POST", "/_restart", {"json": {}}),
    ("POST", "/metrics/configure", {"json": {"enabled": True}}),
]


@pytest.mark.parametrize(("method", "path", "kw"), CALLS)
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": TOKEN}],
                         ids=["none", "wrong", "not-bearer"])
def test_a_call_without_this_starts_token_is_refused(client: TestClient, method: str, path: str,
                                                     kw: dict[str, Any], headers: dict[str, str]) -> None:
    answer = client.request(method, path, headers=headers, **kw)
    assert answer.status_code == 401
    assert "token" in answer.json()["detail"]


def test_a_core_with_no_token_refuses_everyone(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http_server.app.state, "control_token", None)
    assert client.get("/tools", headers={"Authorization": "Bearer "}).status_code == 401
    assert client.get("/tools", headers=AUTH).status_code == 401


def test_a_refusal_is_logged_as_a_warning_with_its_path(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    client.post("/_shutdown")
    said = [(r.levelno, r.getMessage()) for r in caplog.records if "without its token" in r.getMessage()]
    assert said and said[0][0] == logging.WARNING


def test_with_the_token_the_port_answers(client: TestClient) -> None:
    assert client.get("/tools", headers=AUTH).status_code == 200
    answer = client.post("/invoke", headers=AUTH, json={"tool": "echo", "params": {"text": "hi"}})
    assert answer.status_code == 200 and answer.json()["result"] == {"text": "hi"}
    # Past the token: the shutdown route itself answers (no core in this test)
    assert client.post("/_shutdown", headers=AUTH).status_code == 503


def test_a_command_line_only_tool_is_refused_on_the_port(client: TestClient) -> None:
    answer = client.post("/invoke", headers=AUTH, json={"tool": "cli_only", "params": {}})
    assert answer.status_code == 403
    assert "hiro" in answer.json()["detail"]


def test_a_caller_cannot_name_a_messages_writer_on_the_port(client: TestClient) -> None:
    named = client.post("/invoke", headers=AUTH, json={"tool": "written", "params": {"text": "x", "person_id": "kid"}})
    assert named.status_code == 403
    unnamed = client.post("/invoke", headers=AUTH, json={"tool": "written", "params": {"text": "x"}})
    assert unnamed.status_code == 200 and unnamed.json()["result"] == {"text": "the owner: x"}


def test_the_owners_password_and_the_service_never_run_on_the_port() -> None:
    tools = {t.name: t for t in all_tools()}
    for name in ("people_owner", "person_sign_in", "person_sign_in_remove", "setup_link", "service_install",
                 "service_uninstall", "service_start", "service_stop", "service_status"):
        with pytest.raises(ToolRefusedHere) as refused:
            port_policy(tools[name], {})
        assert refused.value.reason == "not_on_port", name
    with pytest.raises(ToolRefusedHere) as refused:
        port_policy(tools["message_send"], {"person_id": "someone"})
    assert refused.value.reason == "names_writer"
    port_policy(tools["message_send"], {"person_id": ""})  # the owner's: allowed


# The calls the `hiro` command and the admin make through the port, by the helper each one uses
_SENT = [
    r'post_invoke_sync\(\s*[\w.()]+,\s*"(\w+)"',
    r'_invoke\(\s*workspace_path,\s*"(\w+)"',
    r'_change\(\s*"(\w+)"',
    r'channel_step\(\s*console,\s*"(\w+)"',
    r'_service\(\s*key,\s*workspace,\s*"(\w+)"',
    r'_call\(\s*console,\s*"(\w+)"',
]
# The tools a command hands the running core by class (workspace_server_client.run_tool), named as the port names them
_SENT_BY_CLASS = r"run_tool(?:_where)?\(\s*([A-Z]\w*Tool)\(\)"


def test_every_tool_the_hiro_command_sends_through_the_port_runs_there() -> None:
    """Keeping cli-only tools off the port must not break a command that works today."""
    sent: set[str] = set()
    by_class: set[str] = set()
    for source in [*(SRC / "commands").glob("*.py"), *(SRC / "admin").rglob("*.py")]:
        text = source.read_text(encoding="utf-8")
        for pattern in _SENT:
            sent |= set(re.findall(pattern, text))
        by_class |= set(re.findall(_SENT_BY_CLASS, text))
    tools = {t.name: t for t in all_tools()}
    names = {type(t).__name__: t.name for t in all_tools()}
    assert by_class <= set(names), by_class - set(names)
    sent |= {names[c] for c in by_class}
    assert {"message_send", "setup_fill", "extension_install_finish", "sites_add", "extension_stop",
            "device_revoke", "person_remove", "provider_add_api_key"} <= sent
    assert sent <= set(tools), sent - set(tools)
    off = sorted(n for n in sent if "http" not in type(tools[n]).surfaces)
    assert off == [], off


def test_the_port_shows_no_list_of_its_routes(client: TestClient) -> None:
    # Ground B: /openapi.json answered without the token, so any program on the machine read every route the port has
    for path in ("/openapi.json", "/docs", "/redoc"):
        assert client.get(path).status_code in (401, 404), path
        assert client.get(path, headers=AUTH).status_code == 404, path


def test_a_purge_never_runs_on_the_port() -> None:
    # Ground B: what deletes folders runs only in the hiro command's own process; without purge they still run there
    tools = {t.name: t for t in all_tools()}
    for name in ("workspace_remove", "teardown", "uninstall"):
        with pytest.raises(ToolRefusedHere) as refused:
            port_policy(tools[name], {"purge": True})
        assert refused.value.reason == "not_on_port", name
        port_policy(tools[name], {"purge": False})


class _InWorkspace(_Echo):
    name = "in_workspace"
    params = {"workspace": ToolParam(str, "the workspace", required=False)}

    def execute(self, workspace: str | None = None) -> _Said:
        return _Said(f"ran in {workspace}")


@pytest.fixture
def own_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """A core whose own workspace is ``core-id`` (named ``home``), its check point bound as the server binds it."""
    import functools

    from hirocli.tools.registry import PortWorkspace

    registry = ToolRegistry(policy=functools.partial(port_policy, own=PortWorkspace("core-id", "home")))
    registry.register_all([_InWorkspace(), _Echo()])
    monkeypatch.setattr(http_server.app.state, "control_token", TOKEN)
    monkeypatch.setattr(http_server.app.state, "tool_registry", registry)
    monkeypatch.setattr(http_server.app.state, "ctx", None)
    return TestClient(http_server.app)


@pytest.mark.parametrize("asked", [{}, {"workspace": ""}, {"workspace": "core-id"}, {"workspace": "home"}],
                         ids=["none", "empty", "its-id", "its-name"])
def test_a_tool_through_a_cores_port_runs_in_that_cores_workspace(own_client: TestClient, asked: dict) -> None:
    # Before: with no workspace a tool fell back to the registry's default, which may be another core's.
    answer = own_client.post("/invoke", headers=AUTH, json={"tool": "in_workspace", "params": asked})
    assert answer.status_code == 200 and answer.json()["result"] == {"text": "ran in core-id"}


def test_a_tool_naming_another_workspace_is_refused_on_the_port(own_client: TestClient) -> None:
    answer = own_client.post("/invoke", headers=AUTH,
                             json={"tool": "in_workspace", "params": {"workspace": "other-id"}})
    assert answer.status_code == 403
    assert "own workspace" in answer.json()["detail"] and "other-id" in answer.json()["detail"]
    # A tool with no workspace of its own is left as it is
    assert own_client.post("/invoke", headers=AUTH, json={"tool": "echo", "params": {"text": "x"}}).status_code == 200


def test_the_servers_check_point_is_bound_to_its_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from hirocli.constants import ENV_DATA_DIR
    from hirocli.domain.workspace import create_workspace
    from hirocli.tools.registry import port_policy_for

    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path))
    entry, _ = create_workspace("home")
    policy = port_policy_for(entry.id)
    assert policy(_InWorkspace(), {"workspace": "home"}) == {"workspace": entry.id}
    with pytest.raises(ToolRefusedHere):
        policy(_InWorkspace(), {"workspace": "another"})
    # A folder the list doesn't hold: no tool that takes a workspace runs through its port
    with pytest.raises(ToolRefusedHere):
        port_policy_for(None)(_InWorkspace(), {})


def test_message_send_names_its_workspace_for_the_check_point() -> None:
    # message_send's own workspace check is the check point's: it must keep the param the port fills and refuses on.
    tools = {t.name: t for t in all_tools()}
    assert "workspace" in tools["message_send"].params
