"""The fresh-install tools' own rules: the Sandbox's configuration, WSL's paths (fresh.py), what a log may hold (read_logs.py)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path, PureWindowsPath

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))

import fresh
import python_mirror
import pytest
import read_logs


def test_the_sandbox_maps_the_bundle_read_only_and_the_results_writable_and_runs_the_script() -> None:
    root = ET.fromstring(fresh.wsb(PureWindowsPath(r"C:\runs\a\bundle"), PureWindowsPath(r"C:\runs\a\results")))
    folders = {f.findtext("SandboxFolder"): (f.findtext("HostFolder"), f.findtext("ReadOnly"))
               for f in root.iter("MappedFolder")}
    assert folders == {fresh.SANDBOX_BUNDLE: (r"C:\runs\a\bundle", "true"),
                       fresh.SANDBOX_RESULTS: (r"C:\runs\a\results", "false")}
    command = root.findtext("LogonCommand/Command")
    assert f"{fresh.SANDBOX_BUNDLE}\\run-windows.ps1" in command and f"-Results {fresh.SANDBOX_RESULTS}" in command
    assert root.findtext("Networking") == "Enable"  # uv, Python, the packages, WinSW and Caddy come from the internet


@pytest.mark.parametrize(("branch", "task"), [("task/https-build", "https-build"), ("dev", None), ("", None)])
def test_a_run_says_the_task_whose_branch_it_tests(branch, task, monkeypatch) -> None:
    said = subprocess.CompletedProcess([], 0, stdout=f"{branch}\n")
    monkeypatch.setattr(fresh.subprocess, "run", lambda *_a, **_k: said)
    assert fresh.task_here() == task


def test_a_windows_path_is_where_wsl_mounts_it() -> None:
    assert fresh.to_linux(PureWindowsPath(r"C:\hiro\test-packages\fresh\runs\x")) == "/mnt/c/hiro/test-packages/fresh/runs/x"
    assert fresh.to_linux(PureWindowsPath(r"D:\a")) == "/mnt/d/a"



def _problems(*messages: str) -> str:
    return json.dumps({"groups": [{"level": "WARNING", "area": "X", "messages": list(messages)}]})


def test_the_problems_the_run_causes_on_purpose_pass_and_any_other_fails() -> None:
    on_purpose = _problems("⚠️ Upgrade refused — Hello stays on 0.1.0: Its trial step failed: RuntimeError: 0.1.2: this "
                           "migration fails on purpose.", "❌ No chat LLM configured — replies will be canned fallbacks")
    assert read_logs.problems(on_purpose) == []
    other = _problems("⚠️ Site names — avahi-publish isn't installed here, so names aren't announced on the LAN.")
    assert read_logs.problems(other) == [("WARNING X: ⚠️ Site names — avahi-publish isn't installed here, so names "
                                          "aren't announced on the LAN.")]


def test_a_traceback_passes_only_when_the_run_caused_it() -> None:
    expected = "hiro[9]: Traceback (most recent call last):\nhiro[9]:   File x\nhiro[9]: RuntimeError: 0.1.2: this migration fails on purpose"
    assert read_logs.service(expected) == []
    crash = "Traceback (most recent call last):\n  File x\nImportError: DLL load failed while importing _pydantic_core"
    assert len(read_logs.service(crash)) == 2  # the traceback and the failed load, each named


def _mirror(tmp_path: Path, monkeypatch) -> tuple[str, list[str]]:
    fetched: list[str] = []

    def fake_fetch(url: str, target: Path) -> None:  # stands in for GitHub
        fetched.append(url)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"python build")

    monkeypatch.setattr(python_mirror.Mirror, "_fetch", staticmethod(fake_fetch))
    python_mirror.Mirror.folder = tmp_path
    server = python_mirror.ThreadingHTTPServer(("127.0.0.1", 0), python_mirror.Mirror)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}", fetched


def test_the_python_mirror_downloads_a_build_once_then_serves_it_from_disk(tmp_path, monkeypatch) -> None:
    base, fetched = _mirror(tmp_path, monkeypatch)
    for _ in range(2):
        with urllib.request.urlopen(f"{base}/20260211/cpython-3.12.12.tar.gz") as r:
            assert r.read() == b"python build"
    assert fetched == [f"{python_mirror.UPSTREAM}/20260211/cpython-3.12.12.tar.gz"]


@pytest.mark.parametrize("path", ["/../secret/x", "/one-part", "/a/b/c", "/a/.."])
def test_the_python_mirror_refuses_any_other_path(tmp_path, monkeypatch, path) -> None:
    base, fetched = _mirror(tmp_path, monkeypatch)
    with pytest.raises(urllib.error.HTTPError) as refused:
        urllib.request.urlopen(base + path)
    assert refused.value.code == 404 and fetched == []


# The pinned downloads: what the core downloads on a fresh machine, preloaded where it looks first


def test_the_preloaded_files_are_the_ones_the_core_pins() -> None:
    from hiro_commons.winsw_service import WINSW_SHA256, WINSW_URL

    from hirocli import caddy_release

    windows = dict(fresh.pinned_downloads("windows"))
    assert windows[WINSW_URL] == WINSW_SHA256
    archive, sha256 = caddy_release.ARCHIVES[("windows", "amd64")]
    assert windows[f"{caddy_release.RELEASE_URL}/{archive}"] == sha256
    (linux,) = fresh.pinned_downloads("linux")
    assert linux[0].endswith("_linux_amd64.tar.gz")


def test_the_bundle_gets_each_file_under_the_name_the_core_looks_for(tmp_path, monkeypatch) -> None:
    from hiro_commons import fetch

    from hirocli import cpp_runtime

    fetched = []

    def fake_fetch(url, dest, sha256):
        fetched.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"pinned")
        return True

    monkeypatch.setattr(fetch, "fetch_checked", fake_fetch)
    kept = tmp_path / "downloads"
    kept.mkdir()
    (kept / cpp_runtime.INSTALLER).write_bytes(b"kept from an earlier run")  # never downloaded again
    fresh.fill_downloads(kept, tmp_path / "bundle" / "downloads", "windows")
    names = sorted(p.name for p in (tmp_path / "bundle" / "downloads").iterdir())
    assert names == sorted([fetch.shared_name(url, sha) for url, sha in fresh.pinned_downloads("windows")]
                           + [cpp_runtime.INSTALLER])
    assert len(fetched) == 2


# One run, picked: a machine's part of a run (fresh.py's run_machine), its three outcomes, its second try, the report

PROBE = "machine|the clock is right|yes|1|as expected|logs/01-the-clock-is-right.log"
INSTALL = ["install|uv|yes|3|exit 0|logs/02-uv.log", "install|core (uv tool install)|yes|40|exit 0|logs/03-core.log",
           "install|Hello 0.1.0 install|yes|9|exit 0|logs/04-hello.log"]


def _write(results: Path, *lines: str, finished: bool = True) -> None:
    """What a machine's run script leaves in its results folder (steps.sh, steps.ps1)."""
    (results / "logs").mkdir(parents=True, exist_ok=True)
    (results / "steps.txt").write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    if finished:
        (results / "finished").write_text("done\n", encoding="utf-8")


