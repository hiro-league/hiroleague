r"""The test lab's machines and its queue: which machines there are, holding one for a run, the sweep and the prune.

    python build-kit/fresh-install/machines.py status            who holds each machine, each host's memory
    python build-kit/fresh-install/machines.py sweep [--dry-run] leftovers made fresh, old runs pruned
    python build-kit/fresh-install/machines.py release <machine> a machine kept after a run (--keep) made fresh

``hiro-work lab`` runs these (and fresh.py for a run). Standard library only: hiro-work runs on the system Python.

**A machine** is one row of ``MACHINES``: its host (the PC or Simone), its lease (machines that can't run side by
side share one), the memory it may take, and how it is made fresh. **Holding one** (``hold``) is two waits, in order:

1. **its lease** (lease.py, a file on its host): free, or taken over when the run holding it is gone (its process
   ended, or a new process has its id), after the machine is made fresh. A lease from a run on another host, or one a
   run kept (``--keep``), is never taken over: the run waits, then is skipped with why.
2. **the memory:** the host's free memory, measured then, covers the machine and the host's reserve for the house's
   own services, after what earlier leases were promised and don't use yet (lease.py, ``memory``).

**The sweep** runs before and after every run: a lease whose run is gone is given back with its machine made fresh;
a machine nobody leases (a ``hiro-fresh-*`` machine on Simone, a WSL distro) is removed once it is older than any run
can be; the Mac or a Sandbox running with no lease is only named, since a person may be using it. **The prune** removes
old runs' folders on the PC and on Simone, a run with a failure kept longer than a clean one, and the bundles of
finished runs.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lease  # noqa: E402 - beside this file

ROOT = Path(os.environ.get("HIRO_ROOT", r"C:\hiro"))
PC_LEASES = ROOT / "run" / "lab"  # hiro-work's own run folder (its deploy lock is there too)
DEFAULT_ROOT = ROOT / "test-packages" / "fresh"  # where runs go (fresh.py's --root)
SIMONE = "simone"  # the server, as ssh names it
SIMONE_LEASES = "hiro-fresh/leases"  # in Michel's home on Simone, beside the cache and the runs
SIMONE_RUNS = "hiro-fresh/runs"
VIRSH = "virsh -q -c qemu:///system"
POOL = "images"
# The longest a run can last (fresh.py's own wait for a result is 3 h): a machine nobody leases that is older than this
# is a leftover, never one a run of older code (without leases) is still using
MAX_RUN_S = 4 * 3600
POLL_S = 30  # how often a waiting machine asks again for its lease or its memory
WAIT_S = 4 * 3600  # how long a machine waits for its turn before it is skipped (``--wait``)

@dataclass(frozen=True)
class KeptVM:
    """A test VM on Simone that is kept, one machine, and put back to its snapshot ``ready`` before and after each
    run: the Windows VMs (aicam's docs/windows-test-vms.md: SSH with the PC's key into an administrator, PowerShell its
    shell, Windows Update off) and the Macs (aicam's docs/macos-test-vm.md: signed out, SSH with the PC's key, sudo
    without a password)."""

    domain: str  # its libvirt name
    ssh: str  # as ssh names it (the PC's ~/.ssh/config: through Simone)
    disk: str
    snapshot: str = "ready"


WIN10 = KeptVM("windows10-test", "win10-test", "/srv/bulk/vms/windows-test/win10/disk.qcow2")
WIN11 = KeptVM("windows11-test", "win11-test", "/srv/bulk/vms/windows-test/win11/disk.qcow2")
MAC15 = KeptVM("macos-test", "mac-test", "/srv/bulk/vms/macos-test/macos.qcow2")
MAC26 = KeptVM("macos26-test", "mac26-test", "/srv/bulk/vms/macos26-test/macos.qcow2")

# A run's id (fresh.py): its time on the PC, then what it runs; the machines it makes on Simone and in WSL carry it
RUN_ID = re.compile(r"^(\d{8}-\d{6})-[A-Za-z0-9.+_-]+$")
SAY_LOCK = threading.Lock()


def say(text: str) -> None:
    with SAY_LOCK:
        print(text, flush=True)


# --- the hosts -----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Host:
    name: str
    leases: str  # the lease directory, on that host
    reserve_mb: int  # memory a run never takes there: the house's own services' room to grow
    ssh: str | None = None  # None: this PC, called in-process

    def call(self, op: str, **kw) -> dict:
        if self.ssh is None:
            return lease.call(op, dir=self.leases, **kw)
        try:
            out = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", self.ssh, "python3", "-"],
                                 input=lease.remote_program(op, dir=self.leases, **kw), capture_output=True, text=True,
                                 encoding="utf-8", check=False, timeout=120)
        except subprocess.TimeoutExpired:
            # A host too busy to answer is a host away: uncaught, it ended the machine's thread, which left no
            # result in the report and kept its lease (Windows 10, with Simone's swap full)
            raise HostAway(f"{self.name} didn't answer for its leases in 120 s (ssh {self.ssh})") from None
        try:
            answer = json.loads(out.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise HostAway(f"{self.name} didn't answer for its leases (ssh {self.ssh}): "
                           f"{(out.stderr or out.stdout).strip()[-300:] or 'no output'}") from None
        if not answer.pop("ok"):
            raise HostAway(f"{self.name}'s leases: {answer['error']}")
        return answer


class HostAway(Exception):
    """A host that doesn't answer for its leases: the run stops before it starts a machine there."""


