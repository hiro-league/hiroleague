"""Phase 7a Part B: plan tools — parsers, the strict schema, lines, sign-in and an ask against fake tools.

The fake tools are small Python scripts standing in for ``claude`` / ``codex`` (``cli.command`` is pointed at
them), and the fake npm one standing in for ``npm install`` (``updates.npm_commands`` is pointed at it), so
nothing here needs Node, npm, the real tools or a plan.
"""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from hirocli.services.ai_ask.errors import AskError, ProviderFailed
from hirocli.services.ai_ask.providers import PlanCall
from hirocli.services.plans import cli, kinds, ops, status, strict, updates
from hirocli.services.plans.kinds import PLAN_KINDS
from hirocli.services.plans.models import plan_models
from hirocli.services.plans.provider import Line, PlanToolProvider
from hirocli.services.plans.signin import SignIns

CLAUDE = PLAN_KINDS["claude_code"]
CODEX = PLAN_KINDS["codex"]

FAKE_CLAUDE = r'''
import json, os, sys
args = sys.argv[1:]
home = os.environ["CLAUDE_CONFIG_DIR"]
if args[:2] == ["auth", "status"]:
    print(json.dumps({"loggedIn": os.path.exists(os.path.join(home, "in")), "authMethod": "claude.ai",
                      "email": "owner@example.com", "subscriptionType": "max"}))
elif args[:2] == ["auth", "login"]:
    print("Open https://claude.ai/oauth/authorize?code=true&client_id=x", flush=True)
    code = sys.stdin.readline().strip()
    if code != "good-code":
        print("Invalid code"); sys.exit(1)
    open(os.path.join(home, "in"), "w").close()
    print("Login successful")
elif "-p" in args:
    prompt = sys.stdin.read()
    if os.path.exists(os.path.join(home, "expired")):  # as the real one said on 2026-12-03, its login run out
        print(json.dumps({"is_error": True, "result": "Failed to authenticate: this login reached its time limit and "
                          "cannot be renewed. Run `claude auth login` to sign in again"}))
        sys.exit(1)
    schema = json.loads(args[args.index("--json-schema") + 1]) if "--json-schema" in args else None
    assert "OPENAI_API_KEY" not in os.environ and "HIRO_SECRET" not in os.environ, "core secrets leaked"
    pictures = sorted(f for f in os.listdir(".") if f.endswith(".jpg"))
    tools = args[args.index("--tools") + 1] if "--tools" in args else None
    sources = args[args.index("--setting-sources") + 1] if "--setting-sources" in args else None
    print(json.dumps({"is_error": False, "result": "ok",
                      "structured_output": {"saw": len(pictures), "said": prompt[:20], "cwd": os.getcwd(), "tools": tools,
                                            "sources": sources, "files": sorted(os.listdir("."))},
                      "usage": {"input_tokens": 10, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 0,
                                "output_tokens": 20},
                      "modelUsage": {"claude-sonnet-5-5": {}}}))
'''

FAKE_CODEX = r'''
import sys
args = sys.argv[1:]
if args[:2] == ["login", "--device-auth"]:
    print("Go to https://auth.openai.com/codex/device and enter ABCD-12345", flush=True)
    sys.exit(0)
if args[:2] == ["login", "status"]:
    print("Logged in using ChatGPT", file=sys.stderr)
'''


# As npm does it: what is installed at the prefix goes first, and the new packages are there only at the end.
FAKE_NPM = r'''
import json, os, shutil, sys, time
from pathlib import Path
here = Path(__file__).parent
gives = json.loads((here / "npm.json").read_text("utf-8"))
prefix = Path(sys.argv[sys.argv.index("--prefix") + 1])
package = sys.argv[sys.argv.index("--prefix") + 2]
modules = prefix / "node_modules" if os.name == "nt" else prefix / "lib" / "node_modules"
shutil.rmtree(modules / package, ignore_errors=True)
(here / "npm-running").touch()
while (here / "npm-hold").exists():
    time.sleep(0.02)
if gives.get("fail"):
    print("npm error network", file=sys.stderr)
    sys.exit(1)
(modules / package).mkdir(parents=True)
(modules / package / "package.json").write_text(json.dumps({"version": gives["versions"][package]}), "utf-8")
'''