def _machine_run(*tries):
    """A stand-in for a machine's run (fresh.run_linux): each try writes what its machine would, then the runner's own
    end check, as the real ones do."""
    left = iter(tries)

    def machine_run(r, areas, part):
        part.results.mkdir(parents=True, exist_ok=True)
        part.inside()
        next(left)(part.results)
        part.end_check("the machine")

    return machine_run


def _a_run(tmp_path: Path, monkeypatch, *tries, keep: bool = False, wait_s: float = 60, areas=("install",)):
    import machines as m

    host = m.Host("the test host", str(tmp_path / "leases"), reserve_mb=0)
    machine = m.Machine("linux", "a test machine", host, 0, kind="wsl", core_name="hirofresh-test")
    monkeypatch.setattr(fresh, "run_linux", _machine_run(*tries))
    made_fresh: list[str] = []
    monkeypatch.setattr(m, "make_fresh", lambda machine, run: made_fresh.append(run))
    run_dir = tmp_path / "runs" / "20261128-100000-linux"
    run_dir.mkdir(parents=True)
    r = fresh.Run(run_dir.name, run_dir, tmp_path, run_dir / "bundle", None, keep, wait_s, True, areas, "abc1234")
    return r, machine, made_fresh


def test_a_failed_step_is_a_machine_fault_or_a_product_failure_by_where_it_sits(tmp_path) -> None:
    _write(tmp_path, "machine|the package cache answers|no|30|see its log|logs/01-cache.log",
           "install|uv|no|600|ended at its time limit (600 s)|logs/02-uv.log",
           "install|core (uv tool install)|skip|0|uv didn't install|", "install|cut off|n")
    steps = fresh.read_steps(tmp_path / "steps.txt", "results")
    assert [(s.step, s.outcome) for s in steps] == [("the package cache answers", fresh.MACHINE_FAULT),
                                                    ("uv", fresh.PRODUCT_FAILURE),
                                                    ("core (uv tool install)", fresh.SKIPPED)]  # the cut line left out
    assert steps[1].log == "results/logs/02-uv.log" and steps[2].log == "output.log"


def test_a_suite_the_tests_area_never_reached_is_a_failure_not_a_pass() -> None:
    import suites

    names = [x.step for x in suites.suites().values()]
    ran = [fresh.Step("tests", "test environment (uv sync)", fresh.PASSED, 9, "exit 0", "results/logs/10.log"),
           fresh.Step("tests", names[0], fresh.PASSED, 60, "exit 0", "results/logs/11.log")]
    left = fresh.suites_left_out(ran)
    assert [s.step for s in left] == names[1:]
    assert all(s.outcome == fresh.PRODUCT_FAILURE and s.detail.startswith("never ran") for s in left)
    # Only when the tests area ran: an install-only run names no suite
    assert fresh.suites_left_out([fresh.Step("install", "uv", fresh.PASSED, 9, "exit 0", "x.log")]) == []


