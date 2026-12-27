"""The test lab's queue (machines.py, lease.py): a machine held by one run at a time, a lease taken over only when its run
is gone, a machine that doesn't fit in memory waits, the sweep's leftovers and the prune's choices."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import lease
import machines as m
import pytest


@dataclass(frozen=True)
class FakeHost(m.Host):
    """A host on this computer whose free memory a test sets (its leases are real files in the test's folder)."""

    free: list[int] | None = None  # the free memory each ask answers, the last one again after

    def call(self, op: str, **kw) -> dict:
        answer = super().call(op, **kw)
        if op == "memory" and self.free is not None:
            answer["available_mb"] = self.free.pop(0) if len(self.free) > 1 else self.free[0]
        return answer


def machine(tmp_path: Path, *, free: list[int] | None = None, memory_mb: int = 1000, reserve_mb: int = 0) -> m.Machine:
    host = FakeHost("the test host", str(tmp_path / "leases"), reserve_mb=reserve_mb, free=free)
    return m.Machine("mac", "a test machine", host, memory_mb, kind="test", core_name="hirofresh-test")


def no_wait(_s: float) -> None:
    time.sleep(0.005)


def test_two_runs_asked_at_once_for_one_machine_run_one_after_the_other(tmp_path) -> None:
    mac = machine(tmp_path, free=[64_000])
    inside: list[str] = []
    spans: dict[str, tuple[float, float]] = {}
    lock = threading.Lock()

    def one_run(run: str) -> None:
        with m.hold(mac, run, sleep=no_wait):
            start = time.monotonic()
            with lock:
                inside.append(run)
                assert len(inside) == 1, f"two runs on the Mac at once: {inside}"
            time.sleep(0.2)
            with lock:
                inside.remove(run)
            spans[run] = (start, time.monotonic())

    runs = [threading.Thread(target=one_run, args=(f"20261128-1000{n:02d}-mac",)) for n in range(2)]
    for t in runs:
        t.start()
    for t in runs:
        t.join()
    (a_start, a_end), (b_start, b_end) = sorted(spans.values())
    assert len(spans) == 2 and a_end <= b_start  # both ran, the second after the first gave the lease back
    assert lease.leases(mac.host.leases)["leases"] == []


def test_a_machine_that_does_not_fit_in_memory_waits_instead_of_starting(tmp_path, capsys) -> None:
    # The host has 1.5 GB free, then 3 GB: a 1 GB machine with a 1 GB reserve starts only on the second ask
    mac = machine(tmp_path, free=[1500, 1500, 3000], memory_mb=1000, reserve_mb=1000)
    with m.hold(mac, "20261128-100000-mac", sleep=no_wait):
        assert mac.host.free == [3000]  # it asked until the memory was there
    said = capsys.readouterr().out
    assert said.count("waiting for memory") == 1 and "needs 1 GB" in said


def test_a_machine_that_never_fits_is_skipped_with_why_and_gives_its_lease_back(tmp_path) -> None:
    mac = machine(tmp_path, free=[500], memory_mb=1000)
    ticks = iter(range(0, 10_000, 100))
    with pytest.raises(m.Skipped, match="still short after"), m.hold(
            mac, "20261128-100000-mac", wait_s=300, sleep=lambda s: None, clock=lambda: next(ticks)):
        pytest.fail("it started")
    assert lease.leases(mac.host.leases)["leases"] == []


def test_the_lease_is_given_back_when_the_run_fails_inside(tmp_path) -> None:
    mac = machine(tmp_path)
    with pytest.raises(RuntimeError), m.hold(mac, "20261128-100000-mac", sleep=no_wait):
        raise RuntimeError("the machine's run broke")
    assert lease.leases(mac.host.leases)["leases"] == []


def ended_pid() -> int:
    """A process id that no longer runs."""
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def test_a_lease_whose_run_is_gone_is_taken_over_after_its_machine_is_made_fresh(tmp_path, monkeypatch) -> None:
    mac = machine(tmp_path)
    left = {**m.owner("20261127-090000-mac", mac), "pid": ended_pid()}
    assert lease.take(mac.host.leases, "mac", left)["taken"]
    made_fresh = []
    monkeypatch.setattr(m, "make_fresh", lambda machine, run: made_fresh.append(run))
    with m.hold(mac, "20261128-100000-mac", sleep=no_wait):
        (held,) = lease.leases(mac.host.leases)["leases"]
        assert held["run"] == "20261128-100000-mac"
    assert made_fresh == ["20261127-090000-mac"]


def test_a_kept_lease_or_one_from_another_host_is_never_taken_over(tmp_path) -> None:
    mac = machine(tmp_path)
    kept = {**m.owner("20261127-090000-mac", mac, kept=True), "pid": ended_pid()}
    assert lease.take(mac.host.leases, "mac", kept)["taken"]
    ticks = iter(range(0, 10_000, 100))
    with pytest.raises(m.Skipped, match="kept after its run by run 20261127-090000-mac"), m.hold(
            mac, "20261128-100000-mac", wait_s=300, sleep=lambda s: None, clock=lambda: next(ticks)):
        pytest.fail("it took a kept machine")
    assert not m.gone({**kept, "kept": False, "host": "another-pc"})


def test_a_run_is_gone_when_its_process_ended_or_another_has_its_id() -> None:
    me = m.owner("20261128-100000-mac", m.MACHINES["mac"])
    assert not m.gone(me)
    assert m.gone({**me, "pid": ended_pid()})
    assert m.gone({**me, "started": me["started"] - 3600})  # the id, reused by a process that started later
    assert m.gone({"run": "?", "unreadable": True})


def test_a_lease_is_replaced_only_when_it_still_holds_what_was_read(tmp_path) -> None:
    d = str(tmp_path)
    first = {"run": "a", "machine": "mac"}
    assert lease.take(d, "mac", first)["taken"]
    seen = lease.take(d, "mac", {"run": "b"})["holder"]
    assert lease.over(d, "mac", {"run": "c"}, seen)["taken"]
    assert not lease.over(d, "mac", {"run": "b"}, seen)["taken"]  # c took it over first
    assert not lease.give(d, "mac", "b")["given"] and lease.give(d, "mac", "c")["given"]


def test_only_leases_taken_before_count_against_a_machines_memory(tmp_path, monkeypatch) -> None:
    d = str(tmp_path)
    monkeypatch.setattr(lease, "available_mb", lambda: 10_000)
    lease.take(d, "debian-13", {"run": "a", "memory_mb": 4096})
    time.sleep(0.01)
    lease.take(d, "mac", {"run": "b", "memory_mb": 6144})
    assert lease.memory(d, "mac") == {"available_mb": 10_000, "promised_mb": 4096}
    assert lease.memory(d, "debian-13")["promised_mb"] == 0  # the Mac came later: never two machines waiting on each other


def test_another_host_runs_the_lease_file_as_a_program_and_answers_in_json(tmp_path) -> None:
    program = lease.remote_program("take", dir=str(tmp_path), lease="mac", owner={"run": "a"})
    out = subprocess.run([sys.executable, "-"], input=program, capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == {"ok": True, "taken": True}
    out = subprocess.run([sys.executable, "-"], input=lease.remote_program("take", dir=str(tmp_path), lease="../x",
                                                                          owner={}), capture_output=True, text=True)
    assert json.loads(out.stdout)["ok"] is False  # a name a file system would read as a path is refused


def test_a_host_too_busy_to_answer_for_its_leases_is_a_host_away(monkeypatch) -> None:
    def too_slow(cmd, **kw):  # a failure injected: Simone with its swap full took past the call's limit
        raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))

    monkeypatch.setattr(m.subprocess, "run", too_slow)
    host = m.Host("Simone", "~/leases", reserve_mb=0, ssh="simone")
    with pytest.raises(m.HostAway, match="didn't answer for its leases in 120 s"):
        host.call("memory", lease="windows-10")