@pytest.fixture
def fake_npm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """npm as a script in its own folder (returned): ``_npm_gives`` says what its next run installs."""
    npm = tmp_path / "npm"
    npm.mkdir()
    (npm / "npm.py").write_text(FAKE_NPM, encoding="utf-8")
    monkeypatch.setattr(updates, "npm_commands", lambda folder: [
        [sys.executable, str(npm / "npm.py"), "--prefix", str(folder), k.package] for k in (CLAUDE, CODEX)])
    # The registry's latest versions are what the fake npm's next run installs
    packages = {k.package: k.id for k in (CLAUDE, CODEX)}
    monkeypatch.setattr(updates, "latest_versions", lambda env: {
        packages[p]: v for p, v in json.loads((npm / "npm.json").read_text("utf-8"))["versions"].items()})
    return npm


def _npm_gives(npm: Path, claude: str, codex: str, *, fail: bool = False, hold: bool = False) -> None:
    """What the fake npm's next run installs. ``hold``: it waits, mid-run, until ``npm-hold`` is removed."""
    (npm / "npm.json").write_text(
        json.dumps({"versions": {CLAUDE.package: claude, CODEX.package: codex}, "fail": fail}), encoding="utf-8"
    )
    (npm / "npm-running").unlink(missing_ok=True)
    if hold:
        (npm / "npm-hold").touch()


def _until(happened: Callable[[], bool]) -> None:
    for _ in range(500):
        if happened():
            return
        time.sleep(0.02)
    raise AssertionError("it didn't happen within 10 s")


def _installed(ws: Path, folder: str = "tools") -> dict[str, str]:
    return updates.installed_versions(cli.plans_dir(ws) / folder)


@pytest.fixture
def fake_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    scripts = {"claude_code": tmp_path / "claude.py", "codex": tmp_path / "codex.py"}
    scripts["claude_code"].write_text(FAKE_CLAUDE, encoding="utf-8")
    scripts["codex"].write_text(FAKE_CODEX, encoding="utf-8")
    monkeypatch.setattr(cli, "command", lambda ws, kind, args: [sys.executable, str(scripts[kind.id]), *args])
    monkeypatch.setenv("HIRO_SECRET", "must-not-reach-the-tool")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-must-not-reach-the-tool")
    return tmp_path / "ws"


def test_parsers_read_what_the_tools_print() -> None:
    s = CLAUDE.status(0, json.dumps({"loggedIn": True, "authMethod": "claude.ai", "email": "a@b.c", "subscriptionType": "max"}), "")
    assert (s.signed_in, s.account, s.plan, s.method) == (True, "a@b.c", "Max", "Claude account")
    assert CLAUDE.status(1, '{"loggedIn": false}', "").signed_in is False
    with pytest.raises(ValueError):
        CLAUDE.status(1, "not json", "")
    assert CODEX.status(0, "", "Logged in using ChatGPT").method == "ChatGPT"
    assert CODEX.status(1, "", "Not logged in").signed_in is False
    seen = CODEX.signin_text("\x1b[1mGo to https://auth.openai.com/device\x1b[0m\nCode: WXYZ-9876")
    assert (seen.link, seen.code) == ("https://auth.openai.com/device", "WXYZ-9876")
    blocked = CODEX.signin_text("Enable device code authorization in ChatGPT Security settings first")
    assert blocked.blocked
    # codex exec --json: one event a line (the Codex docs' own example lines, the answer as --output-schema asks)
    events = "\n".join(json.dumps(e) for e in (
        {"type": "thread.started", "thread_id": "0199a213"},
        {"type": "turn.started"},
        {"type": "item.completed", "item": {"id": "item_0", "type": "reasoning", "text": "thinking"}},
        {"type": "item.completed", "item": {"id": "item_1", "type": "agent_message", "text": '{"seen": null, "n": 1}'}},
        {"type": "turn.completed", "usage": {"input_tokens": 24763, "cached_input_tokens": 24448, "output_tokens": 122,
                                             "reasoning_output_tokens": 0}},
    ))
    a = CODEX.answered(0, events, "", "gpt-6.1-sol",
                       {"type": "object", "properties": {"seen": {"type": "boolean"}, "n": {"type": "integer"}}, "required": ["n"]})
    assert json.loads(a.text) == {"n": 1} and a.model == "gpt-6.1-sol"
    assert (a.tokens_in, a.tokens_out, a.tokens_total) == (24763, 122, 24885)
    assert (a.cache_fresh, a.cache_read) == (315, 24448)  # the API-price estimate prices the cached input as cached
    with pytest.raises(kinds.AnswerUnreadable, match="usage limit reached"):
        CODEX.answered(1, json.dumps({"type": "turn.failed", "error": {"message": "usage limit reached"}}), "", "x", None)
    with pytest.raises(kinds.AnswerUnreadable):
        CODEX.answered(1, "", "error: not signed in", "x", None)