# The PC: Michel's desktop (Claude, Chrome, his editors) keeps room; it runs none of the house's services. Simone:
# Home Assistant's VM, Frigate and the live apps are already counted in what is used; the reserve is their room to
# grow, and the page cache's
PC = Host("the PC", str(PC_LEASES), reserve_mb=2048)
SIMONE_HOST = Host("Simone", SIMONE_LEASES, reserve_mb=4096, ssh=SIMONE)


# --- the machines --------------------------------------------------------------------------------------------------


# The test areas, in the order a machine runs them: each is one script per system (areas/<area>/<script>), on the
# step contract of steps.sh and steps.ps1. A machine's row names the areas it can run
AREAS = {
    "install": "Install, upgrade and removal: the core, Hello and WhatsApp along a person's whole path; then what a "
               "real install shows: app rights, the control port, changes through the core, a part restarting, "
               "https on and off",
    "tests": "The core's own test suites, as the PC's check runs them, in a test environment of their own",
    "upgrade": "The core upgraded from the last release: a household made on it comes back with its data",
    "onboarding": "A new household's setup as it is today: the install's setup link, the welcome wizard in a headless "
                  "browser (the owner, a stand-in for Ollama, hi to Hiro), CodeHiro paired through the core",
    "e2e": "Onboarding's household walked in a headless browser: the admin, the owner's sign-in, an app's page, "
           "then the same at https with a recording and a copy (not on a Mac: only a person there trusts a certificate)",
}
# An area that walks what another area set up runs only beside it, in the same run (its script reads that area's core)
NEEDS = {"e2e": "onboarding"}
# The script an area has for each kind of machine (areas/<area>/<this>)
AREA_SCRIPT = {"sandbox": "windows.ps1", "simone-windows": "windows.ps1", "mac": "mac.sh", "simone-vm": "linux.sh",
               "wsl": "linux.sh"}


@dataclass(frozen=True)
class Machine:
    name: str  # as a run names it
    system: str  # what it is, for people
    host: Host
    memory_mb: int  # what it may take of its host
    kind: str  # how it is made fresh: sandbox, wsl, simone-vm, simone-windows, mac
    # The core's own name inside (``hiro service install --name``): its admin at <core_name>.local. One per machine, so
    # machines on one network (libvirt's on Simone) never announce the same name; never ``hiro``, Simone's own
    core_name: str
    # The cores it has, for the Lab page; none for the PC's own, which have no number set (they share the PC's)
    cores: int | None = None
    lab: bool = True  # in a run of ``all`` (the PC's Sandbox and WSL aren't: the lab's machines are on Simone)
    areas: tuple[str, ...] = ("install", "tests", "upgrade", "onboarding", "e2e")  # the test areas it can run
    vm: KeptVM | None = None  # a simone-windows or mac machine's VM

    def lease(self, run: str) -> str:
        if self.kind == "wsl":
            return f"wsl-{run}"  # a new distro per run: WSL machines run side by side
        return self.name

    def domain(self, run: str) -> str | None:
        """Its libvirt name on Simone, when it has one."""
        if self.vm is not None:
            return self.vm.domain
        if self.kind == "simone-vm":
            return f"hiro-fresh-{run}-{self.name}"
        return None


