"""`hiro extension sign-in`: a program on the owner's machine signs in to an app with the browser's one-time code, as
an account kept for programs. The gate is the browser's own (test_one_sign_in.py)."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from hirocli.commands import extension as extension_commands
from hirocli.commands.app import app as cli
from hirocli.domain import home_assistant_sign_in as ha_sign_in
from hirocli.domain.admin_sign_in import give_sign_in
from hirocli.domain.home_assistant_sign_in import HaLogin
from hirocli.domain.people import add_person, add_role
from hirocli.runtime import sign_in_for_extensions as sign_in
from hirocli.tools import extension as extension_tools
from hirocli.tools.extension import ExtensionSignInTool
from typer.testing import CliRunner

SITE = {"kind": "site", "title": "StudyHiro", "icon": "book", "url": "http://study.hiro.local"}


class _Extensions:
    """The running server's ExtensionManager, as far as the sign-in uses it: one app, for the helpers' role."""

    def __init__(self, role: str) -> None:
        self.role = role

    def snapshot(self) -> dict[str, dict[str, Any]]:
        info = {"name": "study", "offers": {"shows": [{**SITE, "roles": ["owner", self.role]}]}}
        return {"ext-study": {"name": "study", "info": info}}


@pytest.fixture
def tool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ExtensionSignInTool:
    monkeypatch.setattr(extension_tools, "_resolve_path", lambda _ws: tmp_path)
    sign_in.CODES.__init__()
    role = add_role(tmp_path, name="Helper").role_id
    add_person(tmp_path, name="Program", role_id=role)
    add_person(tmp_path, name="Mark", role_id="kid")
    michel = add_person(tmp_path, name="Michel", role_id="owner")
    give_sign_in(tmp_path, michel.person_id, sign_in="michel", password="correct horse")
    add_person(tmp_path, name="Second owner", role_id="owner")
    dina = add_person(tmp_path, name="Dina", role_id=role)
    give_sign_in(tmp_path, dina.person_id, sign_in="dina", password="correct horse")
    layla = add_person(tmp_path, name="Layla", role_id=role)
    logins = [HaLogin("ha-layla", "Layla", "layla", person_id=layla.person_id)]
    monkeypatch.setattr(ha_sign_in, "logins", lambda _path: logins)
    made = ExtensionSignInTool()
    server = SimpleNamespace(workspace_path=tmp_path, extension_manager=_Extensions(role))
    made.attach_runtime(SimpleNamespace(comm_manager=SimpleNamespace(ctx=server)))
    return made


def _redeemed(workspace: Path, code: str) -> dict[str, Any]:
    ctx = SimpleNamespace(
        msg=SimpleNamespace(routing=SimpleNamespace(sender_id="ext-study")),
        server_ctx=SimpleNamespace(workspace_path=workspace, extension_manager=None),
    )
    return asyncio.run(sign_in.handle_auth_code({"code": code}, ctx))


def test_the_app_redeems_the_code_as_a_browsers(
    tool: ExtensionSignInTool, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    made = tool.execute(extension="study", person="program")

    assert (made.app, made.person, made.seconds) == ("StudyHiro", "Program", 60)
    back = urlsplit(made.url)
    assert f"{back.scheme}://{back.netloc}{back.path}" == "http://study.hiro.local/api/auth/hiro"
    assert parse_qs(back.query) == {"code": [made.code], "next": ["/"]}
    who = _redeemed(tmp_path, made.code)
    assert (who["name"], who["role_ids"]) == ("Program", ["helper"])
    lines = [r.getMessage() for r in caplog.records]
    assert any("Sign-in code for a program — Program · StudyHiro" in line for line in lines)
    assert not any(made.code in line for line in lines)  # a code is a sign-in: never in the logs


@pytest.mark.parametrize("person", ["Michel", "Second owner", "Dina", "Layla"])
def test_nobody_who_signs_in_by_themselves_gets_one(
    tool: ExtensionSignInTool, person: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    with pytest.raises(ValueError, match=f"{person} signs in by themselves"):
        tool.execute(extension="study", person=person)
    assert any("Sign-in code refused" in r.getMessage() for r in caplog.records)


def test_what_the_browser_is_refused_is_refused_here(tool: ExtensionSignInTool) -> None:
    with pytest.raises(ValueError, match="roles don't open StudyHiro"):
        tool.execute(extension="study", person="Mark")
    with pytest.raises(ValueError, match="No app called nothing"):
        tool.execute(extension="nothing", person="Program")
    with pytest.raises(ValueError, match="Nobody called Ghost"):
        tool.execute(extension="study", person="Ghost")


def test_with_no_core_running_it_says_so(tool: ExtensionSignInTool) -> None:
    with pytest.raises(ValueError, match="Hiro isn't running"):
        ExtensionSignInTool().execute(extension="study", person="Program")


def test_the_command_prints_only_the_answer(tool: ExtensionSignInTool, monkeypatch: pytest.MonkeyPatch) -> None:
    """A program reads its output through ssh: JSON alone on it, a refusal in words on the error output."""
    monkeypatch.setattr(extension_commands, "run_tool", lambda _tool, **params: tool.execute(**params))
    run = CliRunner().invoke(cli, ["extension", "sign-in", "study", "--as", "Program", "--json"])
    assert run.exit_code == 0 and set(json.loads(run.stdout)) == {"app", "person", "code", "url", "seconds"}
    refused = CliRunner().invoke(cli, ["extension", "sign-in", "study", "--as", "Michel", "--json"])
    assert refused.exit_code == 1 and refused.stdout == "" and "signs in by themselves" in refused.stderr