def test_a_machine_that_passed_says_so_in_its_result_and_gives_its_lease_back(tmp_path, monkeypatch) -> None:
    import lease

    r, machine, made_fresh = _a_run(tmp_path, monkeypatch, lambda res: _write(res, PROBE, *INSTALL))
    result = fresh.run_machine(r, machine)
    assert (result["outcome"], result["passed"], result["tries"]) == ("ran", True, 1)
    assert [s["step"] for s in result["steps"]] == ["the clock is right", "uv", "core (uv tool install)",
                                                    "Hello 0.1.0 install", "the run reached its end in the machine"]
    assert json.loads((r.dir / "linux" / "result.json").read_text(encoding="utf-8"))["passed"] is True
    assert "The core at abc1234" in (r.dir / "linux" / "result.md").read_text(encoding="utf-8")
    assert lease.leases(machine.host.leases)["leases"] == [] and made_fresh == []


def test_a_product_failure_is_reported_as_one_and_never_tried_again(tmp_path, monkeypatch) -> None:
    failed = "install|Hello 0.1.1 (upgrades)|no|12|exit 1|logs/05-hello.log"
    r, machine, made_fresh = _a_run(tmp_path, monkeypatch, lambda res: _write(res, PROBE, *INSTALL, failed))
    result = fresh.run_machine(r, machine)
    assert (result["outcome"], result["passed"], result["tries"]) == ("ran", False, 1)
    assert made_fresh == []
    assert fresh.cell(result, "install") == "product failure: 1 of 4 steps (Hello 0.1.1 (upgrades))"


def test_a_machine_forced_off_mid_run_is_a_machine_fault_and_its_part_is_tried_once_more(tmp_path, monkeypatch) -> None:
    import lease

    forced_off = lambda res: _write(res, PROBE, INSTALL[0], finished=False)  # noqa: E731 - gone before its end
    r, machine, made_fresh = _a_run(tmp_path, monkeypatch, forced_off, lambda res: _write(res, PROBE, *INSTALL))
    result = fresh.run_machine(r, machine)
    assert (result["outcome"], result["passed"], result["tries"]) == ("ran", True, 2)
    assert result["first_try"]["why"].startswith("the run reached its end in the machine: it stopped before its end")
    first = {s["step"]: s for s in result["first_try"]["steps"]}
    assert first["uv"]["outcome"] == fresh.PASSED and first["uv"]["log"] == "try-1/logs/02-uv.log"
    assert (r.dir / "linux" / "try-1" / "steps.txt").is_file()  # the first try's logs kept where its steps say
    assert made_fresh == [r.id]  # made fresh between the two tries
    assert fresh.cell(result, "install") == "passed (3 steps) (after a machine fault, tried once more)"
    assert lease.leases(machine.host.leases)["leases"] == []


def test_a_machine_that_faults_twice_is_a_machine_fault_never_a_product_failure(tmp_path, monkeypatch) -> None:
    probe_fails = "machine|reaches the internet|no|60|see its log|logs/02-internet.log"
    r, machine, _ = _a_run(tmp_path, monkeypatch, lambda res: _write(res, PROBE, probe_fails),
                           lambda res: _write(res, PROBE, probe_fails))
    result = fresh.run_machine(r, machine)
    assert (result["outcome"], result["why"], result["tries"]) == (fresh.MACHINE_FAULT,
                                                                   "reaches the internet: see its log", 2)
    # the probe said which step failed: no second fault for the same try
    assert [s["step"] for s in result["steps"] if s["outcome"] == fresh.MACHINE_FAULT] == ["reaches the internet"]
    assert fresh.cell(result, "install") == "machine fault: reaches the internet: see its log (also on its first try)"
    assert not any(s["outcome"] == fresh.PRODUCT_FAILURE for s in result["steps"] + result["first_try"]["steps"])


# uv's last lines when the package cache gave a file no bytes for 30 s (Windows 10's core install, six machines at once)
UV_TIMED_OUT = """error: Failed to download `langchain-community==0.4.2`
  cause: Failed to extract archive: langchain_community-0.4.2-py3-none-any.whl
  cause: I/O operation failed during extraction
  cause: Failed to download distribution due to network timeout. Try increasing UV_HTTP_TIMEOUT (current value: 30s).
"""


def _core_install_fails(results: Path, words: str) -> None:
    """A machine whose core install failed, its log holding ``words``; the area's next step skipped."""
    _write(results, PROBE, INSTALL[0], "install|core (uv tool install)|no|296|exit 1|logs/03-core.log",
           "install|Hello 0.1.0 install|skip|0|the core didn't install|")
    (results / "logs" / "03-core.log").write_text(words, encoding="utf-8")


