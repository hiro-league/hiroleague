"""The PC's helper for CodeHiro's asks: up and down (an environment 0 to 9, known server names), and the doc audit."""

import pytest

import relay


@pytest.mark.parametrize("ask, want", [
    ({"verb": "up", "env": 1}, ("up", 1, [])),
    ({"verb": "down", "env": 0, "servers": []}, ("down", 0, [])),
    ({"verb": "up", "env": 2, "servers": ["homehiro-api", "core"]}, ("up", 2, ["homehiro-api", "core"])),
    ({"verb": "up", "env": 3, "servers": ["codehiro"]}, ("up", 3, ["codehiro"])),
    ({"verb": "down", "env": 5, "servers": ["core-admin"]}, ("down", 5, ["core-admin"])),
    ({"verb": "down", "env": 9, "servers": ["core-admin"]}, ("down", 9, ["core-admin"])),
])
def test_a_known_ask_passes(ask, want):
    assert relay.check(ask) == want


@pytest.mark.parametrize("ask", [
    {"verb": "deploy", "env": 0}, {"verb": "up", "env": 10}, {"verb": "up", "env": "1"},
    {"verb": "up", "env": 1, "servers": ["nope"]}, {"verb": "up", "env": 1, "servers": ["core&calc"]},
    {"verb": "up", "env": 1, "servers": "core"}, {},
])
def test_anything_else_is_refused(ask):
    with pytest.raises(relay.Refused):
        relay.check(ask)


def test_a_refused_ask_runs_nothing_and_is_logged(tmp_path, monkeypatch):
    monkeypatch.setattr(relay, "LOG", tmp_path / "relay.log")
    started = []
    monkeypatch.setattr(relay.subprocess, "Popen", lambda *a, **k: started.append(a))
    assert relay.run({"verb": "deploy", "env": 0}) is False and not started
    assert "refused" in (tmp_path / "relay.log").read_text(encoding="utf-8")
    assert relay.run({"verb": "up", "env": 1, "servers": ["core"]}) is True
    [(cmd,)] = started
    assert cmd[cmd.index("cmd") + 2:cmd.index("&")] == [str(relay.LAUNCHER), "up", "1", "core"]


def test_changes_are_said_for_made_environments_only_when_they_differ(tmp_path, monkeypatch):
    monkeypatch.setattr(relay.hw, "ROOT", tmp_path)
    monkeypatch.setattr(relay.hw, "TASKS", tmp_path / "tasks")
    (tmp_path / "env2" / "hiroleague" / ".git").mkdir(parents=True)  # env2 is made; env1, env3 to env9 aren't
    found = {0: ["codehiro"], 2: []}
    left = {0: [], 2: []}
    monkeypatch.setattr(relay.hw, "changed_repos", lambda env, tasks: found[env])
    monkeypatch.setattr(relay.hw, "leftovers", lambda env, tasks: left[env])
    monkeypatch.setattr(relay.hw.data, "read_source", lambda hw, env: None)
    monkeypatch.setattr(relay.hw.data, "live_copy_list", lambda hw: [])
    monkeypatch.setattr(relay.hw.data, "secret_states", lambda hw, lists: {})
    monkeypatch.setattr(relay.hw.data, "load", lambda root: {})
    sent = []
    monkeypatch.setattr(relay.hw, "event", lambda **e: sent.append((e["env"], e["step"], e["repos"], e["leftovers"])))
    said = relay.changes({})
    assert sent == [(0, "changes", ["codehiro"], []), (2, "changes", [], [])]
    sent.clear()
    found[2] = ["homehiro"]
    said = relay.changes(said)
    assert sent == [(2, "changes", ["homehiro"], [])]  # env0 is as it was said
    sent.clear()
    left[2] = [{"repo": "nethiro", "what": "1 uncommitted file"}]
    relay.changes(said)
    assert sent == [(2, "changes", ["homehiro"], [{"repo": "nethiro", "what": "1 uncommitted file"}])]


def test_env0s_unlisted_files_are_said_when_they_change_and_its_sizes_every_hour(monkeypatch):
    found = [{"group": "homehiro", "names": ["tts-cache"]}]
    monkeypatch.setattr(relay.hw.data, "load", lambda root: {})
    monkeypatch.setattr(relay.hw.data, "survey", lambda hw, lists, place, measure=True: {
        "unlisted": list(found), **({"sizes": {"homehiro": {"homehiro.db": 5}}} if measure else {})})
    clock = [10_000.0]
    monkeypatch.setattr(relay.time, "monotonic", lambda: clock[0])
    sent = []
    monkeypatch.setattr(relay.hw, "event", lambda **e: sent.append((e["step"], e["place"], e["unlisted"], e["sizes"])))
    said, at = relay.drift(None, 0.0)
    assert sent == [("copy-lists", "env0", [{"group": "homehiro", "names": ["tts-cache"]}], {"homehiro": {"homehiro.db": 5}})]
    sent.clear()
    clock[0] += 600
    said, at = relay.drift(said, at)
    assert sent == []  # as it was said, and not an hour yet
    found.clear()
    said, at = relay.drift(said, at)
    assert [e[2] for e in sent] == [[]]  # listed now: said, so Sweep clears it
    sent.clear()
    clock[0] += 3600
    relay.drift(said, at)
    assert len(sent) == 1  # the hour's sizes