def test_the_sweep_removes_only_old_machines_a_run_made_that_nobody_leases() -> None:
    now = time.mktime((2026, 11, 28, 12, 0, 0, 0, 0, -1))
    domains = ["haos", "macos-test", "hiro-fresh-20261128-010000-ubuntu-24.04-ubuntu-24.04",  # old, nobody's
               "hiro-fresh-20261128-110000-ubuntu-24.04-ubuntu-24.04",  # an hour old: a run of older code may use it
               "hiro-fresh-20261128-020000-all-debian-13"]  # old, leased
    volumes = ["hiro-fresh-base-ubuntu-24.04", "hiro-fresh-20261128-010000-ubuntu-24.04-ubuntu-24.04.qcow2",
               "hiro-fresh-20261127-010000-mac+debian-13-debian-13-seed.iso", "haos.qcow2"]
    gone_domains, gone_volumes = m.leftovers(domains, volumes, {"hiro-fresh-20261128-020000-all-debian-13"}, now)
    assert gone_domains == ["hiro-fresh-20261128-010000-ubuntu-24.04-ubuntu-24.04"]
    assert gone_volumes == ["hiro-fresh-20261127-010000-mac+debian-13-debian-13-seed.iso"]  # its machine is gone too
    with pytest.raises(ValueError):
        m.remove_vm("hiro-fresh-base-ubuntu-24.04")


