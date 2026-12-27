"""Run picked test areas on fresh throwaway machines, from one bundle of one commit, and write one report.

    uv run --project hiroserver python build-kit/fresh-install/fresh.py <machine> [<machine> ...] [--areas A,B]
                                                                          [--keep] [--fresh] [--wait MIN]
    uv run --project hiroserver python build-kit/fresh-install/fresh.py all

The machines (machines.py), all on Simone: ``windows-11`` and ``windows-10`` (the Windows test VMs, put back to their
snapshot), ``ubuntu-24.04`` and ``debian-13`` (a throwaway machine each), ``mac`` and ``mac-26`` (the macOS Sequoia
and Tahoe test VMs, put back to their snapshot). The areas (machines.py, ``AREAS``): ``install`` (the default),
``tests`` (the core's own test suites, as the PC's check runs them: suites.py), ``upgrade`` (the core upgraded from its
last release, the household kept), ``onboarding`` (today's first setup: the setup link and the welcome wizard in a
headless browser, CodeHiro paired through the core) and ``e2e`` (that household walked in the same browser, picked with
onboarding: areas/e2e/browser.py).
``hiro-work lab run`` runs this.

Run from the root of a hiroleague checkout. Everything lands in ``C:\\hiro\\test-packages\\fresh`` (``--root``):

1. **Before the run:** each host it needs answers (Simone over SSH) with the machines picked, the admin pages are
   built; then the sweep (machines.py: what earlier runs left, made fresh; old runs pruned), the package cache
   started. A check that fails starts nothing.
2. **The bundle, as it ships** (``runs/<run>/bundle``), once for every machine: the core's packages at this
   checkout's HEAD (``hiroleague/``: ``build-kit/package.py --core``, its committed code, nothing uncommitted, with
   the admin pages this checkout built, every wheel stamped with HEAD's release, as the deploy installs them on
   Simone), the same commit's code (``hiroleague-code/``: ``git archive``, for the tests area, which tests the code),
   Hello's test wheels (0.1.0, and 0.1.1 to 0.1.3 for the three upgrade paths) with the kits' wheels beside them, the
   step contract (steps.sh, steps.ps1), each machine's run script and each area's scripts (``areas/<area>/``); the
   last release's version for the upgrade area (``RELEASE``, the newest ``v*`` tag that PyPI holds, which it installs
   from there); with the onboarding area, CodeHiro's wheels, built from the CodeHiro checkout beside this core at its
   HEAD (``codehiro/``, its commit in ``codehiro/COMMIT``).
3. **The queue:** the machines run side by side, one thread each (each machine's core takes a name of its own, its
   row's, so two never announce the same name on one network); each first holds its machine (machines.py, ``hold``):
   its lease, so two runs never share one, then its host's memory. A machine whose turn doesn't come within
   ``--wait`` minutes is skipped, with why.
4. **A fresh machine, then its run:** the machine's own steps (made or put back, started, reached, the bundle in,
   then inside it the probe: the step runner, the cache, the clock, the internet) and the areas picked that its row
   can run, in order, each step with its time limit (steps.sh, steps.ps1); then the results out and the machine off.
   - ``windows-11``, ``windows-10``: the Windows test VMs on Simone (aicam's ``docs/windows-test-vms.md``: Pro, an
     administrator reached by SSH, PowerShell its shell), put back to their snapshot ``ready`` before the run and
     after it (``--keep`` leaves the VM running as the run left it); run-windows.ps1 runs over SSH.
   - ``ubuntu-24.04``, ``debian-13``: a new virtual machine on Simone (simone-vm.sh: libvirt, the distribution's
     official cloud image, a person with sudo, 2 CPUs and 4 GB on libvirt's NAT network), deleted after the run.
     Needs Michel's account's libvirt group, no sudo; it touches only machines and volumes named ``hiro-fresh-*``.
   - ``mac``, ``mac-26``: the macOS test VMs on Simone (aicam's ``docs/macos-test-vm.md``: Sequoia and Tahoe,
     Intel), each put back to its snapshot ``ready`` before the run and after it (``--keep`` leaves it running as the
     run left it). An area may ask for a restart of the Mac (the install area does: the core comes back by itself):
     it comes before the next area, which starts by taking the core away.
5. **Three outcomes for a step:** passed, a **product failure** (a step inside an area failed or passed its time
   limit; the area's steps that need it are skipped, with why), a **machine fault** (one of the machine's own steps
   failed: made, started, reached, the probe, the run cut off before its end, the results out). Where the step sits
   decides, never its words, but for one: an area's step that failed with uv's own words for a download that timed
   out in its log is a machine fault (the package cache's or the network's, never the product's). A machine fault
   makes the machine fresh and tries its part once more (``--keep``: no second try, the machine is kept to look
   inside).
6. **The result:** per machine ``runs/<run>/<machine>/result.md`` and ``result.json`` (every step: its area, its
   outcome, its time, its log), its whole output in ``output.log``, a first try's steps in ``try-1/``; for the run
   ``runs/<run>/report.md``, one table of systems by areas naming the commit and what the run downloaded, and
   ``run.json`` (with ``downloaded_mb``, what the package cache grew by, and ``machines_at``, when the bundle was
   ready: the next runs' lists read them, runs.py). Then the sweep again.
7. **Live, on CodeHiro's Lab page:** the run, each machine's wait and part, and each step with its stage and its
   group are sent as they happen, on hiro-work's events (lab_events.py); a machine's end carries every step, a failed
   one with its last log lines, secrets taken out.

``--keep`` keeps each machine after its run, to look inside, with its lease: no other run takes it until it is
released (``hiro-work lab release <machine>``), which makes it fresh.

**The package cache** (the default; ``--fresh`` skips it): every file uv downloads (PyPI's packages, its Pythons)
comes through a cache on Simone (cache-start.sh: proxpi for PyPI, as pypi_cache.py runs it, python_mirror.py for the
Pythons, kept in ``~/hiro-fresh/cache``), which downloads each file once and serves it from disk after; a new package
reaches the machines while it downloads, as it arrives. uv still picks every version
(a list of versions older than 30 minutes is asked again), so a build that changes one package downloads that one.
The only difference from a person's machine: uv's machine-wide settings file points at the cache.

**The pinned downloads** (the same default; ``--fresh`` skips them too): WinSW and Caddy from GitHub, Microsoft's C++
runtime installer. Kept once in ``<root>/downloads`` (each checked: WinSW and Caddy by the hash the core pins, the
installer by Microsoft's signature; WinSW or Caddy downloaded again only when the core pins a new one), and put in
the machine's downloads folder (``<Hiro home>/cache/downloads``) before the core installs, where the core looks first.

**Defender up to date and quiet** (Windows, every run): a Windows machine put back to its snapshot starts with the
snapshot's Defender, which updates itself in the middle of the install and scans every new file meanwhile. So before
the areas, Defender's platform (Microsoft's own download, run only when Microsoft signed it), engine and definitions
are brought up to date, and the run waits until Defender is idle, as on a real PC (steps.ps1's ``Update-Defender``).

Nothing here touches this PC's or Simone's own Hiro League: no service, no uv tool, no workspace; the machine is
thrown away.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import traceback
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import IO

import lab_events as ev
import machines as m
import suites
from runs import when

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
CODEHIRO = REPO.parent / "codehiro"  # the CodeHiro checkout beside this core (the onboarding area pairs it)
ADMIN_PAGES = Path("hiroserver/hirocli/src/hirocli/admin_svelte/static")
UBUNTU = "Ubuntu-24.04"
PERSON = "person"
# Inside the Sandbox: where the bundle and the results are mapped
SANDBOX_BUNDLE = r"C:\fresh\bundle"
SANDBOX_RESULTS = r"C:\fresh\results"
# The run inside a machine, whole: each of its steps has its own limit (steps.sh), so past this the machine is the
# fault (a first run downloads uv, Python, every package, WinSW and Caddy)
_WAIT_S = 3 * 3600
_SANDBOX_START_S = 10 * 60  # from the Sandbox's start to its run script's first file
SIMONE_RUN_S = _WAIT_S + 30 * 60  # simone-vm.sh, whole: the machine made, the run inside, the results out
# A machine that is gone (forced off) is noticed within a minute, never waited on until TCP gives up
SSH_ALIVE = ["-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4"]
# The package cache on Simone (cache-start.sh): every machine reaches it at Simone's LAN address (the VMs too, through
# their NAT network)
CACHE_HOST = "192.168.1.10"
CACHE_INDEX = f"http://{CACHE_HOST}:3141/index/"
CACHE_PYTHONS = f"http://{CACHE_HOST}:3142"
SIMONE = m.SIMONE
# What each machine's run script is, by system: the pinned downloads go in the bundle per system
SYSTEM = {"sandbox": "windows", "simone-windows": "windows", "mac": "mac", "simone-vm": "linux", "wsl": "linux"}

# A step's outcome (the design's three, and a step that didn't run)
PASSED = "passed"
PRODUCT_FAILURE = "product failure"
MACHINE_FAULT = "machine fault"
SKIPPED = "skipped"
MACHINE_AREA = "machine"  # the machine's own steps, on either side: their failure is a machine fault
# uv's own words when a download gave it no bytes for as long as it waits (UV_HTTP_TIMEOUT)
DOWNLOAD_TIMED_OUT = "Try increasing UV_HTTP_TIMEOUT"


# --- output: each machine's lines, to the console and its own log --------------------------------------------------

# The machine whose run this thread is: its lines get its name in front (when the run has several) and go to its log
_out: contextvars.ContextVar[tuple[str, IO[str]] | None] = contextvars.ContextVar("out", default=None)


def say(text: str) -> None:
    out = _out.get()
    if out is None:
        with m.SAY_LOCK:
            print(text, flush=True)
        return
    prefix, log = out
    with m.SAY_LOCK:
        for line in text.splitlines() or [""]:
            print(f"{prefix}{line}", flush=True)
            log.write(line + "\n")
        log.flush()


m.say = say  # the queue's lines (waiting for a turn, a lease taken over) go to the machine's output too


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, **kw)


def stream(cmd: list[str], *, limit_s: float | None = None, **kw) -> int:
    """Run a command whose output is the machine's story (the run script inside it): each line said as it comes.
    Past ``limit_s`` it is killed and ``subprocess.TimeoutExpired`` raised."""
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True,
                          encoding="utf-8", errors="replace", **kw) as proc:
        assert proc.stdout is not None
        ended = threading.Event()

        def end() -> None:
            ended.set()
            proc.kill()

        timer = threading.Timer(limit_s, end) if limit_s else None
        if timer:
            timer.daemon = True
            timer.start()
        part = _part.get()
        try:
            for line in proc.stdout:
                said = ev.parse_marker(line)
                if said is None:
                    say(line.rstrip("\n"))
                elif part is not None:  # a step's start or end inside the machine: the lab's live event, not a line
                    part.said(said)
            code = proc.wait()
        finally:
            if timer:
                timer.cancel()
        if ended.is_set():
            raise subprocess.TimeoutExpired(cmd, limit_s)
        return code


# --- a step and its outcome ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Step:
    area: str  # the area it sits in, or ``machine`` for the machine's own
    step: str
    outcome: str  # PASSED, PRODUCT_FAILURE, MACHINE_FAULT or SKIPPED
    seconds: int
    detail: str
    log: str  # relative to the machine's folder
    tests: dict | None = None  # a test suite's results, when the step ran one (suites.py: ``<its log>.tests.json``)
    group: str = ""  # its group inside its area, for people (steps.sh's ``group``); '' for the machine's own
    stage: str = ""  # where it sits in the machine's flow (lab_events.py): setup, probe, an area, end


def outcome_of(area: str, ok: str) -> str:
    """A step's outcome from where it sits: a machine step that failed is a machine fault, an area's a product
    failure."""
    if ok == "yes":
        return PASSED
    if ok == "skip":
        return SKIPPED
    return MACHINE_FAULT if area == MACHINE_AREA else PRODUCT_FAILURE


def download_timed_out(log: Path) -> bool:
    """Whether a failed step's log holds uv's words for a download that timed out: the package cache or the network
    didn't deliver a file, which is the machine's fault wherever the step sits (a fix: with six machines downloading
    at once, Windows 10's core install failed so and was counted a product failure, with no second try)."""
    try:
        return DOWNLOAD_TIMED_OUT in log.read_text(encoding="utf-8", errors="replace")
    except OSError:  # no log to read: the step stays what its place says
        return False


def suite_results(log: Path) -> dict | None:
    """What a step that ran a test suite left beside its log (suites.py: ``<its log>.tests.json``), or None."""
    path = log.with_name(log.name.removesuffix(".log") + ".tests.json")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:  # said in the step's detail: the suite ran, its results can't be read
        return {"unreadable": f"{path.name}: {type(e).__name__}: {e}"}


def read_steps(path: Path, folder: str) -> list[Step]:
    """The steps a machine wrote (steps.sh, steps.ps1: ``area|step|ok|seconds|detail|log|group``), their logs
    relative to the machine's folder (``folder``: where its results are). A line cut off (the machine stopped as it
    wrote) is left out; a line with no group (a bundle from before groups) has none. A step that ran a test suite
    carries its results, and says them in its detail."""
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except FileNotFoundError:
        return []
    steps: list[Step] = []
    for line in text.splitlines():
        parts = line.rstrip("\r").split("|", 6)
        if len(parts) not in (6, 7) or parts[2] not in ("yes", "no", "skip") or not parts[3].isdigit():
            continue
        area, name, ok, seconds, detail, log = parts[:6]
        group = parts[6] if len(parts) == 7 else ""
        tests = suite_results(path.parent / log) if log else None
        if tests is not None:
            detail = tests.get("summary") or f"{detail}; its tests' results unreadable ({tests.get('unreadable')})"
        outcome = outcome_of(area, ok)
        if outcome == PRODUCT_FAILURE and log and download_timed_out(path.parent / log):
            outcome = MACHINE_FAULT
            detail = f"{detail}: a download timed out (the package cache or the network, not the product)"
        steps.append(Step(area, name, outcome, int(seconds), detail,
                          f"{folder}/{log}" if log else "output.log", tests, group))
    return steps


def suites_left_out(steps: list[Step]) -> list[Step]:
    """A failed step for each suite of the tests area that has no step at all, when the area ran: its run script
    stopped short of it, or passed over it. Skipped suites have their own line; without this, a script that errored
    on every suite left only the area's set-up steps, which passed, and the area read as passed."""
    if not any(s.area == "tests" for s in steps):
        return []
    have = {s.step for s in steps if s.area == "tests"}
    return [Step("tests", x.step, PRODUCT_FAILURE, 0, "never ran: the area's script left it out (see output.log)",
                 "output.log", stage=ev.inside_stage("tests"))
            for x in suites.suites().values() if x.step not in have]


class MachineFault(Exception):
    """One of the machine's own steps failed: its part of the run ends here, and is tried once more."""


@dataclass
class Part:
    """One try of a machine's part of the run: the runner's own machine steps and, where ``inside()`` was called, the
    steps the machine wrote."""

    dir: Path  # the machine's folder
    results: Path  # where the machine's results land
    steps: list[Step | None] = field(default_factory=list)  # None: where the machine's own file goes
    machine: str = ""  # its name and which try this is, for the lab's events
    attempt: int = 1

    def stage(self) -> str:
        """Where a runner's step sits: before the machine ran (setup), or after (end)."""
        return ev.END if None in self.steps else ev.SETUP

    def record(self, name: str, ok: bool, seconds: float, detail: str) -> None:
        self.steps.append(Step(MACHINE_AREA, name, PASSED if ok else MACHINE_FAULT, int(seconds), detail,
                               "output.log", stage=self.stage()))
        ev.send(ev.STEP, "end", machine=self.machine, attempt=self.attempt, stage=self.stage(), group="", name=name,
                outcome=PASSED if ok else MACHINE_FAULT, seconds=int(seconds), detail=detail)
        say(f"{'PASS' if ok else 'FAIL'} {name}: {detail}" + ("" if ok else " (a machine fault)"))

    def said(self, line: dict) -> None:
        """A step's start or end the machine said on its output (steps.sh, steps.ps1): the lab's live event."""
        where = {"machine": self.machine, "attempt": self.attempt, "stage": ev.inside_stage(line["area"]),
                 "group": line["group"], "name": line["name"]}
        if line["phase"] == "start":
            ev.send(ev.STEP, "start", **where)
        else:
            ev.send(ev.STEP, "end", **where, outcome=ev.outcome_of(line["area"], line["ok"]), seconds=line["seconds"],
                    detail=line["detail"])

    @contextlib.contextmanager
    def life(self, name: str) -> Iterator[None]:
        """One of the machine's own steps on the runner's side: timed, and its failure a machine fault."""
        start = time.monotonic()
        ev.send(ev.STEP, "start", machine=self.machine, attempt=self.attempt, stage=self.stage(), group="", name=name)
        try:
            yield
        except subprocess.TimeoutExpired as e:
            detail = f"ended at its time limit ({int(e.timeout or 0)} s)"
        except subprocess.CalledProcessError as e:
            err = (e.stderr.decode(errors="replace") if isinstance(e.stderr, bytes) else e.stderr or "").strip()
            detail = f"exit {e.returncode}" + (f": {err.splitlines()[-1][-200:]}" if err else "")
        except SystemExit as e:  # the words a step stopped with
            detail = str(e.code)
        except OSError as e:
            detail = f"{type(e).__name__}: {e}"
        else:
            self.record(name, True, time.monotonic() - start, "as expected")
            return
        self.record(name, False, time.monotonic() - start, detail)
        raise MachineFault(f"{name}: {detail}")

    def inside(self) -> None:
        if None not in self.steps:
            self.steps.append(None)

    def machine_steps(self) -> list[Step]:
        return read_steps(self.results / "steps.txt", self.results.name)

    def end_check(self, place: str) -> None:
        """The run inside reached its end: a machine that went away mid-run (or a run script cut off) is the
        machine's fault. Not asked again when the machine already said which of its steps failed."""
        if any(s.outcome == MACHINE_FAULT for s in self.machine_steps()):
            return
        with self.life(f"the run reached its end in {place}"):
            if not (self.results / "finished").is_file():
                raise SystemExit("it stopped before its end: the machine went away, or its run script stopped (see "
                                 "output.log)")

    def inside_steps(self) -> list[Step]:
        """The steps the machine's results hold, each in its stage. A machine step with no log of its own is a host's
        (simone-vm.sh's: the machine made, the results out): before the first step with a log it is the set-up, after
        it the end; the probe's steps and the areas' have logs."""
        out: list[Step] = []
        began = False
        for s in self.machine_steps():
            if s.area == MACHINE_AREA and s.log == "output.log":
                out.append(replace(s, stage=ev.END if began else ev.SETUP))
                continue
            began = True
            out.append(replace(s, stage=ev.inside_stage(s.area)))
        return out + suites_left_out(out)

    def all_steps(self) -> list[Step]:
        out: list[Step] = []
        for s in self.steps:
            out.extend(self.inside_steps() if s is None else [s])
        if None not in self.steps:
            out.extend(self.inside_steps())
        return out


# The part of the run this thread is in, so the machine's start and end lines (``stream``) go to its events
_part: contextvars.ContextVar[Part | None] = contextvars.ContextVar("part", default=None)


# --- before the run ------------------------------------------------------------------------------------------------


def precheck(picked: list[m.Machine], *, cache: bool) -> list[str]:
    """What must hold before anything starts; each problem in words (none: the run can start)."""
    problems: list[str] = []
    if not (REPO / ADMIN_PAGES / "index.html").is_file():
        problems.append(f"The admin pages aren't built here ({REPO / ADMIN_PAGES}): npm --prefix admin_frontend run "
                        "package:python")
    if cache or any(x.host is m.SIMONE_HOST for x in picked):
        ok = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", SIMONE, "true"],
                            capture_output=True, check=False).returncode == 0
        if not ok:
            problems.append("Simone doesn't answer SSH (ssh simone): its machines, its leases and the cache are there")
        else:
            for x in picked:
                if x.vm is not None and not m.vm_state(x.vm.domain):
                    doc = "macos-test-vm.md" if x.kind == "mac" else "windows-test-vms.md"
                    problems.append(f"Simone has no {x.vm.domain} machine (aicam's docs/{doc})")
    if any(x.kind == "sandbox" for x in picked) and not Path(sandbox_exe()).is_file():
        problems.append("Windows Sandbox isn't switched on. In an administrator PowerShell: Enable-WindowsOptionalFeature "
                        "-Online -FeatureName Containers-DisposableClientVM -All, then restart.")
    if any(x.kind == "wsl" for x in picked) and not shutil.which("wsl.exe"):
        problems.append("WSL isn't installed on this PC")
    return problems