def test_a_column_named_like_a_secret_in_env0_is_said_as_soon_as_it_shows(monkeypatch):
    found = {}
    monkeypatch.setattr(relay.hw.data, "load", lambda root: {})
    monkeypatch.setattr(relay.hw.data, "survey", lambda hw, lists, place, measure=True: {
        "unlisted": [], "sizes": {}, **({"undecided": dict(found)} if found else {})})
    monkeypatch.setattr(relay.time, "monotonic", lambda: 10_000.0)
    sent = []
    monkeypatch.setattr(relay.hw, "event", lambda **e: sent.append(e.get("undecided")))
    said, at = relay.drift(None, 0.0)
    said, at = relay.drift(said, at)
    assert sent == [None]
    found["codehiro/reports.db"] = ["websession.core_token"]
    relay.drift(said, at)
    assert sent == [None, {"codehiro/reports.db": ["websession.core_token"]}]


@pytest.mark.parametrize("ask, want", [
    ({"verb": "refresh"}, ("refresh", 0, ["refresh-data", "--now"])),
    ({"verb": "fetch", "env": 3}, ("fetch", 0, ["refresh-data"])),  # always env0's: a stray env is ignored
    ({"verb": "apply", "stamp": "2026-11-16_0015"}, ("apply", 0, ["refresh-data", "--apply", "2026-11-16_0015"])),
    ({"verb": "data", "env": 2, "source": "vanilla"}, ("data", 2, ["data", "2", "vanilla"])),
    ({"verb": "data", "env": 1, "source": "live:2026-11-16_0015"}, ("data", 1, ["data", "1", "live:2026-11-16_0015"])),
    ({"verb": "switch", "env": 2, "preset": "ai", "changes": {"ha": "real"}},
     ("switch", 2, ["switch", "2", "--preset", "AI", "--set", "ha=real", "--restart"])),
    ({"verb": "switch", "env": 2, "preset": "Safe", "sign_in": "off"},
     ("switch", 2, ["switch", "2", "--preset", "Safe", "--sign-in", "off", "--restart"])),
    ({"verb": "switch", "env": 2, "preset": "Safe", "sign_in": "as", "person": "p-7_a"},
     ("switch", 2, ["switch", "2", "--preset", "Safe", "--as", "p-7_a", "--restart"])),
    ({"verb": "preset-save", "name": "HA real", "preset": "Safe", "changes": {"ha": "real"}},
     ("preset-save", 0, ["preset", "save", "HA real", "--preset", "Safe", "--set", "ha=real"])),
])
def test_a_data_menus_ask_becomes_its_hiro_work_command(ask, want):
    assert relay.check_data(ask) == want


@pytest.mark.parametrize("ask", [
    {"verb": "apply", "stamp": "; rm -rf"},
    {"verb": "data", "env": 0, "source": "vanilla"},  # env0's data comes from live only
    {"verb": "data", "env": 2, "source": "prod"},
    {"verb": "data", "env": 2, "source": "env0 & calc"},
    {"verb": "switch", "env": 0, "preset": "Safe"},  # env0 is Michel's own
    {"verb": "switch", "env": 2, "preset": "Nope"},
    {"verb": "switch", "env": 2, "preset": "Safe", "sign_in": "as"},  # as nobody
    {"verb": "switch", "env": 2, "preset": "Safe", "sign_in": "as", "person": "x; rm"},  # not an id
    {"verb": "switch", "env": 2, "preset": "Safe", "sign_in": "maybe"},
    {"verb": "switch", "env": 2, "preset": "Safe", "changes": {"mqtt": "real"}},  # a mode MQTT can't take
    {"verb": "preset-save", "name": "x\" & calc", "preset": "Safe"},
    {"verb": "preset-remove", "name": "Safe & calc"},
])
def test_a_data_ask_out_of_bounds_is_refused(ask):
    with pytest.raises(relay.Refused):
        relay.check_data(ask)


def test_it_asks_codehiro_beside_the_events_it_sends():
    assert relay.URL.endswith("/api/work/asks/next")