def test_a_download_that_timed_out_is_a_machine_fault_and_its_part_is_tried_once_more(tmp_path, monkeypatch) -> None:
    r, machine, made_fresh = _a_run(tmp_path, monkeypatch, lambda res: _core_install_fails(res, UV_TIMED_OUT),
                                    lambda res: _write(res, PROBE, *INSTALL))
    result = fresh.run_machine(r, machine)
    assert (result["outcome"], result["passed"], result["tries"]) == ("ran", True, 2)
    assert made_fresh == [r.id]
    first = {s["step"]: s for s in result["first_try"]["steps"]}
    assert first["core (uv tool install)"]["outcome"] == fresh.MACHINE_FAULT
    assert first["core (uv tool install)"]["log"] == "try-1/logs/03-core.log"  # its log kept, for the lab's fix
    assert result["first_try"]["why"] == ("core (uv tool install): exit 1: a download timed out (the package cache or "
                                          "the network, not the product)")
    assert fresh.cell(result, "install") == "passed (3 steps) (after a machine fault, tried once more)"


def test_a_download_that_times_out_twice_is_a_machine_fault_never_a_product_failure(tmp_path, monkeypatch) -> None:
    r, machine, _ = _a_run(tmp_path, monkeypatch, lambda res: _core_install_fails(res, UV_TIMED_OUT),
                           lambda res: _core_install_fails(res, UV_TIMED_OUT))
    result = fresh.run_machine(r, machine)
    assert (result["outcome"], result["tries"]) == (fresh.MACHINE_FAULT, 2)
    assert not any(s["outcome"] == fresh.PRODUCT_FAILURE for s in result["steps"] + result["first_try"]["steps"])
    assert fresh.cell(result, "install").startswith("machine fault: core (uv tool install): exit 1: a download timed out")


def test_a_step_that_failed_with_other_words_stays_a_product_failure_and_a_passed_one_passed(tmp_path, monkeypatch) -> None:
    other = "error: Failed to build `langdetect==1.0.9`\n"
    r, machine, made_fresh = _a_run(tmp_path, monkeypatch, lambda res: _core_install_fails(res, other))
    result = fresh.run_machine(r, machine)
    assert (result["outcome"], result["passed"], result["tries"], made_fresh) == ("ran", False, 1, [])
    assert fresh.cell(result, "install") == "product failure: 1 of 3 steps (core (uv tool install)), 1 skipped"
    # A step that passed keeps its outcome whatever its log says (uv tried again by itself and got the file)
    _write(tmp_path, "install|core (uv tool install)|yes|296|exit 0|logs/03-core.log")
    (tmp_path / "logs" / "03-core.log").write_text(UV_TIMED_OUT, encoding="utf-8")
    assert [s.outcome for s in fresh.read_steps(tmp_path / "steps.txt", "results")] == [fresh.PASSED]


def _said(script: str, pattern: str) -> list[str]:
    """What a lab script says for a pattern's first group, on each line that has it."""
    import re

    return re.findall(pattern, (fresh.HERE / script).read_text(encoding="utf-8"))


def test_uv_waits_as_long_for_the_cache_on_every_system() -> None:
    # With several machines downloading at once the cache answers late: uv's own 30 s failed Windows 10's core install
    waits = {script: _said(script, r"UV_HTTP_TIMEOUT\s*=\s*'?(\d+)")
             for script in ("run-windows.ps1", "run-linux.sh", "areas/install/mac.sh", "areas/onboarding/mac.sh",
                            "areas/tests/mac.sh", "areas/upgrade/mac.sh")}
    assert all(len(found) == 1 for found in waits.values()), waits
    assert len({found[0] for found in waits.values()}) == 1, waits


def test_the_service_install_on_windows_has_one_time_limit_with_room_above_its_slowest_run() -> None:
    # Windows 11's `hiro service install` was cut at 900 s beside five other machines, with its front door still to
    # come (878 s beside one): the limit is said once, for both areas that run the step
    (limit,) = _said("run-windows.ps1", r"\$script:ServiceInstallLimit = (\d+)")
    assert int(limit) >= 2 * 900
    for area in ("install", "onboarding"):
        (line,) = [x for x in (fresh.HERE / "areas" / area / "windows.ps1").read_text(encoding="utf-8").splitlines()
                   if "hiro service install --from" in x]
        assert "ok '' $ServiceInstallLimit " in line, line


def test_a_kept_machine_that_faults_is_not_tried_again(tmp_path, monkeypatch) -> None:
    import lease

    r, machine, made_fresh = _a_run(tmp_path, monkeypatch, lambda res: _write(res, PROBE, finished=False), keep=True)
    result = fresh.run_machine(r, machine)
    assert (result["outcome"], result["tries"], made_fresh) == (fresh.MACHINE_FAULT, 1, [])
    assert [h["machine"] for h in lease.leases(machine.host.leases)["leases"]] == ["linux"]  # kept, to look inside