def new_run(root: Path, picked: list[m.Machine]) -> Path:
    """The run's folder, named by its id: this PC's time and its machines (two runs started in one second differ)."""
    base = f"{datetime.now().astimezone():%Y%m%d-%H%M%S}-{'+'.join(x.name for x in picked)}"
    (root / "runs").mkdir(parents=True, exist_ok=True)
    for n in range(1, 100):
        run_dir = root / "runs" / (base if n == 1 else f"{base}-{n}")
        try:
            run_dir.mkdir()
            return run_dir
        except FileExistsError:
            continue
    raise SystemExit(f"No free run folder for {base}")


def write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def write_text(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


# --- the bundle ----------------------------------------------------------------------------------------------------


# What the cache on Simone is made of
CACHE_FILES = ("cache-start.sh", "pypi_cache.py", "python_mirror.py")


def start_cache() -> None:
    """Start the package cache on Simone when it isn't running (cache-start.sh): PyPI and uv's Pythons."""
    run(["ssh", SIMONE, "mkdir -p hiro-fresh"], timeout=60)
    run(["scp", "-q", *(str(HERE / name) for name in CACHE_FILES), f"{SIMONE}:hiro-fresh/"], timeout=120)
    run(["ssh", SIMONE, "bash hiro-fresh/cache-start.sh"], timeout=600)


def cache_mb() -> float | None:
    """The package cache's size on Simone, in MB; None when it can't be read. What a run downloaded from the internet
    is what it grew by (with another run through the cache at the same time, both runs' downloads)."""
    try:
        done = subprocess.run(["ssh", "-o", "BatchMode=yes", SIMONE, "du -sm hiro-fresh/cache"], capture_output=True,
                              text=True, timeout=300, check=False)
        return float(done.stdout.split()[0])
    except (subprocess.TimeoutExpired, OSError, IndexError, ValueError):
        return None  # no measure for this run: its list's download size then reads the runs before it


def folder_mb(folder: Path) -> float:
    """What the files under a folder hold, in MB (the pinned downloads kept on the PC)."""
    return sum(f.stat().st_size for f in folder.rglob("*") if f.is_file()) / 2**20 if folder.is_dir() else 0.0


def pinned_downloads(system: str) -> list[tuple[str, str]]:
    """What the core downloads on a fresh machine of that system, as (address, SHA-256): what the run preloads."""
    from hiro_commons.winsw_service import WINSW_SHA256, WINSW_URL
    from hirocli import caddy_release

    archive, sha256 = caddy_release.ARCHIVES[(system, "amd64")]
    files = [(f"{caddy_release.RELEASE_URL}/{archive}", sha256)]
    if system == "windows":
        files.append((WINSW_URL, WINSW_SHA256))
    return files


def fill_downloads(kept: Path, out: Path, system: str) -> None:
    """Put the pinned downloads of that system in ``out``, downloaded into ``kept`` only when it lacks them."""
    from hiro_commons.fetch import fetch_checked, shared_name

    from hirocli import cpp_runtime

    out.mkdir(parents=True)
    for url, sha256 in pinned_downloads(system):
        name = shared_name(url, sha256)
        if fetch_checked(url, kept / name, sha256):
            say(f"Downloaded once, kept in {kept}: {name}")
        shutil.copy2(kept / name, out / name)
    if system == "windows":
        installer = kept / cpp_runtime.INSTALLER
        if not installer.is_file():
            part = installer.with_name(installer.name + ".part")
            with urllib.request.urlopen(cpp_runtime.INSTALLER_URL, timeout=600) as response, part.open("wb") as fh:  # noqa: S310 — Microsoft's fixed link
                shutil.copyfileobj(response, fh)
            if cpp_runtime.SIGNER not in cpp_runtime.signer_of(part):
                part.unlink()
                raise SystemExit(f"{cpp_runtime.INSTALLER_URL} isn't signed by Microsoft: nothing kept")
            part.replace(installer)
            say(f"Downloaded once, kept in {kept}: {installer.name}")
        shutil.copy2(installer, out / installer.name)


# What every machine's run needs from this folder, beside the core and Hello: the step contract, the run scripts, the
# log reader, the test suites' runner; and each area's scripts (areas/)
BUNDLE_SCRIPTS = ("steps.sh", "steps.ps1", "run-linux.sh", "run-windows.ps1", "run-mac.sh", "read_logs.py",
                  "suites.py")


PYPI_CORE = "https://pypi.org/pypi/hiroleague/json"


def newest_on_pypi(tags: list[str], on_pypi: set[str]) -> str | None:
    """The newest of a commit's version tags (newest first) that PyPI holds, without its ``v``."""
    return next((t.removeprefix("v") for t in tags if t.removeprefix("v") in on_pypi), None)


def release_version() -> str:
    """The core's last release on PyPI, which the upgrade area installs: the newest version tag this commit has that
    PyPI holds (``v0.2.0`` is ``0.2.0``). A deploy tags its release (build-kit/work/release.py), and only some
    releases are published to PyPI, so the newest tag alone may not be there."""
    tags = run(["git", "-C", str(REPO), "tag", "--merged", "HEAD", "--list", "v[0-9]*", "--sort=-v:refname"],
               capture_output=True, text=True).stdout.split()
    with urllib.request.urlopen(PYPI_CORE, timeout=30) as answer:
        on_pypi = set(json.load(answer)["releases"])
    release = newest_on_pypi(tags, on_pypi)
    if release is None:
        raise SystemExit(f"None of this commit's releases ({', '.join(tags) or 'no v* tag'}) is on PyPI: the upgrade "
                         "area installs the last one from there")
    return release


def _writable_then_again(func: Callable, path: str, _exc: BaseException) -> None:
    """rmtree's retry for a read-only file (npm's, git's), which Windows refuses to delete."""
    os.chmod(path, 0o700)
    func(path)


def build_codehiro(out: Path) -> str:
    """CodeHiro's wheels (the app and the kits' it pins) in ``out``, built from its checkout's committed HEAD as its
    deploy builds them (build-kit/package.py, its UI built by npm). Its tree is a copy beside this core, so its paths to
    ../../hiroleague find this core's kits. Returns its commit."""
    commit = run(["git", "-C", str(CODEHIRO), "rev-parse", "--short", "HEAD"], capture_output=True,
                 text=True).stdout.strip()
    work = REPO.parent / ".lab-codehiro"
    if work.exists():
        shutil.rmtree(work, onexc=_writable_then_again)
    archive = run(["git", "-C", str(CODEHIRO), "archive", "--format=tar", "HEAD"], capture_output=True).stdout
    try:
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(work, filter="data")
        run([sys.executable, str(REPO / "build-kit" / "package.py"), str(work), "--out", str(out)], cwd=REPO)
    finally:  # the copy (its node_modules too) isn't kept beside the checkouts
        shutil.rmtree(work, onexc=_writable_then_again)
    (out / "COMMIT").write_text(commit + "\n", encoding="utf-8")
    return commit


def build_bundle(out: Path, *, close: bool, cache: bool, areas: tuple[str, ...] = ("install",)) -> str:
    """The bundle as it ships; returns the commit it holds."""
    commit = run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = run(["git", "-C", str(REPO), "status", "--porcelain", "--untracked-files=no"], capture_output=True,
                text=True).stdout.strip()
    if dirty:
        say(f"Note: this checkout has uncommitted changes; the bundle holds the commit {commit} only.")
    pages = REPO / ADMIN_PAGES
    say(f"Bundle: the core's packages at {commit}, with its admin pages, its code, Hello's wheels → {out}")
    python = sys.executable
    run([python, str(REPO / "build-kit" / "package.py"), "--core", "--rev", "HEAD", "--admin-pages", str(pages),
         "--out", str(out / "hiroleague")], cwd=REPO)
    say(f"The core's packages carry {(out / 'hiroleague' / 'VERSION').read_text(encoding='utf-8').strip()}")
    # The same commit's code: the tests area tests it (never the packages, which ship no tests), and the run's scripts
    # come from it
    archive = run(["git", "-C", str(REPO), "archive", "--format=tar", "HEAD"], capture_output=True).stdout
    core = out / "hiroleague-code"
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(core, filter="data")
    shutil.copytree(pages, core / ADMIN_PAGES, dirs_exist_ok=True)
    hello = out / "hello"
    run([python, str(REPO / "build-kit" / "package.py"), str(REPO / "build-kit" / "test-app"), "--out", str(hello),
         "--ui-built"], cwd=REPO)
    run([python, str(REPO / "build-kit" / "test-app" / "variants.py"), "--out", str(hello)], cwd=REPO)
    # The scripts as committed (the core's own tree in the bundle), so the run tests one commit
    scripts = core / "build-kit" / "fresh-install"
    for script in BUNDLE_SCRIPTS:
        shutil.copy2(scripts / script, out / script)
    shutil.copytree(scripts / "areas", out / "areas")
    (out / "COMMIT").write_text(commit + "\n", encoding="utf-8")
    if "upgrade" in areas:  # the release the upgrade area starts from
        (out / "RELEASE").write_text(release_version() + "\n", encoding="utf-8", newline="\n")
    if "onboarding" in areas:  # the onboarding area pairs CodeHiro through the core
        say(f"Bundle: CodeHiro at {build_codehiro(out / 'codehiro')}, from {CODEHIRO}")
    if close:
        (out / "CLOSE").write_text("close the machine when the run ends\n", encoding="utf-8")
    if cache:  # the run scripts point the machine's uv at the cache (--fresh: no file, the internet as a person's)
        # \n alone: written on Windows, a \r\n ended up inside the Linux machine's uv settings
        (out / "CACHE").write_text(f"{CACHE_INDEX} {CACHE_PYTHONS}\n", encoding="utf-8", newline="\n")
    return commit


def bundle_tar(run_dir: Path, bundle: Path) -> Path:
    """The bundle as one file, made once per run (before the machines start): what is copied to a machine on Simone."""
    tar = run_dir / "bundle.tar"
    if not tar.is_file():
        with tarfile.open(tar, "w") as out:
            out.add(bundle, arcname=".")
    return tar


# --- the run, as every machine gets it -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Run:
    id: str
    dir: Path
    root: Path
    bundle: Path
    tar: Path | None
    keep: bool
    wait_s: float
    several: bool
    areas: tuple[str, ...] = ("install",)
    commit: str = ""


def wait_for_end(results: Path, timeout_s: float, *, alive: Callable[[], bool] = lambda: True,
                 poll_s: float = 10, sleep: Callable[[float], None] = time.sleep) -> None:
    """Wait until the machine's run writes ``finished``; SystemExit when the machine is gone first (``alive``) or the
    time is up."""
    deadline = time.monotonic() + timeout_s
    while not (results / "finished").is_file():
        if not alive():
            sleep(poll_s)  # it writes ``finished`` just before it closes itself
            if (results / "finished").is_file():
                return
            raise SystemExit("it closed before its run ended")
        if time.monotonic() > deadline:
            raise SystemExit(f"its run didn't end within {timeout_s / 60:.0f} min")
        sleep(poll_s)


# --- Windows Sandbox -----------------------------------------------------------------------------------------------


def sandbox_exe() -> str:
    return shutil.which("WindowsSandbox.exe") or r"C:\Windows\System32\WindowsSandbox.exe"


def wsb(bundle: Path, results: Path, areas: tuple[str, ...] = ("install",)) -> str:
    """The Sandbox's configuration: the bundle read-only, the results writable, the run script at logon."""
    command = (f"powershell.exe -NoProfile -ExecutionPolicy Bypass -File {SANDBOX_BUNDLE}\\run-windows.ps1 "
               f"-Bundle {SANDBOX_BUNDLE} -Results {SANDBOX_RESULTS} -Areas {','.join(areas)} "
               f"-CoreName {m.MACHINES['sandbox'].core_name}")
    return f"""<Configuration>
  <Networking>Enable</Networking>
  <MemoryInMB>{m.MACHINES["sandbox"].memory_mb}</MemoryInMB>
  <MappedFolders>
    <MappedFolder>
      <HostFolder>{bundle}</HostFolder>
      <SandboxFolder>{SANDBOX_BUNDLE}</SandboxFolder>
      <ReadOnly>true</ReadOnly>
    </MappedFolder>
    <MappedFolder>
      <HostFolder>{results}</HostFolder>
      <SandboxFolder>{SANDBOX_RESULTS}</SandboxFolder>
      <ReadOnly>false</ReadOnly>
    </MappedFolder>
  </MappedFolders>
  <LogonCommand>
    <Command>{command}</Command>
  </LogonCommand>
</Configuration>
"""


def sandbox_open() -> bool:
    """Whether a Sandbox runs (``wsb list``); a Windows without wsb can't tell, so it is taken as running."""
    boxes = m.sandboxes()
    return boxes is None or bool(boxes)


def run_windows(r: Run, areas: tuple[str, ...], part: Part) -> None:
    if m.sandboxes():  # the lease is this run's, so the open one is a person's: only one Sandbox runs at a time
        raise m.Skipped("A Windows Sandbox is already open, not a run's: close it, then run again")
    part.results.mkdir(parents=True, exist_ok=True)
    config = part.dir / "fresh.wsb"
    config.write_text(wsb(r.bundle, part.results, areas), encoding="utf-8")
    say(f"Windows Sandbox: {config}")
    try:
        with part.life("the Sandbox started its run"):
            subprocess.Popen([sandbox_exe(), str(config)])
            deadline = time.monotonic() + _SANDBOX_START_S
            while not (part.results / "started").is_file():
                if time.monotonic() > deadline:
                    raise SystemExit(f"its run script didn't start within {_SANDBOX_START_S // 60} min")
                time.sleep(5)
        part.inside()
        with part.life("the Sandbox stayed up through its run"):
            wait_for_end(part.results, _WAIT_S, alive=sandbox_open)
    finally:
        if not r.keep:
            # run-windows.ps1 shuts it down at its end; one that didn't (a timeout, a script stopped early) is closed
            deadline = time.monotonic() + 90
            while m.sandboxes() and time.monotonic() < deadline:
                time.sleep(5)
            if m.sandboxes():
                say("The Sandbox didn't close by itself: closed")
                m.stop_sandboxes()
            part.record("the Sandbox closed", not m.sandboxes(), "as expected" if not m.sandboxes() else "it still runs")
    part.end_check("the Sandbox")


# --- WSL -----------------------------------------------------------------------------------------------------------


def wsl(*args: str, **kw) -> subprocess.CompletedProcess:
    return run(["wsl.exe", *args], **kw)


def pristine_image(root: Path) -> Path:
    """Ubuntu 24.04 as it comes, exported once: each run imports a new distro from it."""
    image = root / "ubuntu-24.04.tar"
    if image.is_file():
        return image
    name = "hiro-fresh-image"
    say(f"First run: downloading {UBUNTU} once → {image}")
    wsl("--install", UBUNTU, "--name", name, "--location", str(root / "image-distro"), "--no-launch")
    try:
        wsl("--export", name, str(image))
    finally:
        subprocess.run(["wsl.exe", "--unregister", name], check=False)
    return image


def to_linux(path: Path) -> str:
    """A Windows path as WSL mounts it: C:\\a\\b → /mnt/c/a/b."""
    return "/mnt/" + path.drive[0].lower() + path.as_posix()[2:]


SETUP = f"""set -e
useradd -m -s /bin/bash -G sudo {PERSON}
echo '{PERSON} ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/{PERSON}
# No Windows programs and no Windows PATH inside: a fresh machine has neither
printf '[boot]\\nsystemd=true\\n[user]\\ndefault={PERSON}\\n[interop]\\nenabled=false\\nappendWindowsPath=false\\n' > /etc/wsl.conf
"""


def run_linux(r: Run, areas: tuple[str, ...], part: Part) -> None:
    name = f"hiro-fresh-{r.id}"
    part.results.mkdir(parents=True, exist_ok=True)
    try:
        with part.life("the distro made"):
            image = pristine_image(r.root)
            wsl("--import", name, str(part.dir / "distro"), str(image), timeout=900)
            wsl("-d", name, "-u", "root", "--", "bash", "-c", SETUP, timeout=300)
            wsl("--terminate", name, timeout=120)  # the next start has systemd and the person
        home_bundle = f"/home/{PERSON}/hiro-test"
        with part.life("the bundle copied in"):
            wsl("-d", name, "-u", PERSON, "--", "cp", "-r", to_linux(r.bundle), home_bundle, timeout=900)
        part.inside()
        say(f"WSL {name}: the run inside (its output below)")
        with part.life("the run inside ended in time"):
            stream(["wsl.exe", "-d", name, "-u", PERSON, "--cd", "~", "--", "env",
                    f"HIRO_FRESH_NAME={m.MACHINES['linux'].core_name}", "bash", f"{home_bundle}/run-linux.sh",
                    home_bundle, to_linux(part.results), ",".join(areas)], limit_s=_WAIT_S)
    finally:
        if r.keep:
            say(f"Kept: wsl -d {name}   (remove it: hiro-work lab release linux)")
        else:
            subprocess.run(["wsl.exe", "--unregister", name], check=False)
    part.end_check("the distro")


# --- Simone: a throwaway virtual machine per distribution ---------------------------------------------------------


def run_simone(r: Run, machine: m.Machine, areas: tuple[str, ...], part: Part) -> None:
    """One throwaway machine on Simone (simone-vm.sh: libvirt, the distribution's cloud image). Its own steps on
    Simone come back in its results (simone-vm.sh), before the steps inside it."""
    name = f"{r.id}-{machine.name}"
    remote = f"{m.SIMONE_RUNS}/{name}"
    assert r.tar is not None
    with part.life("the bundle copied to Simone"):
        # A second try starts clean: the first's results are in try-1 on the PC
        run(["ssh", SIMONE, f"rm -rf {remote}/results {remote}/machine-steps.txt {remote}/machine-end.txt; "
                            f"mkdir -p {remote}"], timeout=60)
        run(["scp", "-q", str(r.tar), str(HERE / "simone-vm.sh"), f"{SIMONE}:{remote}/"], timeout=1800)
    part.inside()
    say(f"Simone: {machine.name} in a throwaway machine (its output below)")
    # simone-vm.sh's own limit ends it with its cleanup; this one only if Simone itself stops answering
    with part.life("Simone's part ended in time"):
        stream(["ssh", *SSH_ALIVE, SIMONE, f"HIRO_FRESH_NAME={machine.core_name}", "timeout", "-k", "60",
                str(SIMONE_RUN_S), "bash", f"{remote}/simone-vm.sh",
                machine.name, name, ",".join(areas), *(["--keep"] if r.keep else [])], limit_s=SIMONE_RUN_S + 300)
    with part.life("the results copied back from Simone"):
        run(["scp", "-q", "-r", f"{SIMONE}:{remote}/results", str(part.dir)], capture_output=True, timeout=600)
    part.end_check("the machine")


# --- the macOS test VM on Simone (aicam's docs/macos-test-vm.md) ---------------------------------------------------

MAC_HOME = "hiro-test"  # the bundle and the results, in the person's home on the Mac
_MAC_BOOT_S = 300  # it boots in about 20 s


def mac_answers(vm: m.KeptVM) -> bool:
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", vm.ssh, "true"],
                          capture_output=True, check=False).returncode == 0