def test_the_audit_ask_opens_claude_on_the_skill_in_env0s_hiro_docs(tmp_path, monkeypatch):
    monkeypatch.setattr(relay, "LOG", tmp_path / "relay.log")
    started = []
    monkeypatch.setattr(relay.subprocess, "Popen", lambda *a, **k: started.append(a))
    assert relay.run({"verb": "audit", "env": 3, "servers": ["anything"]}) is True  # an audit ask takes nothing else
    [(cmd,)] = started
    assert cmd[cmd.index("-w") + 1] == "hiro-audit"
    assert cmd[cmd.index("-d") + 1] == str(relay.AUDIT_DIR) and relay.AUDIT_DIR.name == "hiro-docs"
    assert cmd[-3:] == ["/k", relay.claude(), "/hiro-doc-audit"]


def test_the_usage_asks_collect_in_the_background_and_open_claude_on_the_analysis(tmp_path, monkeypatch):
    monkeypatch.setattr(relay, "LOG", tmp_path / "relay.log")
    monkeypatch.setattr(relay.hw, "LOGS", tmp_path)
    started = []
    monkeypatch.setattr(relay.subprocess, "Popen", lambda *a, **k: started.append(a))
    assert relay.run({"verb": "usage", "env": 4}) is True
    assert relay.run({"verb": "usage-analysis"}) is True
    (collect,), (analyse,) = started
    assert collect[-1].endswith("usage.py")
    assert analyse[analyse.index("-w") + 1] == "hiro-usage" and analyse[-1] == "/hiro-usage-analysis"


@pytest.fixture
def record(tmp_path, monkeypatch):
    """The helper's record and log in the test's folder; returns a writer of the record."""
    monkeypatch.setattr(relay, "PID", tmp_path / "relay.pid")
    monkeypatch.setattr(relay, "LOG", tmp_path / "relay.log")

    def write(pid: int) -> float:
        relay.PID.write_text(str(pid), encoding="utf-8")
        return relay.PID.stat().st_mtime
    return write


def said() -> str:
    return relay.LOG.read_text(encoding="utf-8") if relay.LOG.exists() else ""


def test_no_record_means_no_other_helper(record):
    assert relay.other_helper() is None and said() == ""


def test_a_record_of_a_process_that_ended_is_said_and_passed(record, monkeypatch):
    import deploy
    record(4242)
    monkeypatch.setattr(deploy, "alive", lambda pid: False)
    assert relay.other_helper() is None
    assert "process 4242) no longer runs" in said()


def test_a_number_another_program_took_after_a_reboot_isnt_a_helper(record, monkeypatch):
    import deploy
    written = record(4242)
    monkeypatch.setattr(deploy, "alive", lambda pid: True)
    monkeypatch.setattr(relay, "started_at", lambda pid: written + 60)  # started after the record: not the helper
    assert relay.other_helper() is None
    assert "started after the record" in said()


def test_a_helper_that_runs_keeps_a_second_from_starting_and_says_so(record, monkeypatch):
    import deploy
    written = record(4242)
    monkeypatch.setattr(deploy, "alive", lambda pid: True)
    monkeypatch.setattr(relay, "started_at", lambda pid: written - 5)
    assert relay.other_helper() == 4242
    assert "not started: another helper runs (process 4242)" in said()


@pytest.mark.skipif(relay.os.name != "nt", reason="GetProcessTimes is Windows'")
def test_started_at_reads_this_process_start():
    began = relay.started_at(relay.os.getpid())
    assert began is not None and relay.time.time() - 86400 < began <= relay.time.time()


def test_the_scheduled_tasks_start_says_nothing_when_a_helper_runs(record, monkeypatch):
    import deploy
    written = record(4242)
    monkeypatch.setattr(deploy, "alive", lambda pid: True)
    monkeypatch.setattr(relay, "started_at", lambda pid: written - 5)
    assert relay.serve(revive=True) == 0
    assert said() == ""


def test_an_error_nobody_expected_is_logged_once_with_its_traceback_and_the_helper_goes_on(record, monkeypatch):
    calls = []

    def asks() -> None:
        calls.append(1)
        if len(calls) <= 2:
            raise KeyError("verb")

    helper = relay.Helper()
    monkeypatch.setattr(helper, "take_asks", asks)
    monkeypatch.setattr(helper, "look_changes", lambda: None)
    monkeypatch.setattr(helper, "look_drift", lambda: None)
    monkeypatch.setattr(helper, "look_usage", lambda: None)
    for _ in range(3):
        helper.once()  # never raises
    log = said()
    assert len(calls) == 3
    assert log.count("CodeHiro's asks failed") == 1  # the same error twice: said once
    assert "Traceback" in log and "KeyError: 'verb'" in log
    assert "CodeHiro's asks works again" in log


def test_the_helpers_end_is_logged_with_its_reason(record, monkeypatch):
    monkeypatch.setattr(relay.faulthandler, "enable", lambda f: None)

    def broken(revive: bool) -> int:
        raise RuntimeError("the disk went away")

    monkeypatch.setattr(relay, "serve", broken)
    with pytest.raises(RuntimeError):
        relay.run_logged()
    assert "stopped (RuntimeError)" in said() and "the disk went away" in said()