def test_strict_closes_every_object_and_opens_the_answer_again() -> None:
    schema = {"type": "object", "properties": {"a": {"type": "string"}, "b": {"type": "object", "properties": {"c": {"type": "integer"}}}},
              "required": ["a"]}
    closed = strict.closed(schema)
    assert closed["additionalProperties"] is False and closed["required"] == ["a", "b"]
    assert closed["properties"]["b"]["additionalProperties"] is False and "null" in closed["properties"]["b"]["type"]
    assert json.loads(strict.opened('{"a": "x", "b": null}', schema)) == {"a": "x"}


def test_updates_run_once_a_week_from_four() -> None:
    now = datetime(2026, 11, 8, 5, 0).astimezone()
    assert updates.due(None, now)
    assert not updates.due(now - timedelta(days=1), now)
    assert not updates.due(now - timedelta(days=6), now)  # its week ends tomorrow at 4 AM
    assert updates.due(now - timedelta(days=7), now)  # a week ago at 5 AM: due from 4 AM today
    assert updates.next_run(now - timedelta(days=1), now) == now.replace(day=14, hour=4)
    assert updates.next_run(None, now) == now


def test_the_weekly_update_only_runs_where_plan_tools_are_used(tmp_path: Path) -> None:
    assert updates.updater.update_due(tmp_path, uses_plans=False) is False
    assert updates.updater.update_due(tmp_path, uses_plans=True) is True  # missing tools: install


def test_a_line_runs_at_once_waiting_asks_queue_and_an_apps_ask_is_busy() -> None:
    async def scenario() -> None:
        line = Line()
        await line.enter(1, wait=True, who="Codex")
        with pytest.raises(AskError) as err:
            await line.enter(1, wait=False, who="Codex")
        assert err.value.code == "busy"
        waiter = asyncio.create_task(line.enter(1, wait=True, who="Codex"))
        await asyncio.sleep(0.01)
        assert not waiter.done()
        line.leave()
        await asyncio.wait_for(waiter, 1)
        assert line.running == 1

    asyncio.run(scenario())


def test_claude_sign_in_takes_the_pasted_code_and_status_reads_it(fake_tools: Path) -> None:
    ws = fake_tools
    signins = SignIns()
    out = signins.begin(ws, CLAUDE)
    for _ in range(100):
        if out.link:
            break
        time.sleep(0.05)
        out = signins.state(ws, CLAUDE)
    assert out.state == "waiting" and out.takes_code and out.link.startswith("https://claude.ai/oauth/authorize")
    signins.send_code(ws, CLAUDE, "good-code")
    for _ in range(100):
        out = signins.state(ws, CLAUDE)
        if out.state != "waiting":
            break
        time.sleep(0.05)
    assert out.state == "done"
    seen = status.view(ws, CLAUDE)
    assert seen.status is not None and seen.status.signed_in and seen.status.plan == "Max"
    assert seen.ends_at is not None and seen.ends_at - seen.signed_in_at == timedelta(days=30)


