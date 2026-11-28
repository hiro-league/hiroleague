"""Install Hiro League fresh on throwaway machines, along a person's whole path, and write one result per machine.

    uv run --project hiroserver python build-kit/fresh-install/fresh.py <machine> [<machine> ...] [--keep] [--fresh]
    uv run --project hiroserver python build-kit/fresh-install/fresh.py all

The machines (machines.py): ``windows`` (a new Windows Sandbox on the PC), ``ubuntu-24.04`` and ``debian-13`` (a
throwaway machine on Simone each), ``mac`` (the macOS test VM on Simone, put back to its snapshot), ``linux`` (a new WSL
distro on the PC, which ``all`` leaves out: the lab tests Linux on Simone's machines). ``hiro-work lab run`` runs this.

Run from the root of a hiroleague checkout. Everything lands in ``C:\\hiro\\test-packages\\fresh`` (``--root``):

1. **Before the run:** each host it needs answers (Simone over SSH), the Sandbox is switched on, the admin pages are
   built; then the sweep (machines.py: what earlier runs left, made fresh; old runs pruned). A check that fails starts
   nothing.
2. **The bundle, as it ships** (``runs/<run>/bundle``), once for every machine: the core's committed code at this
   checkout's HEAD (``git archive``, nothing uncommitted) with the admin pages this checkout built, Hello's test wheels
   (0.1.0, and 0.1.1 to 0.1.3 for the three upgrade paths) with the kits' wheels beside them, and the run scripts. The
   same bundle a person unzips (the clean laptop's hiro-clean-pc.zip).
3. **The queue:** machines that can run side by side do (one thread per lease: the two Linux machines on Simone take
   turns); each first holds its machine (machines.py, ``hold``): its lease, so two runs never share one, then its
   host's memory. A machine whose turn doesn't come within ``--wait`` minutes is skipped, with why.
4. **A fresh machine:**
   - ``windows``: a new Windows Sandbox (``fresh.wsb``: the bundle mapped read-only, the results folder writable,
     run-windows.ps1 at logon). It closes itself at the end, or is closed (``--keep`` leaves it open). Needs the
     Sandbox switched on once (an administrator, then a restart).
   - ``ubuntu-24.04``, ``debian-13``: a new virtual machine on Simone (simone-vm.sh: libvirt, the distribution's
     official cloud image, a person with sudo, 2 CPUs and 4 GB on libvirt's NAT network), deleted after the run; Simone
     then asks for the core's name, as another machine. Needs Michel's account's libvirt group, no sudo; it touches
     only machines and volumes named ``hiro-fresh-*``.
   - ``mac``: the macOS test VM on Simone (aicam's ``docs/macos-test-vm.md``: Sequoia, Intel), put back to its
     snapshot ``ready`` before the run and after it (``--keep`` leaves it running as the run left it). Its path ends
     with a restart of the Mac, then checks the core came back by itself (launchd, as a new process) and answers at
     its name. Needs ``ssh mac-test`` (the PC's ``~/.ssh/config``, through Simone).
   - ``linux``: a new WSL distro of Ubuntu 24.04 with systemd, imported from a pristine image kept in
     ``ubuntu-24.04.tar`` (downloaded once by ``wsl --install``), a person with sudo, then removed.
5. **The result:** ``runs/<run>/<machine>/results/result.md`` (one table: each step, PASS or FAIL, its time, its log)
   and ``result.json``; each machine's whole output in ``runs/<run>/<machine>/output.log``; the run's machines and
   their outcomes in ``runs/<run>/run.json``. The run script inside the machine walks the path: uv, the core, ``hiro
   service install``, Hello's install, 0.1.3 (goes back), 0.1.2 (stays), 0.1.1 (upgrades), its removal, WhatsApp's
   install, upgrade and removal, the phones' channel refused, the core's LAN name, the service's log read for problems.
   Then the sweep again.

``--keep`` keeps each machine after its run, to look inside, with its lease: no other run takes it until it is
released (``hiro-work lab release <machine>``), which makes it fresh.

**The package cache** (the default; ``--fresh`` skips it): every file uv downloads (PyPI's packages, its Pythons)
comes through a cache on Simone (cache-start.sh: proxpi for PyPI, python_mirror.py for the Pythons, kept in
``~/hiro-fresh/cache``), which downloads each file once and serves it from disk after. uv still picks every version
(a list of versions older than 30 minutes is asked again), so a build that changes one package downloads that one.
The only difference from a person's machine: uv's machine-wide settings file points at the cache.

**The pinned downloads** (the same default; ``--fresh`` skips them too): WinSW and Caddy from GitHub, Microsoft's C++
runtime installer. Kept once in ``<root>/downloads`` (each checked: WinSW and Caddy by the hash the core pins, the
installer by Microsoft's signature; WinSW or Caddy downloaded again only when the core pins a new one), and put in
the machine's downloads folder (``<Hiro home>/cache/downloads``) before the core installs, where the core looks first.

Nothing here touches this PC's or Simone's own Hiro League: no service, no uv tool, no workspace; the machine is
thrown away.
"""