MACHINES = {m.name: m for m in (
    Machine("windows-11", "Windows 11 Pro, the test VM on Simone put back to its snapshot", SIMONE_HOST, 6144,
            "simone-windows", "hirofresh-win11", cores=4, vm=WIN11),
    Machine("windows-10", "Windows 10 Pro, the test VM on Simone put back to its snapshot", SIMONE_HOST, 6144,
            "simone-windows", "hirofresh-win10", cores=4, vm=WIN10),
    Machine("ubuntu-24.04", "Ubuntu 24.04, a throwaway machine on Simone", SIMONE_HOST, 4096, "simone-vm",
            "hirofresh-ubuntu2404", cores=2),
    Machine("debian-13", "Debian 13, a throwaway machine on Simone", SIMONE_HOST, 4096, "simone-vm",
            "hirofresh-debian13", cores=2),
    Machine("mac", "macOS Sequoia (Intel), the test VM on Simone put back to its snapshot", SIMONE_HOST, 6144, "mac",
            "hirofresh-mac15", cores=4, vm=MAC15),
    Machine("mac-26", "macOS Tahoe 26 (Intel), the test VM on Simone put back to its snapshot", SIMONE_HOST, 6144,
            "mac", "hirofresh-mac26", cores=4, vm=MAC26),
    Machine("linux", "Ubuntu 24.04, a new WSL distro on the PC", PC, 4096, "wsl", "hirofresh-wsl", lab=False),
    Machine("sandbox", "Windows 11, a new Windows Sandbox on the PC", PC, 8192, "sandbox", "hirofresh-sandbox",
            lab=False),  # fresh.wsb's MemoryInMB
)}  # fmt: skip


def pick(names: list[str]) -> list[Machine]:
    """The machines a run names, in the list's order; ``all`` is every machine of the lab."""
    if "all" in names:
        names = [m.name for m in MACHINES.values() if m.lab] + [n for n in names if n != "all"]
    picked: list[Machine] = []
    for n in names:
        if n not in MACHINES:
            raise SystemExit(f"No machine {n!r}: {', '.join(MACHINES)} or all")
        if MACHINES[n] not in picked:
            picked.append(MACHINES[n])
    return picked


def pick_areas(names: list[str]) -> list[str]:
    """The areas a run names, in the order a machine runs them (``AREAS``); ``all`` is every area."""
    if "all" in names:
        return list(AREAS)
    for n in names:
        if n not in AREAS:
            raise SystemExit(f"No test area {n!r}: {', '.join(AREAS)} or all")
        if n in NEEDS and NEEDS[n] not in names:
            raise SystemExit(f"The {n} area walks what the {NEEDS[n]} area sets up: pick both ({NEEDS[n]},{n})")
    return [a for a in AREAS if a in names]


# --- the owner: this process ---------------------------------------------------------------------------------------