def wait_mac_up(vm: m.KeptVM) -> None:
    deadline = time.monotonic() + _MAC_BOOT_S
    while not mac_answers(vm):
        if time.monotonic() > deadline:
            raise SystemExit(f"{vm.domain} has no SSH after {_MAC_BOOT_S // 60} min: look at its screen (aicam's "
                             "tools/macos-test/macos-test.sh shot)")
        time.sleep(5)


def run_mac(r: Run, machine: m.Machine, areas: tuple[str, ...], part: Part) -> None:
    """A macOS test VM from its snapshot ``ready``: the probe and the areas picked; a restart of the Mac when an
    area asks for one, then that area's part after it and the areas that follow (run-mac.sh)."""
    vm = machine.vm
    assert vm is not None
    part.results.mkdir(parents=True, exist_ok=True)
    script = (f"HIRO_FRESH_NAME={machine.core_name} bash {MAC_HOME}/run-mac.sh {MAC_HOME} {MAC_HOME}/results "
              f"{','.join(areas)}")
    try:
        with part.life("put back to its snapshot"):
            m.stop_mac(vm)
        with part.life("started"):
            run(["ssh", SIMONE, f"{m.VIRSH} start {vm.domain}"], capture_output=True, timeout=120)
        with part.life("answers SSH"):
            wait_mac_up(vm)
        with part.life("the bundle copied in"):
            run(["scp", "-q", str(r.tar), f"{vm.ssh}:bundle.tar"], timeout=1800)
            run(["ssh", vm.ssh, f"mkdir {MAC_HOME} && tar -xf bundle.tar -C {MAC_HOME}"], timeout=300)
        part.inside()
        say("Mac: the run inside (its output below)")
        with part.life("the run inside ended in time"):
            code = stream(["ssh", *SSH_ALIVE, vm.ssh, script], limit_s=_WAIT_S)
        if code == 255:  # ssh's own: the connection, not the script
            with part.life("stayed reachable through its run"):
                if not mac_answers(vm):
                    raise SystemExit("the Mac stopped answering during its run (ssh exit 255)")
        wanted = subprocess.run(["ssh", vm.ssh, f"test -s {MAC_HOME}/results/restart"], capture_output=True,
                                check=False, timeout=60).returncode == 0
        if wanted:
            with part.life("restarted, answers SSH again"):
                say("Mac: restarting it (an area asked)")
                # ssh ends with the connection the restart drops
                subprocess.run(["ssh", vm.ssh, "sudo shutdown -r now"], capture_output=True, check=False, timeout=60)
                time.sleep(20)  # it still answers SSH as it goes down
                wait_mac_up(vm)
            with part.life("the run after the restart ended in time"):
                stream(["ssh", *SSH_ALIVE, vm.ssh, f"{script} restart"], limit_s=_WAIT_S)
        with part.life("the results copied out"):
            archive = run(["ssh", vm.ssh, f"tar -cf - -C {MAC_HOME}/results ."], capture_output=True, timeout=600)
            with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar_file:
                tar_file.extractall(part.results, filter="data")
    finally:
        if r.keep:
            say(f"Kept running: ssh {vm.ssh}   (put it back: hiro-work lab release {machine.name})")
        else:
            try:
                m.stop_mac(vm)
                part.record("shut down and put back to its snapshot", True, 0, "as expected")
            except SystemExit as e:
                part.record("shut down and put back to its snapshot", False, 0, str(e.code))
    part.end_check("the Mac")