def test_codex_device_sign_in_shows_link_and_code(fake_tools: Path) -> None:
    signins = SignIns()
    signins.begin(fake_tools, CODEX)
    for _ in range(100):
        out = signins.state(fake_tools, CODEX)
        if out.state != "waiting":
            break
        time.sleep(0.05)
    assert out.state == "done"  # the fake prints its code and finishes at once


def test_an_ask_on_claude_code_writes_pictures_in_its_own_folder_with_a_clean_env(fake_tools: Path) -> None:
    provider = PlanToolProvider(CLAUDE)
    call = PlanCall(
        model="sonnet", prompt="What is on the pictures?", pictures=[b"one", b"two"],
        schema={"type": "object", "properties": {"saw": {"type": "integer"}}}, thinking="off", timeout=30, wait=True,
        workspace_path=fake_tools,
    )
    result = asyncio.run(provider.answer(call))
    answer = json.loads(result.text)
    assert answer["saw"] == 2 and answer["said"].startswith("What is on the")
    assert (result.tokens_in, result.tokens_out, result.model) == (1010, 20, "claude-sonnet-5-5")
    assert result.estimate is not None and result.estimate > 0  # Sonnet's catalog price, cache read at its rate
    assert list((cli.work_folder(fake_tools)).iterdir()) == []  # the ask's folder is gone
    assert provider.effort(fake_tools, "sonnet", "off") == "low"  # Claude Code has no "off"


def test_an_ask_with_a_folder_runs_in_it_with_look_only_tools_and_leaves_it_untouched(fake_tools: Path, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "main.py").write_text("print('hi')", encoding="utf-8")
    call = PlanCall(model="sonnet", prompt="Review this", pictures=[], schema={"type": "object"}, thinking=None,
                    timeout=30, wait=True, workspace_path=fake_tools, folder=repo)
    answer = json.loads(asyncio.run(PlanToolProvider(CLAUDE).answer(call)).text)
    assert Path(answer["cwd"]).resolve() == repo.resolve()  # the tool starts in the folder…
    assert answer["tools"] == "Read,Glob,Grep" and answer["sources"] == "user"  # …may only look, and ignores its settings
    assert answer["files"] == ["main.py"] and sorted(p.name for p in repo.iterdir()) == ["main.py"]  # nothing added
    assert list(cli.work_folder(fake_tools).iterdir()) == []  # the ask's own folder is gone
    # Pictures and a folder never go together; a folder that is gone fails the ask so the walk moves on.
    both = PlanCall(model="sonnet", prompt="q", pictures=[b"x"], schema=None, thinking=None, timeout=5, wait=True,
                    workspace_path=fake_tools, folder=repo)
    with pytest.raises(ProviderFailed):
        asyncio.run(PlanToolProvider(CLAUDE).answer(both))
    gone = PlanCall(model="sonnet", prompt="q", pictures=[], schema=None, thinking=None, timeout=5, wait=True,
                    workspace_path=fake_tools, folder=tmp_path / "gone")
    with pytest.raises(ProviderFailed):
        asyncio.run(PlanToolProvider(CLAUDE).answer(gone))


def test_codex_keeps_its_schema_file_out_of_the_folder_it_reads(tmp_path: Path) -> None:
    ask, repo = tmp_path / "ask", tmp_path / "repo"
    ask.mkdir()
    repo.mkdir()
    args, _ = CODEX.question(ask, "gpt-6.1-sol", None, "Review", [], {"type": "object"}, repo)
    assert args[args.index("--output-schema") + 1] == str(ask / "schema.json") and (ask / "schema.json").exists()
    assert args[args.index("--sandbox") + 1] == "read-only" and list(repo.iterdir()) == []
    plain_args, _ = CODEX.question(ask, "gpt-6.1-sol", None, "Ask", [], {"type": "object"})
    assert plain_args[plain_args.index("--output-schema") + 1] == "schema.json"  # unchanged without a folder