def test_a_machine_whose_turn_never_comes_is_skipped(tmp_path, monkeypatch) -> None:
    import lease
    import machines as m

    r, machine, _ = _a_run(tmp_path, monkeypatch, lambda res: pytest.fail("it started"), wait_s=0)
    lease.take(machine.host.leases, machine.lease(r.id), m.owner("another-run", machine))  # held by a live run
    monkeypatch.setattr(m, "POLL_S", 0)
    result = fresh.run_machine(r, machine)
    assert result["outcome"] == fresh.SKIPPED
    assert result["why"].startswith("wsl-20261128-100000-linux is held by run another-run")  # no name twice
    assert fresh.cell(result, "install").startswith("skipped: wsl-")


def test_a_machine_that_runs_none_of_the_areas_picked_is_skipped_without_its_lease(tmp_path, monkeypatch) -> None:
    import machines as m

    r, machine, _ = _a_run(tmp_path, monkeypatch, lambda res: pytest.fail("it started"))
    machine = m.Machine("linux", "a test machine", machine.host, 0, kind="wsl", core_name="hirofresh-test", areas=())
    monkeypatch.setattr(m, "hold", lambda *a, **k: pytest.fail("it took a lease"))
    result = fresh.run_machine(r, machine)
    assert (result["outcome"], result["why"]) == (fresh.SKIPPED, "it runs none of the areas picked (install)")


def test_the_report_names_the_commit_and_shows_each_system_by_area(tmp_path) -> None:
    import machines as m

    step = fresh.Step
    ok = [step("machine", "the clock is right", fresh.PASSED, 1, "as expected", "results/logs/01.log"),
          step("install", "uv", fresh.PASSED, 3, "exit 0", "results/logs/02.log")]
    failed = [*ok, step("install", "problems in the logs", fresh.PRODUCT_FAILURE, 2, "see its log",
                        "results/logs/03.log")]
    gone = [step("machine", "answers SSH", fresh.MACHINE_FAULT, 300, "no SSH after 5 min", "output.log")]
    results = {
        "mac": fresh.machine_result(m.MACHINES["mac"], ("install",), [failed]),
        "ubuntu-24.04": fresh.machine_result(m.MACHINES["ubuntu-24.04"], ("install",), [gone, ok]),
        "debian-13": fresh.machine_result(m.MACHINES["debian-13"], ("install",), [gone, gone]),
        "windows-10": fresh.machine_result(m.MACHINES["windows-10"], ("install",), [], skipped="Simone has 6.0 GB free"),
    }
    info = {"run": "20261128-100000-mac", "dir": str(tmp_path), "areas": ["install"], "commit": "abc1234",
            "started_at": "2026-11-28T18:10:00+02:00", "ended": "2026-11-28T18:52:00+02:00", "cache": True}
    text = fresh.report(info, results)
    assert "The core at **abc1234** · Sat, Nov 28, 6:10 PM to Sat, Nov 28, 6:52 PM · the package cache on" in text
    assert f"| {m.MACHINES['mac'].system} | product failure: 1 of 2 steps (problems in the logs) |" in text
    assert "| passed (1 steps) (after a machine fault, tried once more) |" in text
    assert "| machine fault: answers SSH: no SSH after 5 min (also on its first try) |" in text
    assert "| skipped: Simone has 6.0 GB free |" in text
    assert f"- **mac** · install · problems in the logs: see its log ({tmp_path / 'mac' / 'results/logs/03.log'})" in text
    assert "- **ubuntu-24.04** (first try) · answers SSH: no SSH after 5 min" in text
    assert "- **debian-13** (second try) · answers SSH" in text and "- **windows-10**: Simone has 6.0 GB free" in text


def test_a_sandbox_that_closes_before_its_end_is_noticed(tmp_path) -> None:
    with pytest.raises(SystemExit, match="it closed before its run ended"):
        fresh.wait_for_end(tmp_path, 3600, alive=lambda: False, sleep=lambda _s: None)
    (tmp_path / "finished").write_text("done")  # written just before it closes itself: no fault
    fresh.wait_for_end(tmp_path, 3600, alive=lambda: False, sleep=lambda _s: None)
    with pytest.raises(SystemExit, match="didn't end within"):
        fresh.wait_for_end(tmp_path / "never", 0, sleep=lambda _s: None)


def test_the_sandbox_runs_the_areas_picked() -> None:
    root = ET.fromstring(fresh.wsb(PureWindowsPath(r"C:\b"), PureWindowsPath(r"C:\r"), ("install",)))
    assert root.findtext("LogonCommand/Command").endswith("-Areas install -CoreName hirofresh-sandbox")


def test_areas_are_picked_in_the_order_a_machine_runs_them() -> None:
    import machines as m

    assert m.pick_areas(["install"]) == ["install"] and m.pick_areas(["all"]) == list(m.AREAS)
    assert m.pick_areas(["onboarding", "install", "upgrade"]) == ["install", "upgrade", "onboarding"]
    with pytest.raises(SystemExit, match="No test area 'browser'"):
        m.pick_areas(["browser"])
    # the browser walks onboarding's household: one is never picked without the other
    assert m.pick_areas(["e2e", "onboarding"]) == ["onboarding", "e2e"]
    with pytest.raises(SystemExit, match="pick both"):
        m.pick_areas(["install", "e2e"])