# --- the Windows test VMs on Simone (aicam's docs/windows-test-vms.md) ---------------------------------------------

WIN_HOME = r"C:\fresh"  # the bundle and the results on the Windows VM (the Sandbox's folders' names)
_WIN_BOOT_S = 300  # it boots in about a minute


def windows_answers(vm: m.KeptVM) -> bool:
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", vm.ssh, "exit 0"],
                          capture_output=True, check=False).returncode == 0


def run_simone_windows(r: Run, machine: m.Machine, areas: tuple[str, ...], part: Part) -> None:
    """A Windows test VM from its snapshot ``ready``, driven over SSH (its shell is PowerShell): the bundle in,
    run-windows.ps1 for the areas picked, the results out."""
    vm = machine.vm
    assert vm is not None
    part.results.mkdir(parents=True, exist_ok=True)
    try:
        with part.life("put back to its snapshot"):
            m.stop_windows(vm)
        with part.life("started"):
            run(["ssh", SIMONE, f"{m.VIRSH} start {vm.domain}"], capture_output=True, timeout=120)
        with part.life("answers SSH"):
            deadline = time.monotonic() + _WIN_BOOT_S
            while not windows_answers(vm):
                if time.monotonic() > deadline:
                    raise SystemExit(f"no SSH after {_WIN_BOOT_S // 60} min: look at its screen (aicam's "
                                     "docs/windows-test-vms.md)")
                time.sleep(5)
        with part.life("the bundle copied in"):
            run(["ssh", vm.ssh, f"New-Item -ItemType Directory -Force {WIN_HOME}\\bundle, {WIN_HOME}\\results "
                                "| Out-Null"], timeout=60)
            run(["scp", "-q", str(r.tar), f"{vm.ssh}:C:/fresh/bundle.tar"], timeout=1800)
            # CLOSE is the Sandbox's (it shuts itself down at its run's end): this machine is shut down from here,
            # after its results are out
            run(["ssh", vm.ssh, f"tar -xf {WIN_HOME}\\bundle.tar -C {WIN_HOME}\\bundle; Remove-Item {WIN_HOME}\\bundle.tar, "
                                f"{WIN_HOME}\\bundle\\CLOSE -ErrorAction SilentlyContinue; exit 0"], timeout=600)
        part.inside()
        say(f"{machine.name}: the run inside (its output below)")
        with part.life("the run inside ended in time"):
            code = stream(["ssh", *SSH_ALIVE, vm.ssh,
                           f"powershell.exe -NoProfile -ExecutionPolicy Bypass -File {WIN_HOME}\\bundle\\run-windows.ps1 "
                           f"-Bundle {WIN_HOME}\\bundle -Results {WIN_HOME}\\results -Areas {','.join(areas)} "
                           f"-CoreName {machine.core_name}"], limit_s=_WAIT_S)
        if code == 255:  # ssh's own: the connection, not the script
            with part.life("stayed reachable through its run"):
                if not windows_answers(vm):
                    raise SystemExit(f"{vm.domain} stopped answering during its run (ssh exit 255)")
        with part.life("the results copied out"):
            run(["scp", "-q", "-r", f"{vm.ssh}:C:/fresh/results", str(part.dir)], capture_output=True, timeout=600)
    finally:
        if r.keep:
            say(f"Kept running: ssh {vm.ssh}   (put it back: hiro-work lab release {machine.name})")
        else:
            try:
                m.stop_windows(vm)
                part.record("shut down and put back to its snapshot", True, 0, "as expected")
            except SystemExit as e:
                part.record("shut down and put back to its snapshot", False, 0, str(e.code))
    part.end_check(vm.domain)