from __future__ import annotations

import argparse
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
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import IO

import machines as m

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
ADMIN_PAGES = Path("hiroserver/hirocli/src/hirocli/admin_svelte/static")
UBUNTU = "Ubuntu-24.04"
PERSON = "person"
# Inside the Sandbox: where the bundle and the results are mapped
SANDBOX_BUNDLE = r"C:\fresh\bundle"
SANDBOX_RESULTS = r"C:\fresh\results"
_WAIT_S = 3 * 3600  # a first run downloads uv, Python, every package, WinSW and Caddy
# The package cache on Simone (cache-start.sh): every machine reaches it at Simone's LAN address (the VMs too, through
# their NAT network)
CACHE_HOST = "192.168.1.10"
CACHE_INDEX = f"http://{CACHE_HOST}:3141/index/"
CACHE_PYTHONS = f"http://{CACHE_HOST}:3142"
SIMONE = m.SIMONE
# What each machine's run script is, by system: the pinned downloads go in the bundle per system
SYSTEM = {"sandbox": "windows", "mac": "mac", "simone-vm": "linux", "wsl": "linux"}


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


def stream(cmd: list[str], **kw) -> int:
    """Run a command whose output is the machine's story (the run script inside it): each line said as it comes."""
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True,
                          encoding="utf-8", errors="replace", **kw) as proc:
        assert proc.stdout is not None
        for line in proc.stdout:
            say(line.rstrip("\n"))
        return proc.wait()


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
        elif any(x.kind == "mac" for x in picked) and not m.mac_state():
            problems.append(f"Simone has no {m.MAC_VM} machine (aicam's docs/macos-test-vm.md)")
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


# --- the bundle ----------------------------------------------------------------------------------------------------


def start_cache() -> None:
    """Start the package cache on Simone when it isn't running (cache-start.sh): PyPI and uv's Pythons."""
    run(["ssh", SIMONE, "mkdir -p hiro-fresh"])
    run(["scp", "-q", str(HERE / "cache-start.sh"), str(HERE / "python_mirror.py"), f"{SIMONE}:hiro-fresh/"])
    run(["ssh", SIMONE, "bash hiro-fresh/cache-start.sh"])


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


def build_bundle(out: Path, *, close: bool, cache: bool) -> str:
    """The bundle as it ships; returns the commit it holds."""
    commit = run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = run(["git", "-C", str(REPO), "status", "--porcelain", "--untracked-files=no"], capture_output=True,
                text=True).stdout.strip()
    if dirty:
        say(f"Note: this checkout has uncommitted changes; the bundle holds the commit {commit} only.")
    pages = REPO / ADMIN_PAGES
    say(f"Bundle: the core at {commit}, its admin pages, Hello's wheels → {out}")
    archive = run(["git", "-C", str(REPO), "archive", "--format=tar", "HEAD"], capture_output=True).stdout
    core = out / "hiroleague"
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(core, filter="data")
    shutil.copytree(pages, core / ADMIN_PAGES, dirs_exist_ok=True)
    hello = out / "hello"
    python = sys.executable
    run([python, str(REPO / "build-kit" / "package.py"), str(REPO / "build-kit" / "test-app"), "--out", str(hello),
         "--ui-built"], cwd=REPO)
    run([python, str(REPO / "build-kit" / "test-app" / "variants.py"), "--out", str(hello)], cwd=REPO)
    for script in ("run-linux.sh", "run-windows.ps1", "run-mac.sh", "read_logs.py"):
        shutil.copy2(HERE / script, out / script)
    (out / "COMMIT").write_text(commit + "\n", encoding="utf-8")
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


