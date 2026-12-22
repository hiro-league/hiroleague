"""Shared PID file-based process management utilities.

Design principles:
  - Only the child process writes its own PID (it knows its real PID).
  - The parent never writes the PID — it polls for the PID file to appear.
  - Only a start or a stop removes the PID file — a read never does, nor does the child.
  - A check that couldn't be made is its own answer: never "stopped", and never enough to end a process.
  - stderr goes to a log file so crashes are diagnosable.
  - In source checkouts, spawn via ``uv run --directory`` so the correct
    workspace venv and editable packages are guaranteed.
  - In installed packages, fall back to ``sys.executable`` because the current
    venv already contains the installed Hiro packages.
"""

from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

from hiro_commons.constants.storage import RUN_DIR
from hiro_commons.log import Logger

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib  # type: ignore[no-redef]

log = Logger.get("PROCESS")

_workspace_root_cache: Path | None = None


def find_workspace_root(start: Path | None = None) -> Path | None:
    """Walk up from *start* (defaults to this file) to find the uv workspace
    root — the directory containing ``pyproject.toml`` with ``[tool.uv.workspace]``.

    Returns None if no workspace root is found.
    The result is cached after the first successful lookup.
    """
    global _workspace_root_cache
    if _workspace_root_cache is not None:
        return _workspace_root_cache

    current = (start or Path(__file__)).resolve()
    for candidate in [current, *current.parents]:
        toml = candidate / "pyproject.toml"
        if toml.exists():
            try:
                data = tomllib.loads(toml.read_text(encoding="utf-8"))
                if "workspace" in data.get("tool", {}).get("uv", {}):
                    _workspace_root_cache = candidate
                    return candidate
            except Exception as exc:
                log.debug("Could not read a pyproject.toml while looking for the workspace root", path=str(toml), error=str(exc))
    return None


def uv_python_cmd() -> list[str]:
    """Return the Python command prefix for spawning Hiro child processes.

    In source checkouts, use ``uv run --directory`` to get the workspace venv
    regardless of how the parent process was launched (debugpy, entry-point
    scripts, Task Scheduler, etc.). In installed packages there is no uv
    workspace root, so use the current interpreter from the active install
    environment.
    """
    root = find_workspace_root()
    if root is not None:
        return ["uv", "run", "--directory", str(root), "python"]

    # PyPI / uv-tool / pipx installs do not include the source uv workspace.
    return [sys.executable]


def spawn_detached(
    cmd: list[str],
    env: dict[str, str] | None = None,
    stderr_log: Path | None = None,
) -> None:
    """Spawn a fully detached background process.

    The caller should NOT try to use the returned PID — the child writes its
    own PID via write_pid().  Use wait_for_pid() to wait for it.
    """
    effective_env = dict(os.environ) if env is None else dict(env)
    effective_env.setdefault("PYTHONUTF8", "1")
    effective_env.setdefault("PYTHONIOENCODING", "utf-8")
    stderr_target = open(stderr_log, "a") if stderr_log else subprocess.DEVNULL  # noqa: SIM115
    if sys.platform == "win32":
        # A hidden console, not none: the child is a launcher (``uv run``, a venv's python.exe) that starts the
        # real Python. With DETACHED_PROCESS that Python has no console, so Windows opens a new window for it;
        # with CREATE_NO_WINDOW it inherits the launcher's hidden one. The new group keeps it out of the parent's
        # Ctrl-C, and it outlives the process that started it.
        subprocess.Popen(
            cmd,
            env=effective_env,
            creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW),
            close_fds=True,
            stdout=subprocess.DEVNULL,
            stderr=stderr_target,
        )
    else:
        subprocess.Popen(
            cmd,
            env=effective_env,
            start_new_session=True,
            close_fds=True,
            stdout=subprocess.DEVNULL,
            stderr=stderr_target,
        )