# --- one machine's part of the run ---------------------------------------------------------------------------------


def try_machine(r: Run, machine: m.Machine, areas: tuple[str, ...], machine_dir: Path, attempt: int = 1) -> list[Step]:
    """One try of the machine's part of the run: every step, in order (a machine fault among them ended it)."""
    part = Part(machine_dir, machine_dir / "results", machine=machine.name, attempt=attempt)
    token = _part.set(part)
    try:
        if machine.kind == "sandbox":
            run_windows(r, areas, part)
        elif machine.kind == "mac":
            run_mac(r, machine, areas, part)
        elif machine.kind == "simone-windows":
            run_simone_windows(r, machine, areas, part)
        elif machine.kind == "simone-vm":
            run_simone(r, machine, areas, part)
        else:
            run_linux(r, areas, part)
    except MachineFault as e:
        say(f"A machine fault: {e}")
    except m.Skipped:
        raise
    except Exception:  # noqa: BLE001 - the lab's own bug is no product failure; its traceback is in the output
        say(traceback.format_exc())
        part.record("the lab's runner", False, 0, "an unexpected error (its traceback is in output.log)")
    finally:
        _part.reset(token)
    return part.all_steps()


def faulted(steps: list[Step]) -> bool:
    return any(s.outcome == MACHINE_FAULT for s in steps)