def test_every_area_a_machine_can_run_has_its_script_and_the_bundle_has_every_script() -> None:
    import machines as m

    for machine in m.MACHINES.values():
        for area in machine.areas:
            assert area in m.AREAS
            assert (fresh.HERE / "areas" / area / m.AREA_SCRIPT[machine.kind]).is_file(), (machine.name, area)
    for script in fresh.BUNDLE_SCRIPTS:
        assert (fresh.HERE / script).is_file(), script


# The step contract inside a machine (steps.sh, steps.ps1): a time limit per step, a gate, a step that asks


def _steps_txt(results: Path) -> list[list[str]]:
    return [line.split("|") for line in (results / "steps.txt").read_text(encoding="utf-8-sig").splitlines()]


@pytest.mark.skipif(not (shutil.which("bash") and shutil.which("perl")), reason="needs bash and perl")
def test_a_bash_step_past_its_limit_is_ended_and_one_that_asks_fails(tmp_path) -> None:
    script = tmp_path / "t.sh"
    script.write_text(f"""RESULTS="$1"
. '{(fresh.HERE / "steps.sh").as_posix()}'
: >"$STEPS_FILE"
area install
said_hi() {{ echo hi; }}
export -f said_hi
step "too slow" ok "" 2 sh -c 'sleep 60'
step "asks" ok "" 30 sh -c 'read answer && echo "$answer"'
check "a function" 10 said_hi
step "needed" ok "" 10 false || gate "needed failed"
check "after it" 10 true
""", encoding="utf-8", newline="\n")
    results = tmp_path / "results"
    started = time.monotonic()
    # The bash found on the PATH: Windows looks in System32 first, where bash.exe is WSL's. Its last check is
    # skipped, so the script ends with 1
    subprocess.run([shutil.which("bash"), script.as_posix(), results.as_posix()], check=False, capture_output=True,
                   timeout=60)
    assert time.monotonic() - started < 30  # the sleep was ended, not waited out
    rows = _steps_txt(results)
    assert [(r[1], r[2]) for r in rows] == [("too slow", "no"), ("asks", "no"), ("a function", "yes"),
                                            ("needed", "no"), ("after it", "skip")]
    assert rows[0][4] == "ended at its time limit (2 s)" and rows[4][4] == "needed failed"
    assert [r[5] for r in rows[:4]] == ["logs/01-too-slow.log", "logs/02-asks.log", "logs/03-a-function.log",
                                        "logs/04-needed.log"]


# The Mac's run script and its restart (run-mac.sh): the real script and the real install area's part after the restart,
# with the machine's own commands stood in. A check passes unless FAILS names it.
_MAC_STEPS = """
AREA=machine SKIP_WHY=""
STEPS_FILE="$RESULTS/steps.txt"
probe() { :; }
area() { AREA="$1" SKIP_WHY=""; }
group() { :; }
gate() { SKIP_WHY="$1"; }
sleep() { :; }
sysctl() { echo '{ sec = 1796594169, usec = 812345 }'; }
check() {
  [ "$AREA" != machine ] || return 0
  local ok=yes
  [ "$1" != "${FAILS:-}" ] || ok=no
  [ -z "$SKIP_WHY" ] || ok=skip
  echo "$AREA|$1|$ok" >>"$STEPS_FILE"
  [ "$ok" = yes ]
}
"""
# Install's first part is stood in (it needs a Mac); its part after the restart is the real one
_MAC_INSTALL = """
if [ "$PART" = path ]; then check "the first part"; echo install >>"$RESULTS/restart"; return 0; fi
. '{real}'
"""
_MAC_AREA = """
[ "$PART" = path ] || return 0
check "the first part"
"""


def _mac_run(tmp_path: Path, areas: str, fails: str = "") -> tuple[list[str], list[str]]:
    """A run on the Mac as fresh.py drives it: its steps before the restart, and the ones after it."""
    bundle, results = tmp_path / "bundle", tmp_path / "results"
    install = fresh.HERE / "areas" / "install"
    scripts = {"steps.sh": _MAC_STEPS, "hiroleague/VERSION": "0.0.1", "hiroleague/hiroleague-0.0.1-py3-none-any.whl": "",
               "areas/install/checks.sh": (install / "checks.sh").read_text(encoding="utf-8"),
               "areas/install/mac.sh": _MAC_INSTALL.replace("{real}", (install / "mac.sh").as_posix()),
               **{f"areas/{a}/mac.sh": _MAC_AREA for a in ("tests", "upgrade", "onboarding")}}
    for name, text in scripts.items():
        (bundle / name).parent.mkdir(parents=True, exist_ok=True)
        (bundle / name).write_text(text, encoding="utf-8", newline="\n")
    results.mkdir()

    def part(*args: str) -> list[str]:
        had = len(_steps_txt(results)) if args else 0
        done = subprocess.run([shutil.which("bash"), (fresh.HERE / "run-mac.sh").as_posix(), bundle.as_posix(),
                               results.as_posix(), areas, *args], check=False, capture_output=True, text=True,
                              timeout=60, env={**os.environ, "HIRO_FRESH_NAME": "lab-mac", "FAILS": fails})
        assert done.returncode == 0, done.stdout + done.stderr
        return [": ".join(r) for r in _steps_txt(results)[had:]]

    before, after = part(), []
    if (results / "restart").is_file():
        assert not (results / "finished").is_file()  # it stopped for the restart
        after = part("restart")
    assert (results / "finished").is_file()
    return before, after