# --- Windows Sandbox -----------------------------------------------------------------------------------------------


def sandbox_exe() -> str:
    return shutil.which("WindowsSandbox.exe") or r"C:\Windows\System32\WindowsSandbox.exe"


def wsb(bundle: Path, results: Path) -> str:
    """The Sandbox's configuration: the bundle read-only, the results writable, the run script at logon."""
    command = (f"powershell.exe -NoProfile -ExecutionPolicy Bypass -File {SANDBOX_BUNDLE}\\run-windows.ps1 "
               f"-Bundle {SANDBOX_BUNDLE} -Results {SANDBOX_RESULTS}")
    return f"""<Configuration>
  <Networking>Enable</Networking>
  <MemoryInMB>{m.MACHINES["windows"].memory_mb}</MemoryInMB>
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


def run_windows(machine_dir: Path, bundle: Path, results: Path, *, keep: bool) -> None:
    if m.sandboxes():  # the lease is this run's, so the open one is a person's: only one Sandbox runs at a time
        raise SystemExit("A Windows Sandbox is already open, not a run's: close it, then run again")
    config = machine_dir / "fresh.wsb"
    config.write_text(wsb(bundle, results), encoding="utf-8")
    say(f"Windows Sandbox: {config}")
    subprocess.Popen([sandbox_exe(), str(config)])
    try:
        wait_for(results)
    finally:
        if not keep:
            # run-windows.ps1 shuts it down at its end; one that didn't (a timeout, a script stopped early) is closed
            deadline = time.monotonic() + 90
            while m.sandboxes() and time.monotonic() < deadline:
                time.sleep(5)
            if m.sandboxes():
                say("The Sandbox didn't close by itself: closed")
                m.stop_sandboxes()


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


def run_linux(root: Path, run_id: str, machine_dir: Path, bundle: Path, results: Path, *, keep: bool) -> None:
    image = pristine_image(root)
    name = f"hiro-fresh-{run_id}"
    wsl("--import", name, str(machine_dir / "distro"), str(image))
    try:
        wsl("-d", name, "-u", "root", "--", "bash", "-c", SETUP)
        wsl("--terminate", name)  # the next start has systemd and the person
        home_bundle = f"/home/{PERSON}/hiro-test"
        wsl("-d", name, "-u", PERSON, "--", "cp", "-r", to_linux(bundle), home_bundle)
        say(f"WSL {name}: the person's path (its output below)")
        stream(["wsl.exe", "-d", name, "-u", PERSON, "--cd", "~", "--", "bash", f"{home_bundle}/run-linux.sh",
                home_bundle, to_linux(results)])
    finally:
        if keep:
            say(f"Kept: wsl -d {name}   (remove it: hiro-work lab release linux)")
        else:
            subprocess.run(["wsl.exe", "--unregister", name], check=False)
    if not (results / "finished").is_file():
        raise SystemExit(f"The run script stopped before its result: see its output above and {results / 'logs'}")


# --- Simone: a throwaway virtual machine per distribution ---------------------------------------------------------


def run_simone(run_id: str, machine_dir: Path, tar: Path, distro: str, *, keep: bool) -> None:
    """One throwaway machine on Simone (simone-vm.sh: libvirt, the distribution's cloud image)."""
    name = f"{run_id}-{distro}"
    remote = f"{m.SIMONE_RUNS}/{name}"
    run(["ssh", SIMONE, f"mkdir -p {remote}"])
    run(["scp", "-q", str(tar), str(HERE / "simone-vm.sh"), f"{SIMONE}:{remote}/"])
    say(f"Simone: {distro} in a throwaway machine (its output below)")
    stream(["ssh", SIMONE, "bash", f"{remote}/simone-vm.sh", distro, name, *(["--keep"] if keep else [])])
    subprocess.run(["scp", "-q", "-r", f"{SIMONE}:{remote}/results", str(machine_dir)], check=False)


# --- the macOS test VM on Simone (aicam's docs/macos-test-vm.md) ---------------------------------------------------

MAC_HOME = "hiro-test"  # the bundle and the results, in the person's home on the Mac
_MAC_BOOT_S = 300  # it boots in about 20 s


def mac_answers() -> bool:
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", m.MAC, "true"],
                          capture_output=True, check=False).returncode == 0