def process_started(pid: int) -> float | None:
    """When a process started (seconds since the epoch), or None when it doesn't run."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        try:
            code = wintypes.DWORD()
            if not k32.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:  # STILL_ACTIVE
                return None
            times = [wintypes.FILETIME() for _ in range(4)]
            if not k32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                return None
            created = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime  # 100 ns since 1601
            return created / 1e7 - 11644473600
        finally:
            k32.CloseHandle(handle)
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        boot = next(float(line.split()[1]) for line in Path("/proc/stat").read_text().splitlines()
                    if line.startswith("btime"))
        return boot + int(fields[19]) / os.sysconf("SC_CLK_TCK")
    except (OSError, StopIteration, IndexError, ValueError):
        return None


def owner(run: str, machine: Machine, *, kept: bool = False) -> dict:
    """What this process writes in a lease it takes."""
    return {"run": run, "machine": machine.name, "host": socket.gethostname(), "pid": os.getpid(),
            "started": process_started(os.getpid()), "memory_mb": machine.memory_mb, "domain": machine.domain(run),
            "kept": kept}


def gone(holder: dict) -> bool:
    """Whether a lease's run is gone: only its own host can tell (its process ended, or another has its id). A kept
    lease is never gone: a person looks inside that machine until it is released."""
    if holder.get("unreadable"):
        return True
    if holder.get("kept") or holder.get("host") != socket.gethostname():
        return False
    started = process_started(int(holder.get("pid") or 0))
    return started is None or holder.get("started") is None or abs(started - holder["started"]) > 2


def whose(holder: dict) -> str:
    since = datetime.fromtimestamp(holder.get("since", 0), tz=timezone.utc).astimezone().strftime("%a %b %-d, %-I:%M %p" if os.name != "nt"
                                                                     else "%a %b %#d, %#I:%M %p")
    what = "kept after its run" if holder.get("kept") else "held"
    return f"{what} by run {holder.get('run')} ({holder.get('host')}, since {since})"


# --- holding a machine ---------------------------------------------------------------------------------------------


def waited(seconds: float) -> str:
    return f"{seconds / 60:.0f} min" if seconds >= 90 else f"{seconds:.0f} s"


class Skipped(Exception):
    """A machine that never got its turn: its words say why."""


def waits(machine: Machine, wait: str, why: str, memory: dict | None = None) -> None:
    """Told when a machine starts waiting (``wait``: ``turn`` or ``memory``, ``why`` in words) and when its host's
    memory is enough (``ready``); ``memory`` is the host's reading with its reserve (``reserve_mb``). fresh.py makes it
    the lab's event for the Lab page (lab_events.py); nothing by default."""


@contextlib.contextmanager
def hold(machine: Machine, run: str, *, wait_s: float = WAIT_S, keep: bool = False,
         sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> Iterator[None]:
    """Hold ``machine`` for ``run``: its lease, then its host's memory; the lease is given back after (``keep``: kept,
    until ``release``). Raises Skipped when its turn doesn't come within ``wait_s``."""
    host, name = machine.host, machine.lease(run)
    me = owner(run, machine, kept=keep)
    deadline = clock() + wait_s
    told, left = None, None
    while True:
        answer = host.call("take", lease=name, owner=me)
        if answer["taken"]:
            break
        holder = answer["holder"]
        if gone(holder):
            if host.call("over", lease=name, owner=me, expected=holder)["taken"]:
                left = holder
                break
            continue  # another run took it over first: read who holds it now
        why = f"{machine.name}: {name} is {whose(holder)}"
        if clock() > deadline:
            raise Skipped(f"{why}; still not free after {waited(wait_s)}")
        if why != told:
            say(f"{why}: waiting for its turn")
            waits(machine, "turn", why)
            told = why
        sleep(POLL_S)
    try:
        if left is not None:
            say(f"{machine.name}: its lease was left by run {left.get('run')}, which is gone: taken over, the machine "
                "made fresh first")
            make_fresh(MACHINES.get(left.get("machine", ""), machine), left.get("run", ""))
        told = None
        while True:
            m = host.call("memory", lease=name)
            free = m["available_mb"] - m["promised_mb"] - host.reserve_mb
            if free >= machine.memory_mb:
                waits(machine, "ready", "", {**m, "reserve_mb": host.reserve_mb})
                break
            why = (f"{machine.name}: {host.name} has {m['available_mb'] / 1024:.1f} GB free, "
                   + (f"{m['promised_mb'] / 1024:.1f} GB of it promised to machines starting before it, "
                      if m["promised_mb"] else "")
                   + f"and keeps {host.reserve_mb / 1024:.0f} GB for the house; the machine needs "
                   f"{machine.memory_mb / 1024:.0f} GB")
            if clock() > deadline:
                raise Skipped(f"{why}; still short after {waited(wait_s)}")
            if told is None:
                say(f"{why}: waiting for memory")
                waits(machine, "memory", why, {**m, "reserve_mb": host.reserve_mb})
                told = why
            sleep(POLL_S)
        yield
    finally:
        if not keep:
            host.call("give", lease=name, run=run)


# --- making a machine fresh ----------------------------------------------------------------------------------------


def simone(cmd: str, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", SIMONE, cmd], capture_output=True,
                          text=True, encoding="utf-8", check=False, **kw)


def vm_state(domain: str) -> str:
    """A VM's state on Simone (running, shut off), or nothing when Simone has no such VM."""
    return simone(f"{VIRSH} domstate {domain}").stdout.strip()


def stop_mac(vm: KeptVM) -> None:
    """Shut macOS down, then put its disk back to its snapshot."""
    if vm_state(vm.domain) != "shut off":
        # macOS doesn't answer libvirt's ACPI shutdown at its sign-in screen, so it is asked over SSH
        subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", vm.ssh, "sudo shutdown -h now"],
                       capture_output=True, check=False)
        deadline = time.monotonic() + 120
        while vm_state(vm.domain) != "shut off":
            if time.monotonic() > deadline:
                # A shutdown right after a boot now and then hangs on the Apple logo (aicam's docs): forced off
                say(f"{vm.domain} didn't shut down in 2 minutes: forced off")
                simone(f"{VIRSH} destroy {vm.domain}")
                break
            time.sleep(3)
    done = simone(f"qemu-img snapshot -a {vm.snapshot} {vm.disk}")
    if done.returncode != 0:
        raise SystemExit(f"{vm.domain} couldn't be put back to its snapshot {vm.snapshot}: {done.stderr.strip()}")


