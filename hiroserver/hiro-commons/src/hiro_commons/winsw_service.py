"""Windows service support for Hiro executables, through WinSW: install, remove, start, stop and read its state.

``python.exe`` is not a service program (it doesn't answer the service manager), so a Hiro server runs as a Windows
service under WinSW, a small wrapper that is one: the service manager starts WinSW, WinSW starts the program and keeps
it. What WinSW 2.14.2 does, read in its source at the tag (``src/WinSW/WrapperService.cs``):

- the program exits by itself with 0: WinSW reports the service stopped, and it stays stopped;
- it exits with anything else (75 included, a crash, a kill): WinSW exits with that code without reporting a stop, so
  the service manager runs the service's failure actions, which restart it (``<onfailure>``; the last one repeats).
  Between the crash and that restart the service reads STOPPED, with exit code 1067: a stop then holds it stopped
  through the restart delay (:func:`stop_service`);
- a stop sends Ctrl+C to the program, waits ``<stoptimeout>``, then kills the whole process tree;
- ``<serviceaccount>`` with no password installs it as a virtual account (``NT SERVICE\\<id>``), which Windows makes
  when the service is registered: no password, no admin rights.

Each service gets its own copy of WinSW, named after the service, with its configuration beside it
(``<id>.exe`` + ``<id>.xml``). Installing, removing, starting and stopping a service need an administrator; the caller
checks :func:`is_admin` first (:class:`NeedsAdminError`).

Rendering and parsing are pure so they can be unit-tested anywhere; everything that touches the system is
Windows-only.
"""

from __future__ import annotations

import ctypes
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from xml.sax.saxutils import escape, quoteattr

from .fetch import FetchError, fetch_checked, sha256_of
from .log import Logger
# One error type for every system's service, so a caller catches the same one on Linux, Windows and Mac.
from .systemd_service import ServiceError

log = Logger.get("SERVICE")

# The WinSW release every Hiro service runs, reviewed on Dec 20, 2026 (its changes since 2.12.0, read in its source):
# 2.14.2 (Nov 29, 2026). Fix: 2.12.0 disposes the program's process object while its stop still reads it, so now and
# then WinSW crashed once Hiro had stopped ("The handle is invalid"): the stop failed, and Windows started Hiro again
# (the fresh-install test on Windows 11, Dec 20, 2026). 2.14.2 is the first release without it (winsw/winsw pull 1544).
# The SHA-256 is the digest GitHub publishes for the release's file. Changing the release means a new review.
WINSW_VERSION = "2.14.2"
WINSW_URL = "https://github.com/winsw/winsw/releases/download/v2.14.2/WinSW-x64.exe"
WINSW_SHA256 = "77bc980a0ad882ada588d7682ad4281fcdf4a540e6dd599e35d3a28d1f622448"

SC = "sc.exe"
# sc.exe exits with the Windows error code: ERROR_SERVICE_ALREADY_RUNNING
_SERVICE_ALREADY_RUNNING = 1056
# ERROR_SERVICE_NOT_ACTIVE: `sc stop` on a service that has just stopped by itself
_SERVICE_NOT_ACTIVE = 1062
# ERROR_PROCESS_ABORTED: the service's exit code when its program ended without a stop reported (a crash), so the
# service manager's restart is due after the restart delay
_CRASHED = 1067
# The wait before the service manager starts a crashed service again (the systemd unit's RestartSec), and how much
# longer a stop watches for that restart: the service manager's timer and the state read once a second
RESTART_DELAY_S = 5
_RESTART_MARGIN_S = 10.0
# The longest a stop holds a service that keeps coming back
_HOLD_LIMIT_S = 180.0
# How long a stopped service's WinSW may take to let go of its own file
_FILE_RELEASE_S = 15.0
ICACLS = "icacls.exe"
# Well-known SIDs, so the grants work on a Windows in any language.
SID_SYSTEM = "*S-1-5-18"
SID_ADMINISTRATORS = "*S-1-5-32-544"
SID_USERS = "*S-1-5-32-545"
VIRTUAL_ACCOUNT_DOMAIN = "NT SERVICE"

_ID_RE = re.compile(r"^[A-Za-z0-9_.\-]+$")
_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_COMMAND_TIMEOUT_S = 120
_ERROR_SERVICE_DOES_NOT_EXIST = 1060
_ERROR_CANCELLED = 1223  # the person said No to the UAC prompt