def make_run(root: Path, name: str, *, passed: bool | None, bundle: bool = True) -> Path:
    r = root / name
    (r / "mac" / "results").mkdir(parents=True)
    if passed is not None:
        (r / "mac" / "results" / "result.json").write_text(json.dumps({"passed": passed}), encoding="utf-8")
    (r / "run.json").write_text(json.dumps({"ended": "yes"}), encoding="utf-8")
    if bundle:
        (r / "bundle").mkdir()
    return r


def test_the_prune_keeps_the_newest_runs_and_a_failed_run_longer_than_a_clean_one(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(m, "KEEP_LAST", 2)
    monkeypatch.setattr(m, "KEEP_BUNDLES", 1)
    now = time.mktime((2026, 11, 28, 12, 0, 0, 0, 0, -1))
    newest = make_run(tmp_path, "20261128-100000-mac", passed=False)
    second = make_run(tmp_path, "20261127-100000-mac", passed=True)
    clean_old = make_run(tmp_path, "20261110-100000-mac", passed=True)  # 18 days: past the clean runs' 7
    failed_old = make_run(tmp_path, "20261110-110000-mac", passed=False)  # 18 days: within the failed runs' 30
    failed_older = make_run(tmp_path, "20261020-100000-windows", passed=None)  # no result, 39 days
    going = make_run(tmp_path, "20261001-100000-mac", passed=True)
    (going / "run.json").write_text(json.dumps({"pid": os.getpid(), "started": m.process_started(os.getpid())}),
                                    encoding="utf-8")  # still running: never pruned
    remove, unbundle = m.prune_plan([newest, second, clean_old, failed_old, failed_older, going, tmp_path / "notes"],
                                    now)
    assert remove == [clean_old, failed_older]
    assert unbundle == [second, failed_old]


def test_all_is_every_machine_of_the_lab_but_wsl() -> None:
    assert [x.name for x in m.pick(["all"])] == [
        "windows-11", "windows-10", "ubuntu-24.04", "debian-13", "mac", "mac-26"]
    assert [x.name for x in m.pick(["mac", "linux", "mac"])] == ["mac", "linux"]
    with pytest.raises(SystemExit, match="No machine 'simone'"):
        m.pick(["simone"])
    linux = {x.lease("r") for x in m.pick(["ubuntu-24.04", "debian-13"])}
    assert linux == {"ubuntu-24.04", "debian-13"}  # side by side: each announces a name of its own
    assert m.MACHINES["linux"].lease("r1") != m.MACHINES["linux"].lease("r2")  # a WSL distro per run


def test_each_machine_core_takes_a_name_of_its_own_that_the_core_accepts() -> None:
    from hirocli.domain.site_names import check_core_name

    names = [x.core_name for x in m.MACHINES.values()]
    assert len(set(names)) == len(names)  # two machines on one network never announce the same name
    for name in names:
        assert check_core_name(name) == name  # as `hiro service install --name` keeps it
        assert name != "hiro"  # Simone's own


def test_the_windows_machines_are_the_vms_on_simone_and_the_pcs_machines_are_out_of_the_lab() -> None:
    for name, vm in (("windows-11", m.WIN11), ("windows-10", m.WIN10)):
        machine = m.MACHINES[name]
        assert machine.vm is vm and machine.host is m.SIMONE_HOST and machine.domain("r") == vm.domain
        assert m.AREA_SCRIPT[machine.kind] == "windows.ps1"
    # Each Mac carries its own VM too, so another macOS version is one more row
    macs = [x for x in m.MACHINES.values() if x.kind == "mac"]
    assert macs and all(x.vm is not None and x.domain("r") == x.vm.domain for x in macs)
    assert len({x.vm.domain for x in macs}) == len(macs) and len({x.core_name for x in macs}) == len(macs)
    assert all(x.host is m.SIMONE_HOST for x in m.pick(["all"]))  # the PC keeps its memory: no Sandbox, no WSL
    assert {"sandbox", "linux"} <= set(m.MACHINES)  # still there, picked only by name


def test_a_throwaway_linux_machine_is_made_as_its_row_says() -> None:
    script = (Path(m.__file__).parent / "simone-vm.sh").read_text(encoding="utf-8")
    for machine in (x for x in m.MACHINES.values() if x.kind == "simone-vm"):
        assert f"\nCPUS={machine.cores}\n" in script and f"\nMEMORY_MB={machine.memory_mb}\n" in script