def stop_windows(vm: KeptVM) -> None:
    """Shut Windows down, then put its disk back to its snapshot."""
    if vm_state(vm.domain) != "shut off":
        subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", vm.ssh, "shutdown /s /t 0"],
                       capture_output=True, check=False)
        deadline = time.monotonic() + 180
        while vm_state(vm.domain) != "shut off":
            if time.monotonic() > deadline:
                # Its SSH gone mid-run, or Windows stuck shutting down: the disk goes back to the snapshot anyway
                say(f"{vm.domain} didn't shut down in 3 minutes: forced off")
                simone(f"{VIRSH} destroy {vm.domain}")
                break
            time.sleep(3)
    done = simone(f"qemu-img snapshot -a {vm.snapshot} {vm.disk}")
    if done.returncode != 0:
        raise SystemExit(f"{vm.domain} couldn't be put back to its snapshot {vm.snapshot}: {done.stderr.strip()}")


def remove_vm(domain: str) -> None:
    """A throwaway machine on Simone gone: forced off, undefined, its two volumes deleted (as simone-vm.sh's cleanup)."""
    if not domain.startswith("hiro-fresh-") or domain.startswith("hiro-fresh-base-") or not lease.NAME.match(domain):
        raise ValueError(f"refusing to remove a machine not made by a run: {domain}")
    simone(f"{VIRSH} destroy {domain}; {VIRSH} undefine {domain} --nvram; {VIRSH} vol-delete {domain}.qcow2 --pool "
           f"{POOL}; {VIRSH} vol-delete {domain}-seed.iso --pool {POOL}; true")


def wsl_distros() -> list[str]:
    out = subprocess.run(["wsl.exe", "--list", "--quiet"], capture_output=True, check=False)
    text = out.stdout.decode("utf-16-le", errors="replace") if b"\x00" in out.stdout else out.stdout.decode()
    return [n.strip() for n in text.splitlines() if n.strip()]


