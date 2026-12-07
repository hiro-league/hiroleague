"""The tests area's own rules (suites.py): the suites are the PC's check's, a suite's results name every failed test
with its lines and every test not run with why, the lock's versions are kept, and the report shows them."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fresh
import machines as m
import pytest
import suites

CHECK = fresh.REPO / "scripts" / "check.sh"


def test_the_suites_are_the_ones_the_pcs_check_runs() -> None:
    """Each line of suites.txt with no mark is one of check.sh's test parts: the same folders, on every core where it
    is. One with a mark runs the tests of a check part's folders that the check leaves out (the stress suite)."""
    parts = re.findall(r'"\$\{REPO_ROOT\}/scripts/run-tests\.sh" -q (-n auto )?([^\n]+)', CHECK.read_text("utf-8"))
    assert parts, "check.sh's test parts weren't found"
    check = {tuple(paths.split()): bool(every_core) for every_core, paths in parts}
    ours = {s.paths: s.every_core for s in suites.suites().values() if not s.mark}
    assert ours == check
    marked = [s for s in suites.suites().values() if s.mark]
    assert all(s.paths in check for s in marked)


def test_the_stress_suite_runs_in_the_lab_one_test_at_a_time() -> None:
    # Phase 6's stress suite (real processes) ran on no machine through the check's suites: hirocli/conftest.py
    # leaves it out unless the run asks for -m stress
    stress = suites.suites()["stress"]
    assert (stress.paths, stress.mark, stress.every_core) == (("hirocli",), "stress", False)


def junit(cases: str) -> str:
    return f'<?xml version="1.0"?><testsuites><testsuite name="pytest">{cases}</testsuite></testsuites>'


def test_a_junit_file_gives_each_failed_test_its_id_and_last_lines_and_each_skipped_its_why(tmp_path) -> None:
    xml = tmp_path / "r.xml"
    trace = "\n".join(f"line {i}" for i in range(40)) + "\nE   assert 1 == 2"
    xml.write_text(junit(
        '<testcase classname="hirocli.src.hirocli.tests.test_a" name="test_ok" file="hirocli/src/hirocli/tests/test_a.py"/>'
        '<testcase classname="hirocli.src.hirocli.tests.test_a.TestB" name="test_bad[x]" '
        f'file="hirocli/src/hirocli/tests/test_a.py"><failure message="assert 1 == 2">{trace}</failure></testcase>'
        '<testcase classname="gateway.tests.test_g" name="test_broken" file="gateway/tests/test_g.py">'
        '<error message="fixture boom">boom</error></testcase>'
        '<testcase classname="hiro-commons.tests.test_c" name="test_win" file="hiro-commons/tests/test_c.py">'
        '<skipped message="Skipped: needs Windows" type="pytest.skip"/></testcase>'), encoding="utf-8")
    got = suites.read_junit(xml)
    assert got["total"] == 4
    bad, broken = got["failed"]
    assert bad["id"] == "hirocli/src/hirocli/tests/test_a.py::TestB::test_bad[x]" and bad["kind"] == "failed"
    assert bad["lines"][-1] == "E   assert 1 == 2" and len(bad["lines"]) == suites.LINES
    assert (broken["id"], broken["kind"], broken["lines"]) == ("gateway/tests/test_g.py::test_broken", "error", ["boom"])
    assert got["skipped"] == [{"id": "hiro-commons/tests/test_c.py::test_win", "why": "needs Windows"}]
    got["not_run"] = [{"id": "x", "why": "can't pass on mac: y"}]
    assert suites.summary(got) == "1 passed, 1 failed, 1 errors, 1 skipped, 1 not run here"