def first_fault(steps: list[Step]) -> str:
    s = next(s for s in steps if s.outcome == MACHINE_FAULT)
    return f"{s.step}: {s.detail}"


def machine_result(machine: m.Machine, areas: tuple[str, ...], tries: list[list[Step]], *,
                   skipped: str | None = None) -> dict:
    """A machine's result: ran, skipped (with why) or machine fault, and every step of its last try (the first try's,
    when there were two, under ``first_try``)."""
    steps = tries[-1] if tries else []
    if skipped is not None:
        outcome, why = SKIPPED, skipped
    elif faulted(steps):
        outcome, why = MACHINE_FAULT, first_fault(steps)
    else:
        outcome, why = "ran", ""
    result = {"machine": machine.name, "system": machine.system, "host": machine.host.name, "areas": list(areas),
              "outcome": outcome, "why": why, "tries": len(tries),
              "passed": outcome == "ran" and all(s.outcome == PASSED for s in steps),
              "steps": [asdict(s) for s in steps]}
    if len(tries) > 1:
        result["first_try"] = {"why": first_fault(tries[0]), "steps": [asdict(s) for s in tries[0]]}
    return result


def event_steps(steps: list[dict], machine_dir: Path) -> list[dict]:
    """A machine's steps as its end event carries them: a failed step with its last log lines, secrets taken out."""
    return [{"stage": s.get("stage", ""), "group": s.get("group", ""), "step": s["step"], "outcome": s["outcome"],
             "seconds": s["seconds"], "detail": s["detail"],
             "tail": ev.tail(machine_dir / s["log"]) if s["outcome"] in (PRODUCT_FAILURE, MACHINE_FAULT) else ""}
            for s in steps]


def machine_end(result: dict, machine_dir: Path, *, kept: bool) -> dict:
    """A machine's end event (lab_events.py): its outcome and every step of each try, the truth its live steps are
    replaced by on the Lab page."""
    first = result.get("first_try")
    return ev.fit({"machine": result["machine"], "outcome": result["outcome"], "why": result["why"],
                   "kept": kept and result["outcome"] != SKIPPED, "steps": event_steps(result["steps"], machine_dir),
                   "first_try": event_steps(first["steps"], machine_dir) if first else None})


def waiting(machine: m.Machine, wait: str, why: str, memory: dict | None = None) -> None:
    """The queue's word that a machine waits, or that its host has the memory: the lab's event (machines.waits)."""
    host = ({"host_free_mb": memory["available_mb"] - memory.get("promised_mb", 0),
             "host_keeps_mb": memory["reserve_mb"]} if memory else {})
    if wait == "ready":
        if host:
            ev.send(ev.MACHINE, "progress", machine=machine.name, state="memory", **host)
        return
    ev.send(ev.MACHINE, "progress", machine=machine.name, state="waiting", wait=wait,
            why=why.removeprefix(f"{machine.name}: "), **host)


m.waits = waiting


def run_machine(r: Run, machine: m.Machine) -> dict:
    """One machine's part of the run, held through the queue, tried once more after a machine fault: its result."""
    machine_dir = r.dir / machine.name
    machine_dir.mkdir()
    areas = tuple(a for a in r.areas if a in machine.areas)
    with (machine_dir / "output.log").open("a", encoding="utf-8") as log:
        # Reset when the part ends: a thread that runs the next machine, or the caller, never writes to a closed log
        token = _out.set((f"[{machine.name}] " if r.several else "", log))
        try:
            result = _run_held(r, machine, areas, machine_dir)
            write_json(machine_dir / "result.json", result)
            write_text(machine_dir / "result.md", machine_md(result, r.commit))
            ev.send(ev.MACHINE, "end", **machine_end(result, machine_dir, kept=r.keep))
            return result
        finally:
            _out.reset(token)


