"""A test machine's lease: a file on the machine's host that names the run holding it (the test lab's queue).

The same code runs on every host. On the PC, machines.py calls it in-process; on Simone it is sent over SSH as the
program itself (``ssh simone python3 -``, this file with the call appended: nothing is copied, nothing is quoted by a
shell), and it answers one line of JSON. Standard library only: Simone runs it on the system Python.

A lease is ``<dir>/<lease>.json``: the run, its machine, the owner's host and process (with the process's start time,
so a reused process id is never taken for the owner), when it was taken, the memory the machine may use, its libvirt
domain if it has one, and whether the run keeps the machine after it ends (``--keep``). Every change is made under one
lock per directory, and every file is written whole (a temporary file, then renamed).

Taking over is the queue's call, not this file's: only the owner's host can tell whether the owner is gone, so this
file replaces a lease only when it still holds exactly what the caller read (``over``).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

# A lease's name and a run's id: what a file name and a libvirt name may hold, nothing a shell would read
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+_-]{0,120}$")
_LOCK_WAIT_S = 60


def _dir(path: str) -> Path:
    d = Path(os.path.expanduser(path))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _file(d: Path, lease: str) -> Path:
    if not NAME.match(lease):
        raise ValueError(f"not a lease name: {lease!r}")
    return d / f"{lease}.json"


@contextlib.contextmanager
def _locked(d: Path):
    """One change at a time in a lease directory, across processes (flock on Linux and macOS, msvcrt on Windows)."""
    with open(d / ".lock", "a+b") as fh:
        if os.name == "nt":
            import msvcrt

            deadline = time.monotonic() + _LOCK_WAIT_S
            while True:
                try:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise TimeoutError(f"the lease directory {d} stayed locked for {_LOCK_WAIT_S} s") from None
                    time.sleep(0.1)
            try:
                yield
            finally:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _read(f: Path) -> dict | None:
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except ValueError:  # a file cut short can't be written by _write; one written by hand is read as no owner
        return {"run": "?", "unreadable": True}


def _write(f: Path, owner: dict) -> None:
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps(owner, sort_keys=True), encoding="utf-8")
    os.replace(tmp, f)


def take(dir: str, lease: str, owner: dict) -> dict:
    """The lease for ``owner`` when nobody holds it; otherwise who does."""
    d = _dir(dir)
    f = _file(d, lease)
    with _locked(d):
        holder = _read(f)
        if holder is not None:
            return {"taken": False, "holder": holder}
        _write(f, {**owner, "lease": lease, "since": time.time()})
        return {"taken": True}


def over(dir: str, lease: str, owner: dict, expected: dict) -> dict:
    """Take the lease from a holder the caller found gone, only if the lease still holds what the caller read."""
    d = _dir(dir)
    f = _file(d, lease)
    with _locked(d):
        holder = _read(f)
        if holder != expected:
            return {"taken": False, "holder": holder}
        _write(f, {**owner, "lease": lease, "since": time.time()})
        return {"taken": True}


def give(dir: str, lease: str, run: str) -> dict:
    """Give the lease back, only if ``run`` holds it."""
    d = _dir(dir)
    f = _file(d, lease)
    with _locked(d):
        holder = _read(f)
        if holder is None or holder.get("run") != run:
            return {"given": False, "holder": holder}
        f.unlink()
        return {"given": True}


def leases(dir: str) -> dict:
    d = _dir(dir)
    with _locked(d):
        return {"leases": [h for f in sorted(d.glob("*.json")) if (h := _read(f)) is not None]}


def memory(dir: str, lease: str) -> dict:
    """What the host can give the machine of ``lease`` now: its free memory, less what the leases taken before this one
    were promised and don't use yet (a machine that is starting, or still growing to its size). Only earlier leases
    count, so two machines that both fit one at a time never wait for each other."""
    held = leases(dir)["leases"]
    mine = next((h for h in held if h.get("lease") == lease), None)
    since = mine["since"] if mine else float("inf")
    promised = 0
    for h in held:
        if h.get("lease") == lease or h.get("since", 0) >= since:
            continue
        promised += max(0, int(h.get("memory_mb") or 0) - _in_use_mb(h.get("domain")))
    return {"available_mb": available_mb(), "promised_mb": promised}


def available_mb() -> int:
    """Memory the host can give a new machine without swapping: Linux's MemAvailable, Windows' available physical."""
    if os.name == "nt":
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                        ("available", ctypes.c_ulonglong), ("total_page", ctypes.c_ulonglong),
                        ("available_page", ctypes.c_ulonglong), ("total_virtual", ctypes.c_ulonglong),
                        ("available_virtual", ctypes.c_ulonglong), ("available_extended", ctypes.c_ulonglong)]

        status = Status()
        status.length = ctypes.sizeof(Status)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            raise OSError("GlobalMemoryStatusEx failed")
        return status.available // (1024 * 1024)
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // 1024
    raise OSError("/proc/meminfo has no MemAvailable")


def _in_use_mb(domain: str | None) -> int:
    """What a running libvirt machine uses of its memory now (its process's resident size); 0 when it doesn't run."""
    if not domain or os.name == "nt" or not NAME.match(domain):
        return 0
    out = subprocess.run(["virsh", "-q", "-c", "qemu:///system", "dommemstat", domain], capture_output=True, text=True,
                         check=False)
    for line in out.stdout.splitlines():
        key, _, value = line.partition(" ")
        if key == "rss" and value.strip().isdigit():
            return int(value) // 1024
    return 0  # not running (yet): nothing of its promise is used


OPS = {"take": take, "over": over, "give": give, "leases": leases, "memory": memory}


def call(op: str, **kw) -> dict:
    return OPS[op](**kw)


def remote_program(op: str, **kw) -> str:
    """This file as a program that makes one call and prints its answer: what is sent to another host's python3."""
    source = Path(__file__).read_text(encoding="utf-8")
    request = json.dumps({"op": op, "kw": kw})
    return f"{source}\n\nprint(json.dumps(_answer({request!r})))\n"


def _answer(request: str) -> dict:
    r = json.loads(request)
    try:
        return {"ok": True, **call(r["op"], **r["kw"])}
    except (OSError, ValueError, TimeoutError) as e:  # said to the caller, which stops the run with these words
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


if __name__ == "__main__" and len(sys.argv) > 1:  # by hand: python lease.py leases <dir>
    print(json.dumps(call(sys.argv[1], dir=sys.argv[2]), indent=2))
