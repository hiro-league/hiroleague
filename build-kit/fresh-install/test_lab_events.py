"""The lab's events for CodeHiro's Lab page (lab_events.py): what a run, a machine and a step send, secrets out."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fresh
import lab_events as ev
from test_fresh import INSTALL, PROBE, _a_run, _write


def _events(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_a_secret_in_a_log_line_is_hidden_and_the_rest_of_the_line_stays() -> None:
    lines = {
        "api_key=abc123def456": "api_key=[hidden]",
        '{"access_token": "eyJhbGciOi.x.y", "user": "maro"}': '{"access_token": "[hidden]", "user": "maro"}',
        "Authorization: Bearer abcdefgh12345678": "Authorization: Bearer [hidden]",
        "curl -H 'X-Work-Key: 9f8e7d6c5b4a'": "curl -H 'X-Work-Key: [hidden]'",
        "using sk-ant-abcdefghijklmnopqrstuvwxyz": "using [hidden]",
        "the core at 02809f9d, exit 1 after 12 s": "the core at 02809f9d, exit 1 after 12 s",
    }
    for line, hidden in lines.items():
        assert ev.hide_secrets(line) == hidden


def test_a_step_start_and_end_said_by_the_machine_are_read_and_any_other_line_is_not() -> None:
    assert ev.parse_marker("##lab|start|install|Hello|Hello 0.1.0 install\n") == {
        "phase": "start", "area": "install", "group": "Hello", "name": "Hello 0.1.0 install"}
    assert ev.parse_marker("##lab|end|machine||the clock is right|yes|1|as expected\r\n") == {
        "phase": "end", "area": "machine", "group": "", "name": "the clock is right", "ok": "yes", "seconds": 1,
        "detail": "as expected"}
    for line in ("PASS uv  exit 0", "##lab|end|install|Hello|cut off|y", "##lab|start|install"):
        assert ev.parse_marker(line) is None


def test_a_step_line_carries_its_group_and_an_older_line_without_one_has_none(tmp_path) -> None:
    _write(tmp_path, "install|uv|yes|3|exit 0|logs/02-uv.log|The core", "install|Hello 0.1.0 install|yes|9|exit 0|logs/04.log")
    steps = fresh.read_steps(tmp_path / "steps.txt", "results")
    assert [(s.step, s.group) for s in steps] == [("uv", "The core"), ("Hello 0.1.0 install", "")]


def test_a_machines_steps_reach_the_lab_live_and_its_end_carries_every_step_with_a_failed_ones_log(
        tmp_path, monkeypatch) -> None:
    out = tmp_path / "events.jsonl"
    monkeypatch.setattr(ev, "current", ev.Events("20261128-100000-linux", out))

    def machine(results: Path) -> None:
        failed = INSTALL[0].replace("|yes|", "|no|") + "|The core"
        _write(results, PROBE, failed, *(line + "|The core" for line in INSTALL[1:]))
        (results / "logs" / "02-uv.log").write_text("installing uv\nHIRO_TOKEN=abcdef123456 refused\n", encoding="utf-8")

    r, machine_row, _ = _a_run(tmp_path, monkeypatch, machine)
    fresh.run_machine(r, machine_row)
    events = _events(out)
    assert all(e["run"] == "20261128-100000-linux" for e in events)
    # Its host's memory, read as it took its turn, then its run
    assert [(e["step"], e["state"]) for e in events[:2]] == [("lab-machine", "memory"), ("lab-machine", "running")]
    assert events[0]["host_keeps_mb"] == 0 and events[1]["waited_s"] == 0
    # The runner's own check after the machine ran sits at its end
    start, end = (e for e in events if e["step"] == "lab-step")
    assert (start["phase"], end["phase"], end["stage"], end["outcome"]) == ("start", "end", "end", "passed")
    (done,) = (e for e in events if e["step"] == "lab-machine" and e["phase"] == "end")
    assert [(s["stage"], s["group"], s["step"], s["outcome"]) for s in done["steps"]] == [
        ("probe", "", "the clock is right", "passed"), ("install", "The core", "uv", "product failure"),
        ("install", "The core", "core (uv tool install)", "passed"),
        ("install", "The core", "Hello 0.1.0 install", "passed"),
        ("end", "", "the run reached its end in the machine", "passed")]
    assert done["steps"][1]["tail"] == "installing uv\nHIRO_TOKEN=[hidden] refused"
    assert done["steps"][0]["tail"] == "" and done["outcome"] == "ran" and done["first_try"] is None


def test_the_machine_says_its_steps_as_they_run_and_its_other_lines_stay_its_output(tmp_path, capsys) -> None:
    out = tmp_path / "events.jsonl"
    events = ev.Events("r", out)
    part = fresh.Part(tmp_path, tmp_path / "results", machine="mac", attempt=2)
    part.inside()
    said = ("print('##lab|start|install|Hello|Hello 0.1.0 install'); print('FAIL Hello 0.1.0 install  exit 1'); "
            "print('##lab|end|install|Hello|Hello 0.1.0 install|no|9|exit 1')")
    token = fresh._part.set(part)
    old, ev.current = ev.current, events
    try:
        assert fresh.stream([sys.executable, "-c", said]) == 0
    finally:
        ev.current = old
        fresh._part.reset(token)
    assert capsys.readouterr().out.strip() == "FAIL Hello 0.1.0 install  exit 1"
    start, end = _events(out)
    assert (start["phase"], start["machine"], start["attempt"], start["stage"], start["group"]) == (
        "start", "mac", 2, "install", "Hello")
    assert (end["outcome"], end["seconds"], end["detail"]) == ("product failure", 9, "exit 1")


def test_a_machines_end_too_long_for_one_event_drops_its_longest_tails_first() -> None:
    steps = [{"step": f"s{i}", "tail": "x" * 9000} for i in range(5)] + [{"step": "short", "tail": "the end"}]
    fitted = ev.fit({"machine": "mac", "steps": steps, "first_try": None})
    assert len(json.dumps(fitted)) <= ev.MAX_CHARS
    assert fitted["steps"][-1]["tail"] == "the end"
    assert sum(s["tail"].startswith("(its log's last lines were left out") for s in fitted["steps"]) >= 2


def test_nothing_is_sent_outside_a_run() -> None:
    assert ev.current is None
    ev.send(ev.RUN, "start")  # no run: nothing written, nothing raised


def test_a_hosts_own_steps_in_the_machines_results_are_its_set_up_and_its_end_by_where_they_ran(tmp_path) -> None:
    # simone-vm.sh: its steps before the run inside first, those after it last; theirs have no log of their own
    results = tmp_path / "results"
    _write(results, "machine|the machine made and started|yes|30|as expected|", PROBE,
           "install|uv|yes|3|exit 0|logs/02-uv.log|The core", "machine|the results copied out|yes|2|as expected|",
           "install|Simone resolves x.local|yes|0|as expected|logs/99-x.log", "machine|the machine removed|yes|0|as expected|")
    part = fresh.Part(tmp_path, results)
    part.inside()
    assert [(s.step, s.stage) for s in part.all_steps()] == [
        ("the machine made and started", "setup"), ("the clock is right", "probe"), ("uv", "install"),
        ("the results copied out", "end"), ("Simone resolves x.local", "install"), ("the machine removed", "end")]


def test_a_hosts_own_live_step_says_where_it_sits_and_its_failure_is_a_machine_fault() -> None:
    line = ev.parse_marker("##lab|end|end||the results copied out|no|2|exit 1")
    assert line is not None
    assert (ev.inside_stage(line["area"]), ev.outcome_of(line["area"], line["ok"])) == ("end", "machine fault")
    assert (ev.inside_stage("setup"), ev.inside_stage("machine"), ev.inside_stage("install")) == ("setup", "probe", "install")