_AFTER_RESTART = ["install: core back after the restart: yes", "install: lab-mac.local resolves after the restart: yes",
                  "install: front door answers lab-mac.local after the restart: yes",
                  "install: https answers after the restart: yes",
                  "install: no new problems after the restart: yes"]


@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
@pytest.mark.parametrize(("areas", "before", "after"), [
    ("install", ["install"], []),
    # The areas that follow take install's core away: they wait for its part after the restart
    ("install,tests,upgrade,onboarding", ["install"], ["tests", "upgrade", "onboarding"]),
    ("tests,install,upgrade", ["tests", "install"], ["upgrade"]),
])
def test_the_mac_restarts_before_the_area_that_follows_the_one_that_asked(tmp_path, areas, before, after) -> None:
    assert _mac_run(tmp_path, areas) == ([f"{a}: the first part: yes" for a in before],
                                         _AFTER_RESTART + [f"{a}: the first part: yes" for a in after])


@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
def test_the_mac_restarts_only_when_an_area_asks(tmp_path) -> None:
    assert _mac_run(tmp_path, "upgrade,onboarding") == (["upgrade: the first part: yes",
                                                         "onboarding: the first part: yes"], [])


@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
def test_a_core_that_isnt_back_after_the_restart_passes_no_check_there(tmp_path) -> None:
    # The log read passed with nothing to read. The area that follows still runs
    _, after = _mac_run(tmp_path, "install,upgrade", fails="core back after the restart")
    assert after == ["install: core back after the restart: no", "install: the logs kept for a look: yes",
                     "install: lab-mac.local resolves after the restart: skip",
                     "install: front door answers lab-mac.local after the restart: skip",
                     "install: https answers after the restart: skip",
                     "install: no new problems after the restart: skip", "upgrade: the first part: yes"]


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
def test_a_windows_step_or_check_past_its_limit_is_ended_with_its_tree(tmp_path) -> None:
    script = tmp_path / "t.ps1"
    script.write_text(f"""param([string]$Results)
. '{fresh.HERE / "steps.ps1"}'
function Test-Word([string]$Want) {{ "the word is $word"; $word -eq $Want }}
$script:CheckVars['word'] = "it's here"
$script:CheckFunctions += 'Test-Word'
Set-Area 'install'
Invoke-Step 'too slow' ok '' 3 'ping -n 60 127.0.0.1' | Out-Null
Test-Check 'its variables and functions' 60 {{ Test-Word "it's here" }} | Out-Null
Test-Check 'a slow check' 3 {{ Start-Sleep 60; $true }} | Out-Null
if (-not (Invoke-Step 'needed' ok '' 20 'exit /b 1')) {{ Skip-Rest 'needed failed' }}
Test-Check 'after it' 20 {{ $true }} | Out-Null
""", encoding="utf-8-sig")
    results = tmp_path / "results"
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Results",
                    str(results)], check=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
    rows = _steps_txt(results)
    assert [(r[1], r[2]) for r in rows] == [("too slow", "no"), ("its variables and functions", "yes"),
                                            ("a slow check", "no"), ("needed", "no"), ("after it", "skip")]
    assert rows[0][4] == rows[2][4] == "ended at its time limit (3 s)"


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
def test_defender_is_quiet_only_after_a_whole_window_of_the_same_process_and_versions_at_low_use(tmp_path) -> None:
    # Samples: seconds since the wait began, MsMpEng's processor seconds, its process id, its versions
    cases = {
        "idle a whole window": ("@(@(0,100,1,'a'), @(30,101,1,'a'), @(65,102,1,'a'))", True),
        "busy": ("@(@(0,100,1,'a'), @(30,120,1,'a'), @(65,140,1,'a'))", False),
        "not a whole window yet": ("@(@(0,100,1,'a'), @(30,100,1,'a'))", False),
        "restarted inside the window (a new platform)": ("@(@(0,100,1,'a'), @(30,0,2,'a'), @(65,1,2,'a'))", False),
        "updated inside the window": ("@(@(0,100,1,'a'), @(30,100,1,'b'), @(65,100,1,'b'))", False),
        "busy, then idle a whole window": ("@(@(0,0,1,'a'), @(10,50,1,'a'), @(40,51,1,'a'), @(75,52,1,'a'))", True),
        "one sample": ("@(,@(0,100,1,'a'))", False),
    }
    script = f"""$Results = '{tmp_path}'
. '{fresh.HERE / "steps.ps1"}'
function Read-Samples($rows) {{ @($rows | ForEach-Object {{ [pscustomobject]@{{ At = $_[0]; Cpu = $_[1]; Id = $_[2]; Versions = $_[3] }} }}) }}
""" + "".join(f"'{name}=' + (Test-DefenderQuiet (Read-Samples {rows}) 60 0.1)\n" for name, (rows, _) in cases.items())
    out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "-"], input=script,
                         check=True, capture_output=True, text=True, timeout=60)
    said = dict(line.split("=", 1) for line in out.stdout.splitlines() if "=" in line)
    assert said == {name: str(want) for name, (_, want) in cases.items()}