def sandboxes() -> list[str] | None:
    """The running Windows Sandboxes' ids (``wsb list``), or None when this Windows has no wsb."""
    wsb = shutil.which("wsb") or shutil.which("wsb.exe")
    if not wsb:
        return None
    out = subprocess.run([wsb, "list", "--raw"], capture_output=True, text=True, check=False)
    try:
        return [e["Id"] if isinstance(e, dict) else str(e)
                for e in json.loads(out.stdout or "{}").get("WindowsSandboxEnvironments", [])]
    except ValueError:
        return []


def stop_sandboxes() -> None:
    ids = sandboxes()
    if ids is None:
        say("The Windows Sandbox may still run: this Windows has no wsb to close it, so close its window by hand")
        return
    for i in ids:
        subprocess.run([shutil.which("wsb") or "wsb.exe", "stop", "--id", i], capture_output=True, check=False)


def make_fresh(machine: Machine, run: str) -> None:
    """A machine a gone run left, made fresh: off, and thrown away or put back to its snapshot."""
    if machine.kind == "mac" and machine.vm is not None:
        stop_mac(machine.vm)
    elif machine.kind == "simone-windows" and machine.vm is not None:
        stop_windows(machine.vm)
    elif machine.kind == "simone-vm" and run:
        remove_vm(machine.domain(run))
    elif machine.kind == "wsl" and run:
        subprocess.run(["wsl.exe", "--unregister", f"hiro-fresh-{run}"], capture_output=True, check=False)
    elif machine.kind == "sandbox":
        stop_sandboxes()  # one Sandbox at a time: the one running is the gone run's


# --- the sweep -----------------------------------------------------------------------------------------------------


def run_time(name: str) -> float | None:
    """When a run started, from its id or a machine named after it (``hiro-fresh-<run>-...``)."""
    m = re.search(r"(\d{8}-\d{6})", name)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%Y%m%d-%H%M%S").astimezone().timestamp()  # the PC's own time
    except ValueError:
        return None


def old(name: str, now: float) -> bool:
    started = run_time(name)
    return started is not None and now - started > MAX_RUN_S


def leftovers(domains: list[str], volumes: list[str], leased: set[str], now: float) -> tuple[list[str], list[str]]:
    """Simone's machines and volumes a run made and nobody leases, once older than any run can be: what the sweep
    removes. Never a base image (``hiro-fresh-base-*``), never anything not named ``hiro-fresh-``."""
    def ours(n: str) -> bool:
        return n.startswith("hiro-fresh-") and not n.startswith("hiro-fresh-base-") and bool(lease.NAME.match(n))

    gone_domains = [d for d in domains if ours(d) and d not in leased and old(d, now)]
    volume_of = {v: v.removesuffix(".qcow2").removesuffix("-seed.iso") for v in volumes}
    gone_volumes = [v for v, d in volume_of.items() if v != d and ours(d) and d not in leased and d not in domains
                    and old(d, now)]
    return gone_domains, gone_volumes