def wait_for_pid(
    base_path: Path,
    pid_filename: str,
    *,
    timeout: float = 20.0,
    poll_interval: float = 0.15,
    stderr_log: Path | None = None,
) -> int:
    """Wait for a child process to write its PID file and confirm it is alive.

    Raises RuntimeError if the PID file doesn't appear within *timeout*
    seconds or the process is not running when checked.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        pid = read_pid(base_path, pid_filename)
        if pid is not None and is_running(pid):
            return pid
        time.sleep(poll_interval)

    pid = read_pid(base_path, pid_filename)
    if pid is not None and is_running(pid):
        return pid
    tail = stderr_tail(stderr_log)
    stderr_hint = f"\n\nRecent stderr:\n{tail}" if tail else ""
    raise RuntimeError(
        f"Child process did not start within {timeout}s "
        f"(pid_file={base_path / pid_filename}, last_pid={pid})"
        f"{stderr_hint}"
    )


def stderr_tail(stderr_log: Path | None, *, max_lines: int = 40) -> str:
    if stderr_log is None or not stderr_log.exists():
        return ""
    try:
        lines = stderr_log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(lines[-max_lines:])


def pid_file(base_path: Path, pid_filename: str) -> Path:
    return base_path / pid_filename


def channel_pid_file(base_path: Path, channel_name: str) -> Path:
    # Channel pids live beside the server pid under <workspace>/run/, named
    # ``channel-<name>.pid`` to mirror the ``logs/channel-<name>.log`` convention.
    return base_path / RUN_DIR / f"channel-{channel_name}.pid"


def _proc_create_time(pid: int) -> float | None:
    """Process creation timestamp, used as a recycle-proof identity for a PID."""
    try:
        import psutil

        return psutil.Process(pid).create_time()
    except Exception as exc:
        log.debug("Could not read the process's start time", pid=pid, error=str(exc))
        return None


def write_pid(base_path: Path, pid_filename: str, pid: int | None = None) -> None:
    # Line 1: pid. Line 2 (optional): the process create-time, so a later reader can tell our
    # process apart from a different process that the OS later assigned the same recycled PID.
    pid = pid or os.getpid()
    create_time = _proc_create_time(pid)
    payload = str(pid) if create_time is None else f"{pid}\n{create_time}"
    target = pid_file(base_path, pid_filename)
    # pid_filename may point into a subdir (e.g. run/server.pid); ensure it exists.
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(payload, encoding="utf-8")


def read_pid(base_path: Path, pid_filename: str) -> int | None:
    target = pid_file(base_path, pid_filename)
    if not target.exists():
        return None
    try:
        # First line only — the file may also carry a create-time on line 2.
        return int(target.read_text(encoding="utf-8").splitlines()[0].strip())
    except (ValueError, OSError, IndexError):
        return None


def read_pid_record(base_path: Path, pid_filename: str) -> tuple[int | None, float | None]:
    """Return ``(pid, create_time)`` from the pid file. ``create_time`` is ``None`` for
    legacy single-line files (then liveness falls back to PID existence only)."""
    target = pid_file(base_path, pid_filename)
    if not target.exists():
        return None, None
    try:
        lines = target.read_text(encoding="utf-8").splitlines()
        pid = int(lines[0].strip())
    except (ValueError, OSError, IndexError):
        return None, None
    create_time: float | None = None
    if len(lines) > 1 and lines[1].strip():
        try:
            create_time = float(lines[1].strip())
        except ValueError:
            create_time = None
    return pid, create_time


def remove_pid(base_path: Path, pid_filename: str) -> None:
    try:
        pid_file(base_path, pid_filename).unlink(missing_ok=True)
    except OSError:
        pass


# Windows' own check (_windows_pid_exists)
_SYNCHRONIZE = 0x00100000
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_ERROR_ACCESS_DENIED = 5
_ERROR_INVALID_PARAMETER = 87  # OpenProcess: no process has this number
_WAIT_OBJECT_0 = 0
_WAIT_TIMEOUT = 0x102


def _kernel32() -> ctypes.WinDLL:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.GetProcessId.argtypes = [wintypes.HANDLE]
    k32.GetProcessId.restype = wintypes.DWORD
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    return k32


def _windows_pid_exists(pid: int) -> bool | None:
    """Whether a process has this number, asked of Windows itself; None when it couldn't tell. A fix: this ran
    `tasklist`, a new process, which Windows couldn't start with its memory full, and a running core read as
    stopped."""
    try:
        k32 = _kernel32()
        handle = k32.OpenProcess(_SYNCHRONIZE | _PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            error = ctypes.get_last_error()
            if error == _ERROR_ACCESS_DENIED:  # it exists, and belongs to another account
                return True
            return False if error == _ERROR_INVALID_PARAMETER else None
        try:
            if k32.GetProcessId(handle) != pid:  # Windows rounds a number down to a multiple of 4: another process
                return False
            waited = k32.WaitForSingleObject(handle, 0)  # ended, but still held open by someone: no longer running
            return {_WAIT_TIMEOUT: True, _WAIT_OBJECT_0: False}.get(waited)
        finally:
            k32.CloseHandle(handle)
    except (OSError, MemoryError) as exc:
        log.debug("Windows couldn't be asked about a process", pid=pid, error=str(exc))
        return None


def _pid_exists(pid: int) -> bool | None:
    """Whether a process has this number; None when it couldn't be told."""
    if sys.platform == "win32":
        return _windows_pid_exists(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # A fix: the process exists, it belongs to another account (a service core seen from a person's terminal).
        # Read as "not running", that terminal's `hiro` command made its change itself beside the running core.
        return True
    return True


def _runs(pid: int, create_time: float | None) -> bool | None:
    """True: this process runs. False: it is known to be gone, or its number is another process's now (its start time
    differs from ``create_time``). None: it couldn't be told, with a warning. Each caller takes None the safe way: a
    reader as running (is_running), one that ends a process as not confirmed (_confirmed)."""
    exists = _pid_exists(pid)
    if exists and create_time is not None:
        live = _proc_create_time(pid)
        exists = None if live is None else abs(live - create_time) <= 1.0
    if exists is None:
        log.warning("⚠️ Couldn't tell whether a process runs: it is taken as running, and never ended", pid=pid)
    return exists


def is_running(pid: int | None, create_time: float | None = None) -> bool:
    """False only when ``pid`` is known to be gone or, with ``create_time``, known to be another process now (a crashed
    server's number later given to svchost). A check that couldn't be made is not "stopped": read so, a second core
    could start beside the running one. Before ending a process, ask for a confirmed one (stop_process,
    confirmed_pid)."""
    return pid is not None and _runs(pid, create_time) is not False


def read_running_pid(base_path: Path, pid_filename: str) -> int | None:
    """The recorded pid, unless that exact process is known to be gone (identity-verified, so a recycled number is
    not it). It only reads: a fix, it removed the record of a process it took for gone, and one core's status, which
    walks every workspace, so removed the records of others that were running. A start or a stop removes a stale one."""
    pid, create_time = read_pid_record(base_path, pid_filename)
    return pid if is_running(pid, create_time) else None


def confirmed_pid(base_path: Path, pid_filename: str) -> int | None:
    """The recorded pid only when that exact process is confirmed to run: the one to ask before ending it."""
    pid, create_time = read_pid_record(base_path, pid_filename)
    return pid if pid is not None and _runs(pid, create_time) else None


def is_own_group(pid: int) -> bool:
    """True when `pid` is this process or sits in this process's own group (POSIX): a process the core must never
    signal as a group. A plugin and the gateway lead groups of their own (``start_new_session``), so a recorded number
    that lands in the core's group is a number reused after a power cut, never a plugin. Always False on Windows."""
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        return False
    try:
        return os.getpgid(pid) == os.getpgrp()
    except (ProcessLookupError, PermissionError):
        return False


def end_group(pgid: int) -> bool:
    """End a POSIX process group by its id (the pid of the process that leads it): every process still in it, even once
    its leader is gone (a launcher that died leaves the real plugin in the group). Never the core's own group. Returns
    True when the signal was sent; nothing on Windows (a job holds the tree there)."""
    if sys.platform == "win32":
        return False
    if pgid == os.getpgrp():
        log.warning("⚠️ Refused to end the core's own process group", pgid=pgid)
        return False
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:  # the whole group is gone already
        return False
    except PermissionError as exc:
        log.warning("⚠️ Could not end a process group", pgid=pgid, error=str(exc))
        return False
    return True


def kill_process(pid: int, *, include_tree: bool = False) -> bool:
    """Send termination signal. Returns True if the signal was sent.

    ``include_tree`` also kills child processes. Needed for launcher-wrapped
    processes — e.g. a channel plugin spawned via ``uv run`` where ``pid`` is the
    ``uv`` launcher and the real plugin is its child: signalling only the launcher
    would orphan the plugin (it keeps its network connections alive).

    Never the core itself, nor (POSIX) a process in the core's own group: a fix, a number reused after a power cut
    once pointed the group's end at the core's own group, and the core ended itself.
    """
    if is_own_group(pid):
        log.warning("⚠️ Refused to end a process in the core's own group: its number was reused", pid=pid)
        return False
    try:
        if sys.platform == "win32":
            args = ["taskkill", "/PID", str(pid), "/F"]
            if include_tree:
                args.append("/T")  # terminate the whole process tree
            subprocess.run(
                args,
                capture_output=True,
                check=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        elif include_tree:
            # Child was spawned with start_new_session, so it leads its own process
            # group; signal the group to catch launcher + real process together.
            os.killpg(os.getpgid(pid), signal.SIGTERM)
        else:
            os.kill(pid, signal.SIGTERM)
        return True
    except Exception as exc:
        log.debug("Could not stop the process — likely already gone", pid=pid, error=str(exc))
        return False


def write_channel_pid(base_path: Path, channel_name: str, pid: int) -> None:
    """A plugin's process record: its number, then its start time, as the server's own record (write_pid). A fix: a
    number alone, read after a power cut, could name whatever process the system gave that number since."""
    create_time = _proc_create_time(pid)
    payload = str(pid) if create_time is None else f"{pid}\n{create_time}"
    target = channel_pid_file(base_path, channel_name)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(payload, encoding="utf-8")


def read_channel_record(base_path: Path, channel_name: str) -> tuple[int | None, float | None]:
    """A plugin's process record: ``(pid, start time)``; the start time is None for a record with a number alone."""
    target = channel_pid_file(base_path, channel_name)
    return read_pid_record(target.parent, target.name)


def running_channel_pid(base_path: Path, channel_name: str) -> int | None:
    """The recorded plugin's pid, only when that very process still runs: its start time matches the record's. A
    record with a number alone (an older core's, or one whose start time couldn't be read) is not the core's: it is
    removed, never acted on; a plugin left from then is still found by its key folder at the start's sweep. One whose
    process couldn't be checked is neither acted on nor removed."""
    pid, create_time = read_channel_record(base_path, channel_name)
    if pid is None:
        return None
    runs = _runs(pid, create_time) if create_time is not None else False
    if runs:
        return pid
    if runs is False:
        remove_channel_pid(base_path, channel_name)
    return None


def remove_channel_pid(base_path: Path, channel_name: str) -> None:
    try:
        channel_pid_file(base_path, channel_name).unlink(missing_ok=True)
    except OSError:
        pass


def stop_process(base_path: Path, pid_filename: str) -> bool:
    """End the recorded process. False when it was already gone, and when it couldn't be confirmed or ended: then its
    record stays, and ``read_running_pid`` still names it."""
    pid, create_time = read_pid_record(base_path, pid_filename)
    if pid is None:
        return False
    runs = _runs(pid, create_time)
    if runs is None:  # never taskkill a PID we can't confirm is ours
        return False
    if not runs:
        # Recorded process is gone (or the PID was recycled to something else) — clear the stale file.
        remove_pid(base_path, pid_filename)
        return False
    killed = kill_process(pid)
    if killed:
        remove_pid(base_path, pid_filename)
    return killed