def a_core(tmp_path: Path) -> Path:
    """A core's copy with one small suite: a test that passes, one that fails, one the code skips, one known."""
    pkg = tmp_path / "core" / "hiroserver" / "pkg"
    pkg.mkdir(parents=True)
    (pkg.parent / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (pkg / "test_a.py").write_text(
        "import pytest\n\n"
        "def test_ok():\n    assert True\n\n"
        "def test_bad():\n    assert 1 == 2, 'only here'\n\n"
        "@pytest.mark.skip(reason='needs a screen')\ndef test_screen():\n    pass\n\n"
        "def test_known():\n    raise SystemExit('this machine cannot')\n", encoding="utf-8")
    return tmp_path / "core"


def test_a_suite_runs_as_a_step_and_leaves_its_results_beside_its_log(tmp_path, monkeypatch, capsys) -> None:
    core = a_core(tmp_path)
    listed = tmp_path / "suites.txt"
    listed.write_text("# key|step|limit|every core|paths|mark\nsmall|small tests|60|no|pkg|\n", encoding="utf-8")
    monkeypatch.setattr(suites, "SUITES_FILE", listed)
    monkeypatch.setitem(suites.CANNOT_PASS, "linux", {"pkg/test_a.py::test_known": "no such device here"})
    log = tmp_path / "logs" / "05-small-tests.log"
    log.parent.mkdir()
    monkeypatch.setenv("STEP_LOG", str(log))
    assert suites.run_suite(core, "linux", "small") == 1  # a failed test: pytest's own exit code
    result = json.loads((tmp_path / "logs" / "05-small-tests.tests.json").read_text(encoding="utf-8"))
    assert result["summary"] == "1 passed, 1 failed, 1 skipped, 1 not run here"
    assert [f["id"] for f in result["failed"]] == ["pkg/test_a.py::test_bad"]
    assert any("only here" in line for line in result["failed"][0]["lines"])
    assert result["skipped"] == [{"id": "pkg/test_a.py::test_screen", "why": "needs a screen"}]
    assert result["not_run"] == [{"id": "pkg/test_a.py::test_known", "why": "can't pass on linux: no such device here"}]
    assert "NOT RUN pkg/test_a.py::test_known" in capsys.readouterr().out


def test_a_suite_with_a_mark_runs_only_the_tests_of_that_mark(tmp_path, monkeypatch) -> None:
    pkg = tmp_path / "core" / "hiroserver" / "pkg"
    pkg.mkdir(parents=True)
    (pkg.parent / "pytest.ini").write_text("[pytest]\nmarkers =\n    stress: real processes\n", encoding="utf-8")
    (pkg / "test_s.py").write_text(
        "import pytest\n\n@pytest.mark.stress\ndef test_load():\n    assert True\n\ndef test_quick():\n    assert True\n",
        encoding="utf-8")
    listed = tmp_path / "suites.txt"
    listed.write_text("load|load tests|60|no|pkg|stress\n", encoding="utf-8")
    monkeypatch.setattr(suites, "SUITES_FILE", listed)
    monkeypatch.setenv("STEP_LOG", str(tmp_path / "02-load-tests.log"))
    assert suites.run_suite(tmp_path / "core", "linux", "load") == 0
    result = json.loads((tmp_path / "02-load-tests.tests.json").read_text(encoding="utf-8"))
    assert (result["total"], result["summary"]) == (1, "1 passed")  # test_quick, with no mark, left out


def test_a_suite_where_no_test_ran_says_so(tmp_path, monkeypatch) -> None:
    core = tmp_path / "core"
    (core / "hiroserver").mkdir(parents=True)
    listed = tmp_path / "suites.txt"
    listed.write_text("gone|gone tests|60|no|nowhere|\n", encoding="utf-8")
    monkeypatch.setattr(suites, "SUITES_FILE", listed)
    monkeypatch.setenv("STEP_LOG", str(tmp_path / "01-gone-tests.log"))
    assert suites.run_suite(core, "windows", "gone") != 0
    result = json.loads((tmp_path / "01-gone-tests.tests.json").read_text(encoding="utf-8"))
    assert result["summary"].startswith("no test ran (exit ")


def test_a_relative_log_path_still_gets_the_results_and_unreadable_results_fail_the_step(tmp_path, monkeypatch) -> None:
    """The Mac's results folder is relative ("hiro-test/results") while pytest runs in hiroserver/: the first Mac
    run's JUnit files landed there, and its suites passed with nothing read."""
    core = a_core(tmp_path)
    listed = tmp_path / "suites.txt"
    listed.write_text("small|small tests|60|no|pkg/test_a.py::test_ok|\n", encoding="utf-8")
    monkeypatch.setattr(suites, "SUITES_FILE", listed)
    (tmp_path / "results" / "logs").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STEP_LOG", "results/logs/03-small-tests.log")
    assert suites.run_suite(core, "mac", "small") == 0
    result = json.loads((tmp_path / "results" / "logs" / "03-small-tests.tests.json").read_text(encoding="utf-8"))
    assert result["summary"] == "1 passed"

    def gone(_xml: Path) -> dict:
        raise OSError("gone")

    monkeypatch.setattr(suites, "read_junit", gone)
    assert suites.run_suite(core, "mac", "small") == 1  # pytest passed, but nothing says what ran


def test_a_suite_outside_a_step_or_unknown_stops_with_words(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("STEP_LOG", raising=False)
    with pytest.raises(SystemExit, match="No suite 'nope'"):
        suites.run_suite(tmp_path, "linux", "nope")
    with pytest.raises(SystemExit, match="STEP_LOG isn't set"):
        suites.run_suite(tmp_path, "linux", "hirocli")


def lock(path: Path, versions: dict[str, str], needs: dict[str, list[str]] | None = None) -> Path:
    """A uv.lock's packages: their versions, and what each needs."""
    needs = needs or {}
    text = ""
    for n, v in versions.items():
        text += f'[[package]]\nname = "{n}"\nversion = "{v}"\n'
        if n in needs:
            text += "dependencies = [" + ", ".join(f'{{ name = "{d}" }}' for d in needs[n]) + "]\n"
        text += "\n"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_machines_lock_keeps_the_pcs_versions_but_those_allowed(tmp_path, capsys) -> None:
    pc = lock(tmp_path / "pc.lock", {"torch": "2.12.0", "httpx": "0.28.1"})
    assert suites.compare_locks(pc, lock(tmp_path / "same.lock", {"torch": "2.12.0", "httpx": "0.28.1"}), set()) == 0
    mac = lock(tmp_path / "mac.lock", {"torch": "2.2.2", "httpx": "0.28.1"})
    assert suites.compare_locks(pc, mac, set()) == 1
    assert "DIFFERS: torch 2.12.0 → 2.2.2" in capsys.readouterr().out
    assert suites.compare_locks(pc, mac, {"torch"}) == 0
    assert suites.compare_locks(pc, lock(tmp_path / "more.lock", {"torch": "2.12.0"}), set()) == 1  # one gone


def test_an_allowed_version_brings_its_own_dependencies_but_nothing_else(tmp_path, capsys) -> None:
    """The first Intel Mac run: torch 2.2.2 brought NVIDIA's packages (for Linux, in the lock for every system), and
    onnxruntime 1.23.2 coloredlogs, which needs humanfriendly."""
    pc = lock(tmp_path / "pc.lock", {"hirocli": "0.3.0", "torch": "2.12.0", "onnxruntime": "1.26.0"},
              {"hirocli": ["torch", "onnxruntime"]})
    mac = lock(tmp_path / "mac.lock",
               {"hirocli": "0.3.0", "torch": "2.2.2", "onnxruntime": "1.23.2", "nvidia-cudnn-cu12": "8.9.2.26",
                "coloredlogs": "15.0.1", "humanfriendly": "10.0"},
               {"hirocli": ["torch", "onnxruntime"], "torch": ["nvidia-cudnn-cu12"], "onnxruntime": ["coloredlogs"],
                "coloredlogs": ["humanfriendly"]})
    assert suites.compare_locks(pc, mac, {"torch", "onnxruntime"}) == 0
    assert "needed only by those asked for: humanfriendly (none) → 10.0" in capsys.readouterr().out
    # a new package something else needs too is a real difference
    more = lock(tmp_path / "more.lock", {"hirocli": "0.3.0", "torch": "2.2.2", "onnxruntime": "1.26.0",
                                         "coloredlogs": "15.0.1"},
                {"hirocli": ["torch", "onnxruntime", "coloredlogs"], "torch": ["coloredlogs"]})
    assert suites.compare_locks(pc, more, {"torch"}) == 1


def suite_step(tmp_path: Path, machine: str, name: str, failed: list[str], skipped: list[tuple[str, str]]) -> None:
    """A machine's results folder as the tests area leaves it: its steps, a suite's log and its results."""
    results = tmp_path / machine / "results"
    (results / "logs").mkdir(parents=True, exist_ok=True)
    (results / "steps.txt").write_text(f"tests|{name}|{'no' if failed else 'yes'}|40|exit 1|logs/07-x.log\n",
                                       encoding="utf-8")
    data = {"total": 10, "failed": [{"id": f, "kind": "failed", "message": "m", "lines": ["E   assert 1 == 2"]}
                                    for f in failed],
            "skipped": [{"id": i, "why": w} for i, w in skipped], "not_run": []}
    data["summary"] = suites.summary(data)
    (results / "logs" / "07-x.tests.json").write_text(json.dumps(data), encoding="utf-8")


def test_the_report_names_each_failed_test_with_its_systems_and_lines_and_each_test_not_run(tmp_path) -> None:
    suite_step(tmp_path, "mac", "hirocli tests", ["hirocli/t.py::test_x"], [("hirocli/t.py::test_w", "needs Windows")])
    suite_step(tmp_path, "debian-13", "hirocli tests", [], [])
    results = {}
    for name in ("mac", "debian-13"):
        steps = fresh.read_steps(tmp_path / name / "results" / "steps.txt", "results")
        results[name] = fresh.machine_result(m.MACHINES[name], ("tests",), [steps])
    assert results["mac"]["steps"][0]["detail"] == "8 passed, 1 failed, 1 skipped"  # the suite's words, not "exit 1"
    info = {"run": "20261128-100000-mac", "dir": str(tmp_path), "areas": ["tests"], "commit": "abc1234",
            "started_at": "2026-11-28T18:10:00+02:00", "cache": True}
    text = fresh.report(info, results)
    assert "product failure: 1 of 1 steps (hirocli tests); tests: 8 passed, 1 failed, 1 not run |" in text
    assert "| passed (1 steps); tests: 10 passed |" in text
    assert "| `hirocli/t.py::test_x` | hirocli tests | mac |" in text  # one system only: it shows
    assert "### mac: `hirocli/t.py::test_x` (failed)\n\n```text\nE   assert 1 == 2\n```" in text
    assert "- **mac** · hirocli tests: needs Windows (1)\n  - `hirocli/t.py::test_w`" in text
    assert "## The test suites" in fresh.machine_md(results["mac"], "abc1234")


def test_a_suites_unreadable_results_are_said_in_its_step(tmp_path) -> None:
    (tmp_path / "logs").mkdir()
    (tmp_path / "steps.txt").write_text("tests|hirocli tests|no|3|exit 1|logs/01-x.log\n", encoding="utf-8")
    (tmp_path / "logs" / "01-x.tests.json").write_text("{cut off", encoding="utf-8")
    (step,) = fresh.read_steps(tmp_path / "steps.txt", "results")
    assert step.detail.startswith("exit 1; its tests' results unreadable (01-x.tests.json: JSONDecodeError")