class NeedsAdminError(ServiceError):
    """The operation registers or changes a service and must run as an administrator."""

    def __init__(self, action: str, command: str) -> None:
        self.action = action
        self.command = command
        super().__init__(
            f"{action} needs an administrator: Windows only lets one register or change a service. "
            f"Run it from an administrator terminal:\n  {command}"
        )


@dataclass(frozen=True)
class WinswSpec:
    """Everything a WinSW configuration needs. ``executable`` must be an absolute path."""

    id: str
    name: str
    description: str
    executable: Path
    arguments: list[str]
    working_directory: Path
    log_dir: Path
    environment: dict[str, str] = field(default_factory=dict)
    # How long a stop waits for the program after Ctrl+C before killing it (the systemd unit's TimeoutStopSec).
    stop_timeout_s: int = 60
    # The wait before the service manager starts it again (the systemd unit's RestartSec).
    restart_delay_s: int = RESTART_DELAY_S

    @property
    def account(self) -> str:
        return f"{VIRTUAL_ACCOUNT_DOMAIN}\\{self.id}"


@dataclass
class ServiceState:
    """What the service manager reports about a service (``installed`` False when it doesn't know it)."""

    name: str
    installed: bool
    state: str = "unknown"  # RUNNING, STOPPED, START_PENDING...
    pid: int | None = None
    start_type: str = ""  # AUTO_START (DELAYED), DEMAND_START...
    account: str = ""
    binary_path: str = ""
    exit_code: int | None = None


# ---------------------------------------------------------------------------
# Names and paths
# ---------------------------------------------------------------------------


def validate_id(name: str) -> str:
    if not name or not _ID_RE.match(name) or len(name) > 80:
        raise ServiceError(f"'{name}' is not a valid service name: use letters, digits, '-', '_' or '.'.")
    return name


def wrapper_path(service_dir: Path, service_id: str) -> Path:
    """Where the service's own copy of WinSW lives; its configuration is the same name with ``.xml``."""
    return service_dir / f"{validate_id(service_id)}.exe"


def config_path(service_dir: Path, service_id: str) -> Path:
    return service_dir / f"{validate_id(service_id)}.xml"


# ---------------------------------------------------------------------------
# Rendering and parsing (pure)
# ---------------------------------------------------------------------------


def _no_percent(label: str, value: str) -> str:
    # WinSW expands %NAME% in its settings: a literal '%' would start the program with another value.
    if "%" in value:
        raise ServiceError(f"{label} must not contain '%' (WinSW would read it as a variable): {value}")
    return value


def render_config(spec: WinswSpec) -> str:
    """Return the WinSW configuration text for ``spec``."""
    validate_id(spec.id)
    if not PureWindowsPath(spec.executable).is_absolute():
        raise ServiceError("The service's program must be an absolute path.")
    arguments = subprocess.list2cmdline(spec.arguments)
    lines = [
        f"<!-- {spec.id}.xml: written by `hiro service install`. Run that again to change it; edits here are lost. -->",
        "<service>",
        f"  <id>{escape(spec.id)}</id>",
        f"  <name>{escape(spec.name)}</name>",
        f"  <description>{escape(spec.description)}</description>",
        f"  <executable>{escape(_no_percent('The program path', str(spec.executable)))}</executable>",
        f"  <arguments>{escape(_no_percent('The arguments', arguments))}</arguments>",
        f"  <workingdirectory>{escape(_no_percent('The working folder', str(spec.working_directory)))}</workingdirectory>",
    ]
    for key, value in spec.environment.items():
        if not _ENV_NAME_RE.match(key):
            raise ServiceError(f"'{key}' is not a valid environment variable name.")
        lines.append(f"  <env name={quoteattr(key)} value={quoteattr(_no_percent(key, value))}/>")
    lines += [
        # A virtual account: Windows makes NT SERVICE\<id> when the service is registered; no password.
        "  <serviceaccount>",
        f"    <domain>{VIRTUAL_ACCOUNT_DOMAIN}</domain>",
        f"    <user>{escape(spec.id)}</user>",
        "  </serviceaccount>",
        # Starts at boot with nobody signed in; delayed, so the network is up when the server starts.
        "  <startmode>Automatic</startmode>",
        "  <delayedAutoStart>true</delayedAutoStart>",
        # Any exit but 0 is a failure, and every failure restarts it (the last action repeats).
        f'  <onfailure action="restart" delay="{spec.restart_delay_s} sec"/>',
        "  <resetfailure>1 hour</resetfailure>",
        f"  <stoptimeout>{spec.stop_timeout_s} sec</stoptimeout>",
        f"  <logpath>{escape(_no_percent('The log folder', str(spec.log_dir)))}</logpath>",
        '  <log mode="roll-by-size">',
        "    <sizeThreshold>10240</sizeThreshold>",
        "    <keepFiles>8</keepFiles>",
        "  </log>",
        "</service>",
        "",
    ]
    return "\n".join(lines)