@pytest.mark.parametrize(("pictures", "tools"), [([], "WebSearch"), (["picture.jpg"], "Read,WebSearch")])
def test_an_ask_that_may_search_the_web_gets_the_tools_own_search(tmp_path: Path, pictures: list[str], tools: str) -> None:
    args, _ = CLAUDE.question(tmp_path, "sonnet", None, "What is it?", pictures, None, None, True)
    assert args[args.index("--tools") + 1] == args[args.index("--allowedTools") + 1] == tools
    args, _ = CODEX.question(tmp_path, "gpt-6.1-sol", None, "What is it?", pictures, None, None, True)
    assert 'web_search="live"' in args


def test_an_ask_that_may_not_search_has_no_search(tmp_path: Path) -> None:
    args, _ = CLAUDE.question(tmp_path, "sonnet", None, "What is it?", [], None)
    assert args[args.index("--tools") + 1] == ""
    args, _ = CODEX.question(tmp_path, "gpt-6.1-sol", None, "What is it?", [], None)
    assert not any("web_search" in a for a in args)


def _missing_tool(ws: Path, kind: Any, args: Any) -> list[str]:
    raise cli.NotInstalled("Codex isn't installed yet")


def test_a_tool_that_isnt_there_fails_so_the_walk_moves_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "command", _missing_tool)
    call = PlanCall(model="gpt-6.1-sol", prompt="q", pictures=[], schema=None, thinking=None, timeout=5, wait=True,
                    workspace_path=tmp_path)
    with pytest.raises(ProviderFailed, match="isn't installed"):
        asyncio.run(PlanToolProvider(CODEX).answer(call))