def sweep(*, dry_run: bool = False, hosts: tuple[Host, ...] = (PC, SIMONE_HOST)) -> list[str]:
    """What runs left behind, made fresh or named; returns what was found, in words."""
    found: list[str] = []
    now = time.time()

    def note(text: str) -> None:
        found.append(text)
        say(f"  {text}")

    leased_domains: set[str] = set()
    for host in hosts:
        for holder in host.call("leases")["leases"]:
            machine = MACHINES.get(holder.get("machine", ""))
            name = holder.get("lease", "?")
            if holder.get("domain"):
                leased_domains.add(holder["domain"])
            if not gone(holder):
                note(f"{host.name}: {name} is {whose(holder)}"
                     + (f": release it with hiro-work lab release {holder.get('machine')}" if holder.get("kept") else ""))
                continue
            note(f"{host.name}: {name} was left by run {holder.get('run')}, which is gone: "
                 + ("would be made fresh and given back" if dry_run else "made fresh and given back"))
            if not dry_run:
                if machine:
                    make_fresh(machine, holder.get("run", ""))
                host.call("give", lease=name, run=holder.get("run"))
                leased_domains.discard(holder.get("domain"))
    if SIMONE_HOST in hosts:
        listed = simone(f"{VIRSH} list --all --name; echo ---; {VIRSH} vol-list {POOL} | awk '{{print $1}}'")
        if listed.returncode == 0 and listed.stdout.count("---") == 1:
            domains_text, volumes_text = listed.stdout.split("---")
            domains, volumes = domains_text.split(), volumes_text.split()
            gone_domains, gone_volumes = leftovers(domains, volumes, leased_domains, now)
            for d in gone_domains:
                note(f"Simone: {d}, a machine no run leases: " + ("would be removed" if dry_run else "removed"))
                if not dry_run:
                    remove_vm(d)
            for v in gone_volumes:
                note(f"Simone: {v}, a volume no machine uses: " + ("would be deleted" if dry_run else "deleted"))
                if not dry_run:
                    simone(f"{VIRSH} vol-delete {v} --pool {POOL}")
            for vm in (x.vm for x in MACHINES.values() if x.vm is not None):
                if vm.domain in domains and vm.domain not in leased_domains and vm_state(vm.domain) != "shut off":
                    note(f"Simone: {vm.domain} runs with no lease (a person may be using it): left as it is")
        else:
            note(f"Simone: its machines couldn't be listed: {listed.stderr.strip()[-200:]}")
    if PC in hosts and os.name == "nt":
        leased_runs = {h.get("run") for h in PC.call("leases")["leases"]}
        for d in wsl_distros():
            if d.startswith("hiro-fresh-") and d != "hiro-fresh-image" and d.removeprefix("hiro-fresh-") not in leased_runs \
                    and old(d, now):
                note(f"the PC: WSL distro {d}, which no run leases: " + ("would be removed" if dry_run else "removed"))
                if not dry_run:
                    subprocess.run(["wsl.exe", "--unregister", d], capture_output=True, check=False)
        open_boxes = sandboxes()
        if open_boxes and not any(h.get("machine") == "sandbox" for h in PC.call("leases")["leases"]):
            note("the PC: a Windows Sandbox runs with no lease (a person may be using it): left as it is")
    return found


# --- the prune -----------------------------------------------------------------------------------------------------

KEEP_LAST = 10  # the newest runs are kept whatever their age
KEEP_CLEAN_DAYS = 7  # a run where every machine passed
KEEP_FAILED_DAYS = 30  # a run with a failure: its logs are what a fix starts from
KEEP_BUNDLES = 3  # the newest finished runs keep their bundle (to look at what was tested); older runs keep results only


def passed(run_dir: Path) -> bool:
    """Whether every machine of a run passed: each result.json under it says so, and there is one."""
    results = list(run_dir.rglob("result.json"))
    if not results:
        return False
    try:
        return all(json.loads(r.read_text(encoding="utf-8")).get("passed") is True for r in results)
    except (OSError, ValueError):
        return False


def running(run_dir: Path) -> bool:
    """Whether a run's process still runs (run.json names it); a run with no run.json, by its age."""
    try:
        info = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return not old(run_dir.name, time.time())
    if info.get("ended"):
        return False
    started = process_started(int(info.get("pid") or 0))
    return started is not None and info.get("started") is not None and abs(started - info["started"]) <= 2


def prune_plan(runs: list[Path], now: float) -> tuple[list[Path], list[Path]]:
    """The runs to remove, and the finished runs whose bundle goes (pure, on folders named by their run id)."""
    finished = sorted((r for r in runs if RUN_ID.match(r.name) and not running(r)), key=lambda r: r.name, reverse=True)
    remove, unbundle = [], []
    for i, r in enumerate(finished):
        age_days = (now - (run_time(r.name) or now)) / 86400
        if i >= KEEP_LAST and age_days > (KEEP_CLEAN_DAYS if passed(r) else KEEP_FAILED_DAYS):
            remove.append(r)
        elif i >= KEEP_BUNDLES and ((r / "bundle").exists() or (r / "bundle.tar").exists()):
            unbundle.append(r)
    return remove, unbundle