def _fields(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip().isupper():
            out[key.strip()] = value.strip()
    return out


def parse_sc_output(name: str, queryex: str, qc: str) -> ServiceState:
    """Turn ``sc.exe queryex <name>`` and ``sc.exe qc <name>`` output into a :class:`ServiceState`."""
    q = _fields(queryex)
    c = _fields(qc)
    state_words = q.get("STATE", "").split()
    pid_text = q.get("PID", "0")
    pid = int(pid_text) if pid_text.isdigit() and int(pid_text) > 0 else None
    exit_words = q.get("WIN32_EXIT_CODE", "").split()
    start_words = c.get("START_TYPE", "").split()
    return ServiceState(
        name=name,
        installed=True,
        state=state_words[1] if len(state_words) > 1 else "unknown",
        pid=pid,
        start_type=" ".join(start_words[1:]) if len(start_words) > 1 else "",
        account=c.get("SERVICE_START_NAME", ""),
        binary_path=c.get("BINARY_PATH_NAME", "").strip('"'),
        exit_code=int(exit_words[0]) if exit_words and exit_words[0].isdigit() else None,
    )


# ---------------------------------------------------------------------------
# System access (Windows only)
# ---------------------------------------------------------------------------


def require_windows() -> None:
    if sys.platform != "win32":
        raise ServiceError("This is the Windows service; this system is not Windows.")


def is_admin() -> bool:
    if sys.platform != "win32":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except OSError:
        # The call itself failed: treat as not elevated, so the caller asks for elevation instead of failing later.
        log.warning("⚠️ Could not tell whether this terminal is elevated — HiroServer · service", exc_info=True)
        return False


def filesystem_of(path: Path) -> str:
    """The file system of the drive ``path`` is on (``NTFS``, ``exFAT``, ``FAT32``, ``ReFS``...)."""
    require_windows()
    root = Path(path.resolve().anchor)
    name = ctypes.create_unicode_buffer(64)
    ok = ctypes.windll.kernel32.GetVolumeInformationW(  # type: ignore[attr-defined]
        str(root), None, 0, None, None, None, name, len(name)
    )
    if not ok:
        raise ServiceError(f"Could not read the file system of {root} (is the drive there?).")
    return name.value


def require_permissions_disk(path: Path, label: str) -> None:
    """Refuse a folder on a disk with no permissions (FAT, exFAT): the family's data would be open to every account."""
    fs = filesystem_of(path)
    if fs.upper() not in ("NTFS", "REFS"):
        raise ServiceError(
            f"{label} {path} is on a {fs} disk, which has no permissions: every account on this PC could read "
            "it, the family's data included. Choose a folder on an NTFS disk."
        )


def _run(cmd: list[str], *, timeout: float = _COMMAND_TIMEOUT_S) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(  # noqa: S603 — fixed programs (sc.exe, icacls.exe, the service's WinSW), no shell
            cmd, capture_output=True, text=True, timeout=timeout, check=False,
            encoding="utf-8", errors="replace",
        )
    except FileNotFoundError as exc:
        raise ServiceError(f"'{cmd[0]}' was not found.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ServiceError(f"'{' '.join(cmd)}' did not finish within {int(timeout)} s.") from exc


def _run_ok(cmd: list[str], what: str, *, ok_codes: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess[str]:
    result = _run(cmd)
    if result.returncode not in ok_codes:
        detail = (result.stderr or result.stdout).strip().splitlines()[-3:]
        log.error("❌ A service command failed — HiroServer · service", command=" ".join(cmd), error=" | ".join(detail))
        raise ServiceError(f"{what} failed: {' '.join(detail) or f'exit code {result.returncode}'}")
    return result


def lock_folder(path: Path, *, service_id: str, service_rights: str) -> None:
    """Give ``path`` (and what it holds) its own permissions: SYSTEM and administrators in full, the service with
    ``service_rights`` (``M`` change, ``RX`` read and run), nobody else. Inherited permissions are dropped."""
    account = f"{VIRTUAL_ACCOUNT_DOMAIN}\\{validate_id(service_id)}"
    _run_ok(
        [
            ICACLS, str(path), "/inheritance:r",
            "/grant:r", f"{SID_SYSTEM}:(OI)(CI)F",
            "/grant:r", f"{SID_ADMINISTRATORS}:(OI)(CI)F",
            "/grant:r", f"{account}:(OI)(CI){service_rights}",
        ],
        f"Setting the permissions of {path}",
    )


def lock_program_folder(path: Path) -> None:
    """The program folder: everyone may read and run it, only administrators may change it (a planted file there
    would run as the service)."""
    _run_ok(
        [
            ICACLS, str(path), "/inheritance:r",
            "/grant:r", f"{SID_SYSTEM}:(OI)(CI)F",
            "/grant:r", f"{SID_ADMINISTRATORS}:(OI)(CI)F",
            "/grant:r", f"{SID_USERS}:(OI)(CI)RX",
        ],
        f"Setting the permissions of {path}",
    )


def grant_read(path: Path, *, service_id: str) -> None:
    """Let the service read and run what ``path`` holds, by name: a virtual account's membership of Users is not
    something to count on."""
    account = f"{VIRTUAL_ACCOUNT_DOMAIN}\\{validate_id(service_id)}"
    _run_ok([ICACLS, str(path), "/grant", f"{account}:(OI)(CI)RX"], f"Letting the service read {path}")


def grant_change(path: Path, *, service_id: str) -> None:
    """Let another service change what ``path`` holds, beside the rights it already has: a folder two services share
    (the front door's admin socket, which the core opens: Windows asks for write access to connect to a unix socket).
    What the folder already holds takes the grant too."""
    account = f"{VIRTUAL_ACCOUNT_DOMAIN}\\{validate_id(service_id)}"
    _run_ok([ICACLS, str(path), "/grant", f"{account}:(OI)(CI)M"], f"Letting the service {service_id} use {path}")


def lock_file(path: Path, *, service_id: str) -> None:
    """A secrets file: SYSTEM and administrators in full, the service may read and change it (it saves the keys typed
    in its pages), nobody else."""
    account = f"{VIRTUAL_ACCOUNT_DOMAIN}\\{validate_id(service_id)}"
    _run_ok(
        [
            ICACLS, str(path), "/inheritance:r",
            "/grant:r", f"{SID_SYSTEM}:F",
            "/grant:r", f"{SID_ADMINISTRATORS}:F",
            "/grant:r", f"{account}:M",
        ],
        f"Setting the permissions of {path}",
    )


def fetch_wrapper(dest: Path, shared: Path | None = None) -> bool:
    """Put the pinned WinSW at ``dest`` (checked against its SHA-256); True when it was downloaded.

    ``shared`` is the machine's downloads folder: every service has its own WinSW, downloaded once per machine.
    """
    try:
        return fetch_checked(WINSW_URL, dest, WINSW_SHA256, shared=shared)
    except FetchError as exc:
        # Already logged where it failed; the caller shows a service error's words to the person.
        raise ServiceError(str(exc)) from exc


def _fetch_new_wrapper(wrapper: Path, shared: Path | None) -> Path | None:
    """Download the pinned WinSW beside the service's own when that is another release (or none); None when it is the
    pinned one already. Fix: the running service holds its WinSW's file, and Windows refuses to replace a running
    program, so a new release could not be put over it while the service ran."""
    if wrapper.is_file() and sha256_of(wrapper) == WINSW_SHA256:
        return None
    new = wrapper.with_name(f"{wrapper.stem}.new.exe")
    fetch_wrapper(new, shared)
    return new


def _put_wrapper(new: Path, wrapper: Path) -> None:
    """Put the downloaded WinSW in its place, once the stopped service's process has let go of the old one."""
    deadline = time.monotonic() + _FILE_RELEASE_S
    while True:
        try:
            os.replace(new, wrapper)
            return
        except OSError as exc:
            if not isinstance(exc, PermissionError) or time.monotonic() >= deadline:
                log.error("❌ Could not replace the service's WinSW — HiroServer · service",
                          path=str(wrapper), error=str(exc))
                raise ServiceError(f"Could not replace {wrapper}: another program is using it.") from exc
        time.sleep(0.5)


def service_state(name: str) -> ServiceState:
    """Ask the service manager about the service (no administrator needed)."""
    require_windows()
    validate_id(name)
    queryex = _run([SC, "queryex", name])
    if queryex.returncode == _ERROR_SERVICE_DOES_NOT_EXIST:
        return ServiceState(name=name, installed=False)
    if queryex.returncode != 0:
        detail = (queryex.stderr or queryex.stdout).strip()
        raise ServiceError(f"Could not read the state of the service {name}: {detail}")
    qc = _run([SC, "qc", name])
    return parse_sc_output(name, queryex.stdout, qc.stdout if qc.returncode == 0 else "")


def wait_for_state(name: str, wanted: str, *, timeout_s: float = 90.0) -> ServiceState:
    """Wait until the service reports ``wanted`` (RUNNING, STOPPED); raise when it doesn't in time."""
    deadline = time.monotonic() + timeout_s
    state = service_state(name)
    while state.state != wanted and time.monotonic() < deadline:
        time.sleep(1.0)
        state = service_state(name)
    if state.state != wanted:
        raise ServiceError(f"The service {name} is {state.state}, not {wanted}, after {int(timeout_s)} s.")
    return state


def _wrapper(wrapper: Path, command: str, what: str) -> None:
    _run_ok([str(wrapper), command], what)


def install_service(spec: WinswSpec, service_dir: Path, *, downloads: Path | None = None) -> None:
    """Write the service's WinSW and configuration, register the service, and leave it stopped.

    A service already registered under this name is stopped and removed first, so installing again picks up the new
    configuration. The caller starts it once the folders it needs have their permissions (the account exists only
    from here on). ``downloads`` is the machine's downloads folder (``fetch.shared_downloads``).
    """
    require_windows()
    if not is_admin():
        raise ServiceError("Installing a Windows service must run as an administrator.")
    service_dir.mkdir(parents=True, exist_ok=True)
    wrapper = wrapper_path(service_dir, spec.id)
    # Downloaded before the running service is touched: a failed download leaves it as it was
    new = _fetch_new_wrapper(wrapper, downloads)
    if service_state(spec.id).installed:
        remove_service(spec.id)
    if new is not None:
        _put_wrapper(new, wrapper)
    xml = config_path(service_dir, spec.id)
    tmp = xml.with_suffix(".xml.tmp")
    try:
        tmp.write_text(render_config(spec), encoding="utf-8")
        os.replace(tmp, xml)
    except OSError as exc:
        log.error("❌ Could not write the service configuration — HiroServer · service", path=str(xml), error=str(exc))
        raise ServiceError(f"Could not write {xml}: {exc}") from exc
    _wrapper(wrapper, "install", f"Registering the service {spec.id}")
    log.info("✅ Service registered — HiroServer · service", service=spec.id, account=spec.account, config=str(xml))


def start_service(name: str) -> ServiceState:
    """Start the service and wait until it runs; a running one is left as it is."""
    require_windows()
    state = service_state(name)
    if state.state == "RUNNING":
        return state
    # 1056, "already running": the service manager started it meanwhile (its restart after a failure), or it is
    # starting. What was asked is under way, so wait for it: an upgrade's going back failed on it (the fresh-install
    # test, Nov 28, 2026), and the next upgrade was then refused.
    _run_ok([SC, "start", name], f"Starting the service {name}", ok_codes=(0, _SERVICE_ALREADY_RUNNING))
    return wait_for_state(name, "RUNNING")


def stop_service(name: str) -> ServiceState:
    """Stop the service and wait until it has; a stopped one is left as it is, unless it stopped by a crash.
    Fix (Dec 10, the fresh-install test on Windows 11): a program that crashes at start reads STOPPED between its
    crash and the service manager's restart, so an upgrade going back skipped the stop; the manager then started the
    crashing version again, and the old version, put back, wasn't running when the going back said it was."""
    require_windows()
    state = service_state(name)
    if not state.installed or (state.state == "STOPPED" and state.exit_code != _CRASHED):
        return state
    if state.state != "STOPPED":
        state = _stop_now(name)
    return _hold_stopped(name, state)


def _stop_now(name: str) -> ServiceState:
    # 1062: it stopped by itself between the state read and the stop (a crash: the hold below sees to its restart)
    _run_ok([SC, "stop", name], f"Stopping the service {name}", ok_codes=(0, _SERVICE_NOT_ACTIVE))
    # The stop timeout in the configuration (60 s) plus the time to report it.
    return wait_for_state(name, "STOPPED", timeout_s=90.0)


def _hold_stopped(name: str, state: ServiceState) -> ServiceState:
    """After a crash, watch through the restart delay: the service manager's restart is stopped as it comes. Done once
    the service was stopped cleanly (exit code 0) or stayed stopped through the whole delay."""
    if state.exit_code != _CRASHED:
        return state
    log.info(f"Service {name} stopped by a crash: held stopped through its restart in {RESTART_DELAY_S} s",
             service=name)
    limit = time.monotonic() + _HOLD_LIMIT_S
    quiet_until = time.monotonic() + RESTART_DELAY_S + _RESTART_MARGIN_S
    while time.monotonic() < quiet_until:
        if time.monotonic() > limit:
            raise ServiceError(f"The service {name} kept starting again for {int(_HOLD_LIMIT_S)} s after a stop.")
        time.sleep(1.0)
        state = service_state(name)
        if state.state == "RUNNING":
            log.info(f"Service {name} started again after its crash: stopped", service=name)
            state = _stop_now(name)
            if state.exit_code != _CRASHED:
                return state
        if state.state != "STOPPED":  # starting or stopping: watched again through a whole delay
            quiet_until = time.monotonic() + RESTART_DELAY_S + _RESTART_MARGIN_S
    return state


def remove_service(name: str) -> bool:
    """Stop the service and unregister it; return False when it wasn't installed. Files are kept."""
    require_windows()
    if not is_admin():
        raise ServiceError("Removing a Windows service must run as an administrator.")
    state = service_state(name)
    if not state.installed:
        return False
    stop_service(name)
    _run_ok([SC, "delete", name], f"Removing the service {name}")
    deadline = time.monotonic() + 30.0
    while service_state(name).installed and time.monotonic() < deadline:
        time.sleep(0.5)
    log.info("✅ Service removed — HiroServer · service", service=name)
    return True


# ---------------------------------------------------------------------------
# Elevation
# ---------------------------------------------------------------------------


class _ShellExecuteInfo(ctypes.Structure):
    _fields_ = [  # noqa: RUF012 — ctypes' own declaration
        ("cbSize", ctypes.c_uint32),
        ("fMask", ctypes.c_ulong),
        ("hwnd", ctypes.c_void_p),
        ("lpVerb", ctypes.c_wchar_p),
        ("lpFile", ctypes.c_wchar_p),
        ("lpParameters", ctypes.c_wchar_p),
        ("lpDirectory", ctypes.c_wchar_p),
        ("nShow", ctypes.c_int),
        ("hInstApp", ctypes.c_void_p),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", ctypes.c_wchar_p),
        ("hkeyClass", ctypes.c_void_p),
        ("dwHotKey", ctypes.c_uint32),
        ("hIconOrMonitor", ctypes.c_void_p),
        ("hProcess", ctypes.c_void_p),
    ]


class ElevationRefused(ServiceError):
    """The person said No to the administrator prompt."""


def run_elevated(args: list[str], *, cwd: Path | None = None) -> int:
    """Run ``args`` as an administrator (one UAC prompt), wait for it, and return its exit code.

    The elevated program opens its own window, so its output doesn't come back here: the caller passes it a file to
    write its outcome to.
    """
    require_windows()
    see_mask_nocloseprocess = 0x40
    sw_shownormal = 1
    info = _ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = see_mask_nocloseprocess
    info.lpVerb = "runas"
    info.lpFile = args[0]
    info.lpParameters = subprocess.list2cmdline(args[1:])
    info.lpDirectory = str(cwd) if cwd else None
    info.nShow = sw_shownormal
    shell32 = ctypes.windll.shell32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(_ShellExecuteInfo)]
    kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        error = ctypes.get_last_error() or kernel32.GetLastError()
        if error == _ERROR_CANCELLED:
            raise ElevationRefused("The administrator prompt was declined, so nothing was changed.")
        raise ServiceError(f"Could not start an administrator terminal (Windows error {error}).")
    try:
        infinite = 0xFFFFFFFF
        kernel32.WaitForSingleObject(info.hProcess, infinite)
        code = ctypes.c_uint32()
        kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        return int(code.value)
    finally:
        kernel32.CloseHandle(info.hProcess)