def _run_held(r: Run, machine: m.Machine, areas: tuple[str, ...], machine_dir: Path) -> dict:
    if not areas:
        why = f"it runs none of the areas picked ({', '.join(r.areas)})"
        say(f"Skipped: {why}")
        return machine_result(machine, areas, [], skipped=why)
    tries: list[list[Step]] = []
    asked = time.monotonic()
    try:
        with m.hold(machine, r.id, wait_s=r.wait_s, keep=r.keep):
            ev.send(ev.MACHINE, "progress", machine=machine.name, state="running",
                    waited_s=int(time.monotonic() - asked))
            say(f"{machine.name}: {machine.system}; areas: {', '.join(areas)}")
            tries.append(try_machine(r, machine, areas, machine_dir))
            if faulted(tries[0]) and r.keep:
                say("A machine fault, and --keep: no second try, the machine is kept as it is to look inside")
            elif faulted(tries[0]) and again(machine, r.id, machine_dir, tries):
                tries.append(try_machine(r, machine, areas, machine_dir, attempt=2))
    except m.Skipped as e:
        say(f"Skipped: {e}")
        # The queue's words start with the machine's name, which the report already gives
        return machine_result(machine, areas, tries, skipped=str(e).removeprefix(f"{machine.name}: "))
    except m.HostAway as e:  # its host stopped answering for its leases: the machine's, never the product's
        say(f"Stopped: {e}")
        step = Step(MACHINE_AREA, "its host answers for its lease", MACHINE_FAULT, 0, str(e), "output.log",
                    stage=ev.END if tries else ev.SETUP)
        if tries:
            tries[-1].append(step)
        else:
            tries.append([step])
    return machine_result(machine, areas, tries)


def again(machine: m.Machine, run_id: str, machine_dir: Path, tries: list[list[Step]]) -> bool:
    """After a machine fault: the first try's results set aside (``try-1``, its steps' logs pointing there) and the
    machine made fresh; False when it can't be, and the fault stands."""
    say(f"A machine fault ({first_fault(tries[0])}): the machine made fresh, its part tried once more")
    try:
        if (machine_dir / "results").exists():
            (machine_dir / "results").rename(machine_dir / "try-1")
        tries[0] = [replace(s, log="try-1/" + s.log.removeprefix("results/") if s.log.startswith("results/") else s.log)
                    for s in tries[0]]
        m.make_fresh(machine, run_id)
    except (OSError, SystemExit, ValueError) as e:  # a results folder still in use, a machine that won't go back
        say(f"Not tried again: the machine couldn't be made fresh ({e})")
        return False
    return True


# --- the result and the report -------------------------------------------------------------------------------------

MARK = {PASSED: "PASS", PRODUCT_FAILURE: "**FAIL**", MACHINE_FAULT: "**FAULT**", SKIPPED: "SKIP"}


def steps_table(steps: list[dict]) -> list[str]:
    lines = ["| | Area | Step | Took | Detail | Log |", "|---|---|---|---|---|---|"]
    for s in steps:
        lines.append(f"| {MARK[s['outcome']]} | {s['area']} | {s['step']} | {s['seconds']} s | "
                     f"{s['detail'].replace('|', '/')} | [log]({s['log']}) |")
    return lines


def machine_md(result: dict, commit: str) -> str:
    """One machine's result, for people."""
    head = [f"# {result['system']}: {', '.join(result['areas']) or 'no area'}", "",
            f"The core at {commit} · {result['outcome']}" + (f": {result['why']}" if result["why"] else ""), ""]
    body = steps_table(result["steps"]) if result["steps"] else []
    if "first_try" in result:
        body += ["", f"## The first try: a machine fault ({result['first_try']['why']}), tried once more", "",
                 *steps_table(result["first_try"]["steps"])]
    return "\n".join(head + body + suites_md({result["machine"]: result})) + "\n"


def suite_steps(results: dict[str, dict]) -> list[tuple[dict, dict]]:
    """Each machine's steps that ran a test suite and left its results (suites.py)."""
    return [(r, s) for r in results.values() for s in r["steps"] if s.get("tests") and "unreadable" not in s["tests"]]


def tests_words(steps: list[dict]) -> str:
    """The tests an area's suites ran, in a few words: what passed, failed and didn't run."""
    ran = [s["tests"] for s in steps if s.get("tests") and "unreadable" not in s["tests"]]
    if not ran:
        return ""
    failed = sum(len(t["failed"]) for t in ran)
    not_run = sum(len(t["skipped"]) + len(t["not_run"]) for t in ran)
    passed = sum(t["total"] - len(t["failed"]) - len(t["skipped"]) for t in ran)
    return f"; tests: {passed} passed" + (f", {failed} failed" if failed else "") + (
        f", {not_run} not run" if not_run else "")


def suites_md(results: dict[str, dict]) -> list[str]:
    """The test suites across the machines: each failed test, the systems it failed on and its last lines (a test that
    fails on one system only stands out), then every test that didn't run, with why: none is hidden."""
    rows = suite_steps(results)
    if not rows:
        return []
    lines = ["", "## The test suites", ""]
    failed: dict[str, list[tuple[dict, dict, dict]]] = {}
    for r, s in rows:
        for f in s["tests"]["failed"]:
            failed.setdefault(f["id"], []).append((r, s, f))
    if failed:
        lines += ["| Failed test | Suite | Failed on |", "|---|---|---|"]
        lines += [f"| `{test.replace('|', '/')}` | {where[0][1]['step']} | {', '.join(r['machine'] for r, _, _ in where)} |"
                  for test, where in failed.items()]
        for test, where in failed.items():
            for r, _s, f in where:
                lines += ["", f"### {r['machine']}: `{test}` ({f['kind']})", "", "```text", *f["lines"], "```"]
    else:
        lines.append("No test failed.")
    not_run: dict[tuple[str, str, str], list[str]] = {}
    for r, s in rows:
        for x in s["tests"]["skipped"] + s["tests"]["not_run"]:
            not_run.setdefault((r["machine"], s["step"], x["why"]), []).append(x["id"])
    if not_run:
        lines += ["", "### Not run, and why", ""]
        for (machine, suite, why), ids in not_run.items():
            lines.append(f"- **{machine}** · {suite}: {why} ({len(ids)})")
            lines += [f"  - `{i}`" for i in ids]
    return lines


def cell(result: dict, area: str) -> str:
    """What one machine says about one area: passed, product failure, machine fault, or skipped and why."""
    if area not in result["areas"]:
        return "skipped: not one of this system's areas"
    if result["outcome"] == SKIPPED:
        return f"skipped: {result['why']}"
    if result["outcome"] == MACHINE_FAULT:
        return f"machine fault: {result['why']}" + (" (also on its first try)" if result["tries"] > 1 else "")
    steps = [s for s in result["steps"] if s["area"] == area]
    again = " (after a machine fault, tried once more)" if result["tries"] > 1 else ""
    if not steps:
        return "skipped: none of its steps ran" + again
    failed = [s["step"] for s in steps if s["outcome"] == PRODUCT_FAILURE]
    skipped = sum(1 for s in steps if s["outcome"] == SKIPPED)
    if not failed and not skipped:
        return f"passed ({len(steps)} steps){tests_words(steps)}{again}"
    words = f"product failure: {len(failed)} of {len(steps)} steps ({', '.join(failed)})" if failed else "passed"
    return words + (f", {skipped} skipped" if skipped else "") + tests_words(steps) + again


def report(info: dict, results: dict[str, dict]) -> str:
    """The run's one report: a table of systems by areas, then each failed step and each machine fault, with logs."""
    run_dir = Path(info["dir"])
    areas = info["areas"]
    ended = f" to {when(info['ended'])}" if info.get("ended") else ""
    lines = [f"# Test lab run {info['run']}", "",
             f"The core at **{info.get('commit', '?')}** · {when(info['started_at'])}{ended} · the package cache "
             f"{'on' if info.get('cache') else 'off'}"
             + (f" · {info['downloaded_mb']:g} MB downloaded" if "downloaded_mb" in info else ""), "",
             "| System | " + " | ".join(areas) + " |", "|---|" + "---|" * len(areas)]
    for r in results.values():
        lines.append(f"| {r['system']} | " + " | ".join(cell(r, a) for a in areas) + " |")
    failures = [(r, s) for r in results.values() for s in r["steps"] if s["outcome"] == PRODUCT_FAILURE]
    if failures:
        lines += ["", "## Product failures", ""]
        lines += [f"- **{r['machine']}** · {s['area']} · {s['step']}: {s['detail']} "
                  f"({run_dir / r['machine'] / s['log']})" for r, s in failures]
    faults: list[tuple[dict, str, dict]] = []
    for r in results.values():
        tries = [("first try", r["first_try"]["steps"])] if "first_try" in r else []
        tries.append(("second try" if "first_try" in r else "", r["steps"]))
        faults += [(r, label, s) for label, steps in tries for s in steps if s["outcome"] == MACHINE_FAULT]
    if faults:
        lines += ["", "## Machine faults (never a product failure)", ""]
        lines += [f"- **{r['machine']}**{f' ({label})' if label else ''} · {s['step']}: {s['detail']} "
                  f"({run_dir / r['machine'] / s['log']})" for r, label, s in faults]
    skipped = [r for r in results.values() if r["outcome"] == SKIPPED]
    if skipped:
        lines += ["", "## Skipped", ""] + [f"- **{r['machine']}**: {r['why']}" for r in skipped]
    return "\n".join(lines + suites_md(results)) + "\n"