def test_models_come_from_the_tools_own_files(tmp_path: Path) -> None:
    claude, _ = plan_models(tmp_path, "claude_code")
    assert [m.id for m in claude][:3] == ["haiku", "sonnet", "opus"]
    (cli.tool_home(tmp_path, CLAUDE) / ".claude.json").write_text(
        json.dumps({"additionalModelOptionsCache": [{"value": "claude-fable-5-1", "description": "Fable 5.1 · research"}]}),
        encoding="utf-8",
    )
    assert plan_models(tmp_path, "claude_code")[0][-1].name == "Fable 5.1"
    codex, problem = plan_models(tmp_path, "codex")
    assert codex == [] and problem
    (cli.tool_home(tmp_path, CODEX) / "models_cache.json").write_text(
        json.dumps({"models": [
            {"slug": "gpt-6.1-sol", "display_name": "GPT-6.1 Sol", "visibility": "list",
             "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}, {"effort": "high"}]},
            {"slug": "hidden", "visibility": "hide"},
        ]}),
        encoding="utf-8",
    )
    codex, problem = plan_models(tmp_path, "codex")
    assert [m.id for m in codex] == ["gpt-6.1-sol"] and problem is None
    provider = PlanToolProvider(CODEX)
    assert provider.effort(tmp_path, "gpt-6.1-sol", "off") == "low"  # no "none": its lowest
    assert provider.effort(tmp_path, "gpt-6.1-sol", "minimal") == "low"


def test_the_environment_keeps_nothing_of_the_cores(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "secret")
    env = cli.environment(tmp_path, CODEX)
    assert "GOOGLE_API_KEY" not in env and env["CODEX_HOME"].endswith("codex") and env["DISABLE_AUTOUPDATER"] == "1"


def test_only_a_tool_that_needs_its_install_script_runs_it(monkeypatch: pytest.MonkeyPatch) -> None:
    # Ground B, phase 5: the tools install without their scripts. Claude Code's placeholder program needs its own.
    monkeypatch.setattr(updates, "_npm", lambda: "npm")

    commands = {cmd[-1]: cmd for cmd in updates.npm_commands(Path("tools-new"))}

    assert set(commands) == {f"{CLAUDE.package}@latest", f"{CODEX.package}@latest"}
    assert "--ignore-scripts" in commands[f"{CODEX.package}@latest"]
    assert "--ignore-scripts" not in commands[f"{CLAUDE.package}@latest"]


def test_an_update_installs_beside_the_tools_and_takes_their_place(fake_npm: Path, tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    _npm_gives(fake_npm, "1.0.0", "2.0.0")
    first = updates.updater.update(ws, background=False)
    assert first.ok and first.versions == {"claude_code": "1.0.0", "codex": "2.0.0"}
    assert first.message == "Claude Code 1.0.0 installed; Codex 2.0.0 installed"
    _npm_gives(fake_npm, "1.0.1", "2.0.0")
    second = updates.updater.update(ws, background=False)
    assert second.ok and second.message == "Claude Code 1.0.0 → 1.0.1; Codex 2.0.0 (no change)"
    assert [p.name for p in cli.plans_dir(ws).iterdir()] == ["tools"]  # nothing left beside the tools


def test_an_update_installs_nothing_when_the_registry_has_nothing_newer(fake_npm: Path, tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    _npm_gives(fake_npm, "1.0.0", "2.0.0")
    updates.updater.update(ws, background=False)
    _npm_gives(fake_npm, "1.0.0", "2.0.0")
    again = updates.updater.update(ws, background=False)
    assert again.ok and again.message == "Claude Code 1.0.0 (no change); Codex 2.0.0 (no change)"
    assert not (fake_npm / "npm-running").exists()  # npm install never ran


def test_a_registry_that_cant_be_read_installs_nothing(fake_npm: Path, tmp_path: Path, monkeypatch) -> None:
    ws = tmp_path / "ws"
    _npm_gives(fake_npm, "1.0.0", "2.0.0")
    updates.updater.update(ws, background=False)

    def unreadable(env: dict[str, str]) -> dict[str, str]:
        raise updates.RegistryUnreadable("npm couldn't read Claude Code's latest version (exit code 1): ENOTFOUND")

    monkeypatch.setattr(updates, "latest_versions", unreadable)
    failed = updates.updater.update(ws, background=False)
    assert failed.ok is False and "ENOTFOUND" in failed.message
    assert failed.versions == {"claude_code": "1.0.0", "codex": "2.0.0"}


def test_the_tools_stay_in_place_while_npm_runs(fake_npm: Path, tmp_path: Path) -> None:
    """The nightly update once emptied the tools' folder for the minutes npm ran, and asks found no tool."""
    ws = tmp_path / "ws"
    _npm_gives(fake_npm, "1.0.0", "2.0.0")
    updates.updater.update(ws, background=False)
    _npm_gives(fake_npm, "1.0.1", "2.0.1", hold=True)
    assert updates.updater.update(ws, background=True).running
    _until((fake_npm / "npm-running").exists)
    assert _installed(ws) == {"claude_code": "1.0.0", "codex": "2.0.0"}  # still there, mid-run
    (fake_npm / "npm-hold").unlink()
    _until(lambda: not updates.updater.state(ws).running)
    assert _installed(ws) == {"claude_code": "1.0.1", "codex": "2.0.1"}


def test_new_tools_take_their_place_only_once_no_tool_runs(fake_npm: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO", logger="PLANS")
    ws = tmp_path / "ws"
    _npm_gives(fake_npm, "1.0.0", "2.0.0")
    updates.updater.update(ws, background=False)
    _npm_gives(fake_npm, "1.0.1", "2.0.0")
    cli.in_use.enter(ws, CLAUDE)  # a run in flight
    try:
        updates.updater.update(ws, background=True)
        _until(lambda: len(_installed(ws, updates.NEW)) == 2)  # npm is done
        time.sleep(0.2)
        assert _installed(ws)["claude_code"] == "1.0.0" and updates.updater.state(ws).running  # and waits
    finally:
        cli.in_use.leave(ws)
    _until(lambda: not updates.updater.state(ws).running)
    assert _installed(ws)["claude_code"] == "1.0.1" and updates.updater.state(ws).ok
    assert "waiting for the running tools to end" in caplog.text


def test_a_run_waits_while_new_tools_are_put_in_place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with cli.in_use.idle(tmp_path, 1) as idle:
        assert idle
        run = threading.Thread(target=cli.in_use.enter, args=(tmp_path, CLAUDE))
        run.start()
        run.join(0.2)
        assert run.is_alive()  # held back
    run.join(5)
    assert not run.is_alive() and cli.in_use.busy(tmp_path)  # it runs now
    with cli.in_use.idle(tmp_path, 0.05) as idle:
        assert not idle  # no moment for new tools while it runs
    cli.in_use.leave(tmp_path)
    monkeypatch.setattr(cli, "SWAP_WAIT", 0.05)  # held longer than a run waits: words, so the walk moves on
    with cli.in_use.idle(tmp_path, 1), pytest.raises(cli.PlanToolError, match="Codex is being updated"):
        cli.in_use.enter(tmp_path, CODEX)
    assert not cli.in_use.busy(tmp_path)


def test_a_started_tool_holds_the_tools_until_its_program_ends(fake_tools: Path) -> None:
    signins = SignIns()
    signins.begin(fake_tools, CLAUDE)  # the fake waits for its code
    with cli.in_use.idle(fake_tools, 0.05) as idle:
        assert not idle
    signins.drop(fake_tools, CLAUDE)
    with cli.in_use.idle(fake_tools, 10) as idle:
        assert idle


def test_a_failed_update_leaves_the_tools_as_they_were(
    fake_npm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="PLANS")
    ws = tmp_path / "ws"
    _npm_gives(fake_npm, "1.0.0", "2.0.0")
    updates.updater.update(ws, background=False)
    _npm_gives(fake_npm, "1.0.1", "2.0.0", fail=True)
    failed = updates.updater.update(ws, background=False)
    assert failed.ok is False and failed.message.startswith("npm failed (exit code 1): npm error network")
    assert failed.versions == {"claude_code": "1.0.0", "codex": "2.0.0"}
    assert [r.levelname for r in caplog.records if "Plan tools update failed" in r.getMessage()] == ["WARNING"]
    # Tools that never pause: the new versions aren't put in place, and nothing is left beside the tools.
    monkeypatch.setattr(updates, "IDLE_WAIT", 0.05)
    _npm_gives(fake_npm, "1.0.1", "2.0.0")
    cli.in_use.enter(ws, CODEX)
    try:
        busy = updates.updater.update(ws, background=False)
    finally:
        cli.in_use.leave(ws)
    assert busy.ok is False and "weren't put in place" in busy.message
    assert busy.versions == {"claude_code": "1.0.0", "codex": "2.0.0"}
    assert [p.name for p in cli.plans_dir(ws).iterdir()] == ["tools"]


def test_tools_left_under_their_old_name_come_back(fake_npm: Path, tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    _npm_gives(fake_npm, "1.0.0", "2.0.0")
    updates.updater.update(ws, background=False)
    tools = cli.tools_folder(ws)
    tools.rename(tools.with_name(updates.OLD))  # a run cut between its two renames
    _npm_gives(fake_npm, "1.0.0", "2.0.0", fail=True)
    updates.updater.update(ws, background=False)
    assert _installed(ws) == {"claude_code": "1.0.0", "codex": "2.0.0"}


def test_new_tools_take_their_place_though_a_file_of_the_tools_is_open(fake_npm: Path, tmp_path: Path) -> None:
    """Windows refuses to rename a folder while a file in it is open, as the admin has while it reads the versions."""
    ws = tmp_path / "ws"
    _npm_gives(fake_npm, "1.0.0", "2.0.0")
    updates.updater.update(ws, background=False)
    _npm_gives(fake_npm, "1.0.1", "2.0.0")
    with (cli.tools_folder(ws) / "updates.json").open(encoding="utf-8"):
        updates.updater.update(ws, background=True)
        _until((fake_npm / "npm-running").exists)  # npm ends a moment later, and the renames are tried
        time.sleep(0.3)
    _until(lambda: not updates.updater.state(ws).running)
    assert updates.updater.state(ws).ok and _installed(ws)["claude_code"] == "1.0.1"


LOST_CLAUDE = "Claude Code: Failed to authenticate: this login reached its time limit and cannot be renewed."


def test_the_words_of_a_lost_sign_in_are_told_from_other_failures() -> None:
    assert CLAUDE.lost_signin(LOST_CLAUDE)
    assert CLAUDE.lost_signin("Claude Code: Not logged in · Please run /login")
    assert not CLAUDE.lost_signin("Claude Code: API Error: 529 Overloaded")
    assert not CLAUDE.lost_signin("Claude Code didn't answer (exit code 1): timed out")
    assert CODEX.lost_signin("Codex didn't answer (exit code 1): error: Not logged in. Run codex login")
    assert CODEX.lost_signin("Codex didn't answer (exit code 1): ERROR: 401 Unauthorized: refresh token expired")
    assert not CODEX.lost_signin("Codex didn't answer (exit code 1): error: stream disconnected")


def test_a_lost_sign_in_is_kept_and_said_once_until_an_ask_works(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO", logger="PLANS")
    ws, since = tmp_path / "ws", datetime(2026, 12, 3, 4, 2, tzinfo=UTC)
    status.note_ask_failed(ws, CLAUDE, "Claude Code: API Error: 529 Overloaded")  # not a sign-in: nothing kept
    assert status.failing(ws, CLAUDE) is None
    status.note_ask_failed(ws, CLAUDE, LOST_CLAUDE, now=since)
    status.note_ask_failed(ws, CLAUDE, LOST_CLAUDE)  # every ask after it: no new line
    assert status.failing(ws, CLAUDE) == status.Failing(since, LOST_CLAUDE)
    warned = [r for r in caplog.records if "sign-in stopped working" in r.getMessage()]
    assert len(warned) == 1 and warned[0].levelname == "WARNING"
    status._failing.clear()  # the core started again: it is read back from its file
    assert status.failing(ws, CLAUDE) == status.Failing(since, LOST_CLAUDE)
    status.note_ask_worked(ws, CLAUDE)
    status.note_ask_worked(ws, CLAUDE)
    assert status.failing(ws, CLAUDE) is None and status.failing(ws, CODEX) is None
    back = [r for r in caplog.records if "sign-in works again" in r.getMessage()]
    assert len(back) == 1 and back[0].levelname == "INFO"
    status._failing.clear()
    assert status.failing(ws, CLAUDE) is None  # its file is gone too


def test_signing_in_again_ends_a_lost_sign_in(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    status.note_ask_failed(ws, CLAUDE, LOST_CLAUDE)
    status.note_signed_in(ws, CLAUDE)
    assert status.failing(ws, CLAUDE) is None


def test_an_ask_that_fails_to_sign_in_marks_the_tool_and_one_that_works_clears_it(fake_tools: Path) -> None:
    ws = fake_tools
    home = cli.tool_home(ws, CLAUDE)
    (home / "in").touch()  # signed in, as `claude auth status` says however long ago
    (home / "expired").touch()
    provider = PlanToolProvider(CLAUDE)
    call = PlanCall(model="opus", prompt="Review this", pictures=[], schema=None, thinking=None, timeout=30, wait=True,
                    workspace_path=ws)
    with pytest.raises(ProviderFailed, match="Failed to authenticate"):
        asyncio.run(provider.answer(call))
    lost = status.failing(ws, CLAUDE)
    assert lost is not None and "time limit" in lost.error
    [row] = [r for r in ops.health(ws) if r["id"] == "claude_code"]
    assert row["signed_in"] and row["attention"] and row["failing_since"] == lost.since.isoformat()
    assert "account" not in row and row["warn_days"] == status.WARN_DAYS
    (home / "expired").unlink()
    asyncio.run(provider.answer(call))
    assert status.failing(ws, CLAUDE) is None


def test_the_health_answer_says_when_a_sign_in_ends(fake_tools: Path) -> None:
    ws = fake_tools
    (cli.tool_home(ws, CLAUDE) / "in").touch()
    status.note_signed_in(ws, CLAUDE, at=datetime.now(UTC) - timedelta(days=28))  # 2 days left
    [row] = [r for r in ops.health(ws) if r["id"] == "claude_code"]
    assert row["signed_in"] and row["attention"] and row["failing_since"] is None
    assert datetime.fromisoformat(row["ends_at"]) - datetime.now(UTC) < timedelta(days=2, minutes=1)
    status.note_signed_in(ws, CLAUDE)  # just signed in: 30 days left
    [row] = [r for r in ops.health(ws) if r["id"] == "claude_code"]
    assert not row["attention"]