def wait_mac_up() -> None:
    deadline = time.monotonic() + _MAC_BOOT_S
    while not mac_answers():
        if time.monotonic() > deadline:
            raise SystemExit(f"The Mac VM has no SSH after {_MAC_BOOT_S // 60} min: look at its screen (aicam's "
                             "tools/macos-test/macos-test.sh shot)")
        time.sleep(5)


def run_mac(tar: Path, results: Path, *, keep: bool) -> None:
    """The macOS test VM from its snapshot ``ready``: the person's path, a restart of the Mac, then the core is back."""
    m.stop_mac()
    run(["ssh", SIMONE, f"{m.VIRSH} start {m.MAC_VM}"], capture_output=True)
    try:
        wait_mac_up()
        run(["scp", "-q", str(tar), f"{m.MAC}:bundle.tar"])
        run(["ssh", m.MAC, f"mkdir {MAC_HOME} && tar -xf bundle.tar -C {MAC_HOME}"])
        script = f"bash {MAC_HOME}/run-mac.sh {MAC_HOME} {MAC_HOME}/results"
        say("Mac: the person's path (its output below)")
        stream(["ssh", m.MAC, script])
        say("Mac: restarting it")
        # ssh ends with the connection the restart drops
        subprocess.run(["ssh", m.MAC, "sudo shutdown -r now"], capture_output=True, check=False)
        time.sleep(20)  # it still answers SSH as it goes down
        wait_mac_up()
        stream(["ssh", m.MAC, f"{script} restart"])
        archive = subprocess.run(["ssh", m.MAC, f"tar -cf - -C {MAC_HOME}/results ."], capture_output=True, check=False)
        if archive.returncode == 0:
            with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar_file:
                tar_file.extractall(results, filter="data")
    finally:
        if keep:
            say(f"Kept running: ssh {m.MAC}   (put it back: hiro-work lab release mac)")
        else:
            m.stop_mac()
    if not (results / "finished").is_file():
        raise SystemExit(f"The run script stopped before its result: see its output above and {results / 'logs'}")


# --- the result ----------------------------------------------------------------------------------------------------


def wait_for(results: Path, timeout_s: int = _WAIT_S) -> None:
    deadline = time.monotonic() + timeout_s
    while not (results / "finished").is_file():
        if time.monotonic() > deadline:
            raise SystemExit(f"No result after {timeout_s // 60} min: see {results / 'logs'}")
        time.sleep(10)


def report(results: Path) -> bool:
    """Print one machine's result; True when every step passed."""
    result, summary = results / "result.md", results / "result.json"
    if not (result.is_file() and summary.is_file()):
        say(f"The run wrote no result: see {results / 'logs'}")
        return False
    say(result.read_text(encoding="utf-8"))
    say(f"Result: {result}")
    return bool(json.loads(summary.read_text(encoding="utf-8")).get("passed"))


# --- one machine, then the run -------------------------------------------------------------------------------------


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


def run_machine(r: Run, machine: m.Machine) -> str:
    """One machine's part of the run, held through the queue: its outcome, in words (``passed``, ``failed: ...``,
    ``skipped: ...``)."""
    machine_dir = r.dir / machine.name
    results = machine_dir / "results"
    machine_dir.mkdir()
    if machine.kind != "simone-vm":  # a machine on Simone's results are copied back as a folder, after its run
        results.mkdir()
    with (machine_dir / "output.log").open("a", encoding="utf-8") as log:
        # Reset when the part ends: a thread that runs the next machine, or the caller, never writes to a closed log
        token = _out.set((f"[{machine.name}] " if r.several else "", log))
        try:
            return _run_held(r, machine, machine_dir, results)
        finally:
            _out.reset(token)