def outcome_words(result: dict) -> str:
    """A machine's outcome in a few words (run.json, the run's last lines)."""
    if result["outcome"] != "ran":
        return f"{result['outcome']}: {result['why']}"
    if result["passed"]:
        return PASSED + (" (on its second try)" if result["tries"] > 1 else "")
    failed = [s["step"] for s in result["steps"] if s["outcome"] == PRODUCT_FAILURE]
    return f"{PRODUCT_FAILURE}: {', '.join(failed)}" if failed else "skipped steps"


def prepared_words(hosts: tuple[m.Host, ...], *, cache: bool) -> str:
    """What the run did before any machine, for the Lab page."""
    answered = [h.name for h in hosts if h.ssh]
    words = ", ".join([*([f"{' and '.join(answered)} answered"] if answered else []), "swept", "the bundle built",
                       *(["the package cache up"] if cache else ["no package cache (--fresh)"])])
    return words[0].upper() + words[1:]


def task_here() -> str | None:
    """The task whose branch this checkout is on (``task/<task>``), for the Lab page: what the run tests before it is
    merged. None on any other branch: there the commit says whose work it is."""
    head = subprocess.run(["git", "branch", "--show-current"], cwd=REPO, capture_output=True, text=True, check=False)
    branch = head.stdout.strip()
    return branch.removeprefix("task/") if branch.startswith("task/") else None


def main(argv: list[str]) -> int:
    # Piped (hiro-work lab run into a log file), stdout on Windows is cp1252: the "→" of the run's first line crashed
    # it. The same as hiro-work's utf8_output
    for out in (sys.stdout, sys.stderr):
        if hasattr(out, "reconfigure"):
            out.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Run test areas on fresh throwaway machines.")
    parser.add_argument("machines", nargs="+", metavar="machine", help=f"{', '.join(m.MACHINES)}, or all")
    parser.add_argument("--areas", default="install",
                        help=f"the test areas, comma-separated: {', '.join(m.AREAS)}, or all (default install)")
    parser.add_argument("--root", type=Path, default=m.DEFAULT_ROOT, help=f"where runs go (default {m.DEFAULT_ROOT})")
    parser.add_argument("--keep", action="store_true",
                        help="keep each machine after the run, to look inside (hiro-work lab release <machine>)")
    parser.add_argument("--fresh", action="store_true",
                        help="download everything from the internet, as a person's first install (default: through "
                             "the package cache on Simone, which downloads each file once)")
    parser.add_argument("--wait", type=float, default=m.WAIT_S / 60,
                        help=f"minutes a machine waits for its turn before it is skipped (default {m.WAIT_S // 60})")
    parser.add_argument("--schedule", default="", help="the schedule that started it (hiro-work lab run --schedule): "
                        "said on the Lab page; nothing else changes")
    parser.add_argument("--why", default="", help="why it is run, in a few words: said on the Lab page")
    args = parser.parse_args(argv)
    picked = m.pick(args.machines)
    areas = tuple(m.pick_areas([a.strip() for a in args.areas.split(",") if a.strip()]))
    cache = not args.fresh
    hosts = tuple(h for h in (m.PC, m.SIMONE_HOST) if h is m.PC or cache or any(x.host is h for x in picked))
    problems = precheck(picked, cache=cache)
    if problems:
        say("Nothing started:\n" + "\n".join(f"  {p}" for p in problems))
        return 1
    try:
        say("Before the run, what earlier runs left:")
        if not (m.sweep(hosts=hosts) + m.prune(args.root, hosts=hosts)):
            say("  nothing")
    except m.HostAway as e:
        say(f"Nothing started: {e}")
        return 1
    run_dir = new_run(args.root, picked)
    bundle = run_dir / "bundle"
    info = {"run": run_dir.name, "dir": str(run_dir), "machines": [x.name for x in picked], "areas": list(areas),
            "pid": os.getpid(), "started": m.process_started(os.getpid()),
            "started_at": datetime.now().astimezone().isoformat(), "cache": cache}
    write_json(run_dir / "run.json", info)
    say(f"Run {run_dir.name}: {', '.join(x.name for x in picked)} × {', '.join(areas)} → {run_dir}")
    # The Lab page's view of the run (lab_events.py): from here on, every step is sent as it happens
    ev.current = ev.Events(run_dir.name)
    prepared_from = time.monotonic()
    ev.send(ev.RUN, "start", areas=list(areas), by="schedule" if args.schedule else "request",
            schedule=args.schedule or None, why=args.why or None, task=task_here(),
            machines=[{"machine": x.name, "system": x.system, "host": x.host.name, "kind": x.kind,
                       "memory_mb": x.memory_mb, "cores": x.cores,
                       "areas": [a for a in areas if a in x.areas]} for x in picked])
    cache_before: float | None = None
    try:
        if cache:
            start_cache()
            cache_before = cache_mb()
        kept_before = folder_mb(args.root / "downloads")
        info["commit"] = build_bundle(bundle, close=not args.keep, cache=cache, areas=areas)
        if cache:  # the run copies these into the machine's downloads folder before the core installs
            for system in sorted({SYSTEM[x.kind] for x in picked}):
                fill_downloads(args.root / "downloads", bundle / "downloads" / system, system)
        tar = bundle_tar(run_dir, bundle) if any(x.host is m.SIMONE_HOST for x in picked) else None
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError, SystemExit) as e:
        why = f"exit {e.returncode}" if isinstance(e, subprocess.CalledProcessError) else str(e)
        info.update(ended=datetime.now().astimezone().isoformat(), stopped=f"before any machine: {why}")
        write_json(run_dir / "run.json", info)
        say(f"Nothing started: the check before the run failed ({why})")
        ev.send(ev.RUN, "end", ok=False, stopped=f"Before any machine: {why}")
        return 1
    info["machines_at"] = datetime.now().astimezone().isoformat()  # the bundle's time, for the next runs' lists
    write_json(run_dir / "run.json", info)
    ev.send(ev.RUN, "progress", prepared={"commit": info["commit"], "seconds": int(time.monotonic() - prepared_from),
                                          "words": prepared_words(hosts, cache=cache)})
    r = Run(run_dir.name, run_dir, args.root, bundle, tar, args.keep, args.wait * 60, len(picked) > 1, areas,
            info["commit"])
    # One thread per lease: machines that hold different leases run side by side; those that share one take turns
    groups: dict[str, list[m.Machine]] = {}
    for x in picked:
        groups.setdefault(x.lease(r.id), []).append(x)
    results: dict[str, dict] = {}

    def run_group(group: list[m.Machine]) -> None:
        for x in group:
            results[x.name] = run_machine(r, x)

    threads = [threading.Thread(target=run_group, args=(g,), name=f"lab-{lease_name}", daemon=True)
               for lease_name, g in groups.items()]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    results = {x.name: results[x.name] for x in picked if x.name in results}  # the order the run named them
    cache_after = cache_mb() if cache_before is not None else None
    if cache_before is not None and cache_after is not None:  # what came from the internet: the cache, the pinned
        info["downloaded_mb"] = round(max(0.0, cache_after - cache_before)
                                      + max(0.0, folder_mb(args.root / "downloads") - kept_before), 1)
    info.update(ended=datetime.now().astimezone().isoformat(),
                outcomes={n: outcome_words(res) for n, res in results.items()},
                results={n: {k: res[k] for k in ("outcome", "why", "passed", "tries")} for n, res in results.items()})
    write_json(run_dir / "run.json", info)
    text = report(info, results)
    write_text(run_dir / "report.md", text)
    try:
        say("After the run, what is left:")
        if not m.sweep(hosts=hosts):
            say("  nothing")
    except m.HostAway as e:
        say(f"The sweep after the run didn't finish: {e}")
    say("")
    say(text)
    say(f"Report: {run_dir / 'report.md'}")
    passed_all = bool(results) and all(res["passed"] for res in results.values())
    ev.send(ev.RUN, "end", ok=passed_all, report="report.md")
    return 0 if passed_all else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