def prune(root: Path, *, dry_run: bool = False, hosts: tuple[Host, ...] = (PC, SIMONE_HOST)) -> list[str]:
    found: list[str] = []
    runs = [p for p in (root / "runs").iterdir() if p.is_dir()] if (root / "runs").is_dir() else []
    remove, unbundle = prune_plan(runs, time.time())
    done = "would be removed" if dry_run else "removed"
    for r in remove:
        found.append(f"the PC: run {r.name} {done} ({'passed' if passed(r) else 'with a failure'})")
        if not dry_run:
            shutil.rmtree(r, ignore_errors=True)
    for r in unbundle:
        found.append(f"the PC: run {r.name}'s bundle {done} (its results stay)")
        if not dry_run:
            shutil.rmtree(r / "bundle", ignore_errors=True)
            # Two runs started together prune the same bundle: Windows refuses the second delete while the first is
            # still removing the file (PermissionError), so a file another run is removing is no failure
            with contextlib.suppress(OSError):
                (r / "bundle.tar").unlink(missing_ok=True)
    # Simone's copy of a run is its machine's working folder; the PC has its results. Gone after the clean runs' time,
    # unless a lease still names it
    names: list[str] = []
    leased: set[str] = set()
    if SIMONE_HOST in hosts:
        leased = {h.get("run") for h in SIMONE_HOST.call("leases")["leases"]}
        names = simone(f"find {SIMONE_RUNS} -mindepth 1 -maxdepth 1 -type d -mtime +{KEEP_CLEAN_DAYS} "
                       "-printf '%f\\n'").stdout.split()
    for name in names:
        if RUN_ID.match(name) and not any(name.startswith(f"{run}-") for run in leased if run):
            found.append(f"Simone: {SIMONE_RUNS}/{name} {done}")
            if not dry_run:
                simone(f"rm -rf {SIMONE_RUNS}/{name}")
    for line in found:
        say(f"  {line}")
    return found


# --- the command ---------------------------------------------------------------------------------------------------


def status() -> None:
    for host in (PC, SIMONE_HOST):
        try:
            held = host.call("leases")["leases"]
            m = host.call("memory", lease="-")
        except HostAway as e:
            say(f"{host.name}: {e}")
            continue
        say(f"{host.name}: {m['available_mb'] / 1024:.1f} GB free, {host.reserve_mb / 1024:.0f} GB kept for the house")
        for h in held:
            say(f"  {h.get('lease')}: {h.get('machine')} {whose(h)}" + ("  (its run is gone)" if gone(h) else ""))
        if not held:
            say("  no machine leased")
    say("Machines: " + ", ".join(f"{m.name} ({m.host.name}, {m.memory_mb / 1024:.0f} GB)" for m in MACHINES.values()))


def release(name: str) -> None:
    """A machine kept after its run (``--keep``) made fresh and given back."""
    machine = pick([name])[0]
    held = [h for h in machine.host.call("leases")["leases"] if h.get("machine") == machine.name]
    if not held:
        say(f"{machine.name}: nobody holds it")
        return
    for h in held:
        if not (h.get("kept") or gone(h)):
            raise SystemExit(f"{machine.name} is {whose(h)}, and its run is still going: it gives it back at its end")
        make_fresh(machine, h.get("run", ""))
        machine.host.call("give", lease=h["lease"], run=h.get("run"))
        say(f"{machine.name}: made fresh and given back (it was {whose(h)})")


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description="The test lab's machines: who holds each, the sweep, a kept one released.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    s = sub.add_parser("sweep")
    s.add_argument("--dry-run", action="store_true", help="say what would be made fresh or removed, and change nothing")
    s.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    r = sub.add_parser("release")
    r.add_argument("machine", choices=list(MACHINES))
    a = p.parse_args(argv)
    try:
        if a.cmd == "status":
            status()
        elif a.cmd == "sweep":
            say("Left behind:")
            if not (sweep(dry_run=a.dry_run) + prune(a.root, dry_run=a.dry_run)):
                say("  nothing")
        else:
            release(a.machine)
    except HostAway as e:
        say(f"Stopped: {e}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