def test_the_upgrade_starts_from_the_newest_release_pypi_holds_not_the_newest_tag() -> None:
    # A deploy tags its release (v0.3.0) without publishing it to PyPI: the upgrade area installs from PyPI
    tags = ["v0.3.0", "v0.2.0", "v0.1.3"]
    assert fresh.newest_on_pypi(tags, {"0.1.3", "0.2.0"}) == "0.2.0"
    assert fresh.newest_on_pypi(tags, {"0.3.0", "0.2.0"}) == "0.3.0"
    assert fresh.newest_on_pypi(tags, set()) is None


_NO_SS = shutil.which("ss") is None or shutil.which("curl") is None


def _listener(code: str) -> tuple[subprocess.Popen[str], str]:
    """A process on a free port that prints its port, then runs ``code`` with the socket ``s``."""
    proc = subprocess.Popen([sys.executable, "-c", "import socket, sys, time; s = socket.create_server(('127.0.0.1', 0)); "  # noqa: S603
                             f"print(s.getsockname()[1], flush=True); {code}"], stdout=subprocess.PIPE, text=True)
    assert proc.stdout is not None
    port = proc.stdout.readline().strip()
    # A listener that died at its start printed no port, and the script then took the page for the port
    assert port.isdigit(), f"the listener didn't start (exit {proc.wait(timeout=5)})"
    return proc, port


def _end_wedged(port: str) -> subprocess.CompletedProcess[str]:
    script = Path(__file__).resolve().parent / "cache-start.sh"
    return subprocess.run(["bash", "-c", f'source "{script}"; end_wedged {port} /health proxpi'],  # noqa: S603, S607
                          capture_output=True, text=True, timeout=60, check=True)


@pytest.mark.skipif(_NO_SS, reason="the cache runs on Simone: ss and curl")
def test_a_cache_that_listens_but_doesnt_answer_is_ended() -> None:
    # proxpi wedged after 9 days up: it listened and answered nothing, the start saw it listening, and every run failed
    wedged, port = _listener("time.sleep(120)")
    try:
        assert "listens but doesn't answer" in _end_wedged(port).stderr
        assert wedged.wait(timeout=15) is not None
    finally:
        wedged.kill()


@pytest.mark.skipif(_NO_SS, reason="the cache runs on Simone: ss and curl")
def test_a_cache_that_answers_is_left_running() -> None:
    # A raw string: the escapes are the listener's own. Written plain, they were real line breaks in its code, which then
    # failed at its start (on Simone, where ss runs this test; the PC skips it)
    answering, port = _listener(r"c, _ = s.accept(); c.recv(1024); c.sendall(b'HTTP/1.0 200 OK\r\n\r\n'); time.sleep(120)")
    try:
        assert _end_wedged(port).stderr == ""
        assert answering.poll() is None
    finally:
        answering.kill()


@pytest.mark.skipif(_NO_SS, reason="the cache runs on Simone: ss and curl")
def test_a_cache_made_of_other_files_is_ended_once_no_machine_is_taken(tmp_path) -> None:
    script = Path(__file__).resolve().parent / "cache-start.sh"

    def end_outdated(port: str, made_of: str) -> str:
        return subprocess.run(["bash", "-c", f'source "{script}"; end_outdated {port} {made_of} "{tmp_path}"'],  # noqa: S603, S607
                              capture_output=True, text=True, timeout=60, check=True).stderr

    running, port = _listener("""exec("while True:\\n c, _ = s.accept(); c.recv(1024); """
                              """c.sendall(b'HTTP/1.0 200 OK\\\\r\\\\n\\\\r\\\\nthese'); c.close()")""")
    try:
        assert end_outdated(port, "these") == ""
        lease = tmp_path / "hirofresh-win11.json"
        lease.write_text("{}", encoding="utf-8")
        assert "a run may use it: left as it is" in end_outdated(port, "others")
        assert running.poll() is None
        lease.unlink()
        assert "started again" in end_outdated(port, "others")
        assert running.wait(timeout=15) is not None
    finally:
        running.kill()