def _run_held(r: Run, machine: m.Machine, machine_dir: Path, results: Path) -> str:
    try:
        with m.hold(machine, r.id, wait_s=r.wait_s, keep=r.keep):
            say(f"{machine.name}: {machine.system}")
            if machine.kind == "sandbox":
                run_windows(machine_dir, r.bundle, results, keep=r.keep)
            elif machine.kind == "mac":
                run_mac(r.tar, results, keep=r.keep)
            elif machine.kind == "simone-vm":
                run_simone(r.id, machine_dir, r.tar, machine.name, keep=r.keep)
            else:
                run_linux(r.root, r.id, machine_dir, r.bundle, results, keep=r.keep)
    except m.Skipped as e:
        say(f"Skipped: {e}")
        return f"skipped: {e}"
    except m.HostAway as e:
        say(f"Stopped: {e}")
        return f"failed: {e}"
    except SystemExit as e:  # the words a step stopped with
        say(f"Stopped: {e.code}")
        report(results)
        return f"failed: {e.code}"
    except Exception:  # noqa: BLE001 - one machine's bug never stops the others; its traceback is in its output
        say(traceback.format_exc())
        return "failed: an unexpected error (its traceback is in its output.log)"
    return "passed" if report(results) else "failed: a step failed (its result.md)"


def main(argv: list[str]) -> int:
    # Piped (hiro-work lab run into a log file), stdout on Windows is cp1252: the "→" of the run's first line crashed
    # it. The same as hiro-work's utf8_output
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Install Hiro League fresh on throwaway machines.")
    parser.add_argument("machines", nargs="+", metavar="machine", help=f"{', '.join(m.MACHINES)}, or all")
    parser.add_argument("--root", type=Path, default=m.DEFAULT_ROOT, help=f"where runs go (default {m.DEFAULT_ROOT})")
    parser.add_argument("--keep", action="store_true",
                        help="keep each machine after the run, to look inside (hiro-work lab release <machine>)")
    parser.add_argument("--fresh", action="store_true",
                        help="download everything from the internet, as a person's first install (default: through "
                             "the package cache on Simone, which downloads each file once)")
    parser.add_argument("--wait", type=float, default=m.WAIT_S / 60,
                        help=f"minutes a machine waits for its turn before it is skipped (default {m.WAIT_S // 60})")
    args = parser.parse_args(argv)
    picked = m.pick(args.machines)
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
    info = {"run": run_dir.name, "machines": [x.name for x in picked], "pid": os.getpid(),
            "started": m.process_started(os.getpid()), "started_at": datetime.now().astimezone().isoformat(),
            "cache": cache}
    write_json(run_dir / "run.json", info)
    say(f"Run {run_dir.name}: {', '.join(x.name for x in picked)} → {run_dir}")
    if cache:
        start_cache()
    info["commit"] = build_bundle(bundle, close=not args.keep, cache=cache)
    if cache:  # the run copies these into the machine's downloads folder before the core installs
        for system in sorted({SYSTEM[x.kind] for x in picked}):
            fill_downloads(args.root / "downloads", bundle / "downloads" / system, system)
    tar = bundle_tar(run_dir, bundle) if any(x.host is m.SIMONE_HOST for x in picked) else None
    r = Run(run_dir.name, run_dir, args.root, bundle, tar, args.keep, args.wait * 60, len(picked) > 1)
    # One thread per lease: machines that hold different leases run side by side; those that share one take turns
    groups: dict[str, list[m.Machine]] = {}
    for x in picked:
        groups.setdefault(x.lease(r.id), []).append(x)
    outcomes: dict[str, str] = {}

    def run_group(group: list[m.Machine]) -> None:
        for x in group:
            outcomes[x.name] = run_machine(r, x)

    threads = [threading.Thread(target=run_group, args=(g,), name=f"lab-{lease_name}", daemon=True)
               for lease_name, g in groups.items()]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    info.update(ended=datetime.now().astimezone().isoformat(), outcomes=outcomes)
    write_json(run_dir / "run.json", info)
    try:
        say("After the run, what is left:")
        if not m.sweep(hosts=hosts):
            say("  nothing")
    except m.HostAway as e:
        say(f"The sweep after the run didn't finish: {e}")
    say(f"\nRun {run_dir.name}, the core at {info['commit']}:")
    say("\n".join(f"  {'PASS' if o == 'passed' else 'FAIL' if o.startswith('failed') else 'SKIP'}  {n}: {o}"
                  for n, o in outcomes.items()))
    return 0 if all(o == "passed" for o in outcomes.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
