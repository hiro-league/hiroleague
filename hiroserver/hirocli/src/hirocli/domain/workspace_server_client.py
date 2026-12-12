"""HTTP client for the workspace Hiro server lifecycle API (localhost).

Admin UI and CLI use this to call ``POST /invoke`` on the running server —
e.g. ``message_send``, which needs an in-process CommunicationManager.

**The running core is the one writer of its workspace** (the Ground plan, phase 11): a ``hiro`` command that changes
something runs its tool with ``run_tool``, which hands it to the running core through the control port, so the core's
own stores and listeners see it at once (a revoked phone is cut off, a removed person leaves the channels, a new key
is used). With no core running, the command does it in its own process. The bus is per process: a change made beside
a running core would publish its event into nothing (``domain/events.py``).
"""

from __future__ import annotations

import importlib
import os
import sqlite3
import time
import typing
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
from hiro_commons.log import Logger
from hiro_commons.process import is_running, read_pid_record
from pydantic import TypeAdapter

from hirocli.constants import PID_FILENAME
from hirocli.domain.config import load_config
from hirocli.domain.control_token import ControlTokenError, auth_headers, token_path
from hirocli.domain.workspace import WorkspaceError, resolve_workspace

if TYPE_CHECKING:
    from hirocli.domain.packages import Package

log = Logger.get("CLI.CORE")

# How long a core that is starting (its pid written, its port and token not yet) is waited for: as long as a start
# may take, the deploy's own limit for it (deploy/deploy.sh, HIRO_HEALTH_TIMEOUT). A fix (Ground B): its pid is
# written before its settings load, so every save waits the whole start, and 30 s failed the saves of a slow start.
# A core that ends while it starts isn't waited for (post_invoke_sync).
STARTING_CORE_WAIT_S = 240.0

# The errors a tool raises with words for a person (an expected "no"): the control port answers them as a refusal
# (422, the error's class and words) and ``run_tool`` raises the same class again, so a command prints them as it
# does when the tool ran in its own process. Any other error is a bug: the port answers 500 and logs its traceback.
EXPECTED_ERRORS: tuple[type[Exception], ...] = (ValueError, LookupError, WorkspaceError, FileNotFoundError)
# Never expected, though their bases are: a missing key or index, or a text that can't be decoded, is a bug
_BUGS: tuple[type[Exception], ...] = (KeyError, IndexError, UnicodeError)
# Where a refusal's class may come from when it is raised again here
_REFUSAL_MODULES = ("hirocli.", "hiro_commons.", "builtins")


def is_expected(exc: BaseException) -> bool:
    """Whether a tool's error is an expected refusal, with words for a person."""
    return isinstance(exc, EXPECTED_ERRORS) and not isinstance(exc, _BUGS)


def error_name(exc: BaseException) -> str:
    """A refusal's class as the port names it: ``module:Class``."""
    return f"{type(exc).__module__}:{type(exc).__qualname__}"


class CoreRefusal(RuntimeError):
    """The running core refused a call in words (an expected error of the tool, ``EXPECTED_ERRORS``). A
    ``RuntimeError``, as every failed call through the port is, so a caller of ``post_invoke_sync`` prints its words;
    ``run_tool`` raises the tool's own error again."""

    def __init__(self, words: str, error: str) -> None:
        super().__init__(words)
        self.words = words
        self.error = error

    def as_raised_here(self) -> Exception:
        """The tool's own error, as if the tool had run in this process; a ``ValueError`` with the same words when
        its class can't be made here."""
        module, _, name = self.error.partition(":")
        if module.startswith(_REFUSAL_MODULES):
            try:
                cls = getattr(importlib.import_module(module), name, None)
            except ImportError:
                cls = None
            if isinstance(cls, type) and issubclass(cls, EXPECTED_ERRORS) and not issubclass(cls, _BUGS):
                try:
                    return cls(self.words)
                except TypeError:  # a class that takes more than its words (none today): the words, as a ValueError
                    pass
        return ValueError(self.words)


class CoreUnreachable(WorkspaceError):
    """The running core couldn't take a call: its port didn't answer, its token can't be read, or it failed with a
    bug (its log has the traceback). A ``WorkspaceError``, which every command already prints in words."""


def core_runs_elsewhere(workspace_path: Path) -> bool:
    """A core runs for this workspace, in another process than this one. The process is the one that wrote the pid
    file (its start time, when the file has one): another account's process counts as running, so a pid the system
    gave to someone else's program since must not pass for the core. Another account can't look inside the
    workspace (its folders are the core's account's only): it is told so in words, never a traceback."""
    try:
        pid, started = read_pid_record(workspace_path, PID_FILENAME)
    except PermissionError as exc:
        raise CoreUnreachable(
            f"This terminal can't read Hiro's workspace ({workspace_path}): run the command as the account that runs "
            "Hiro, or as an administrator."
        ) from exc
    return pid is not None and pid != os.getpid() and is_running(pid, started)


@dataclass
class Ran:
    """A tool's result, and whether the running core ran it (``live``) or this process did."""

    result: Any
    live: bool


def run_tool(tool: Any, *, timeout_seconds: float = 120.0, **params: Any) -> Any:
    """Run a tool that changes the workspace, or reads its databases, where its one writer is: in the running core,
    through its control port, when one runs for the workspace; else here, in this process (the core stopped, first
    setup, database work). A read goes there too: opening the databases writes, and another account may not.
    Called as the tool is (``run_tool(PersonRemoveTool(), person=..., workspace=...)``); returns its result."""
    return run_tool_where(tool, timeout_seconds=timeout_seconds, **params).result


def run_tool_where(tool: Any, *, timeout_seconds: float = 120.0, **params: Any) -> Ran:
    """``run_tool``, saying where it ran: for a command whose words differ when the change is live.

    ``tool`` is the tool's instance (``tools/base.py``), ``params`` its parameters (``workspace``: a name, an id or
    none for the default). The result is the tool's own result type either way (rebuilt from the port's answer). The
    tool's refusal is raised in its own class and words; a core that can't take the call raises ``CoreUnreachable``.
    A core that starts after the check reads the change from its stores as it starts."""
    workspace = params.pop("workspace", None)
    entry, _ = resolve_workspace(workspace)
    workspace_path = Path(entry.path)
    if not core_runs_elsewhere(workspace_path):
        return Ran(_run_here(tool, workspace_path, workspace, params), live=False)
    try:
        out = post_invoke_sync(workspace_path, tool.name, {**params, "workspace": entry.id},
                               timeout_seconds=timeout_seconds, wait_seconds=STARTING_CORE_WAIT_S)
    except CoreRefusal as exc:
        raise exc.as_raised_here() from exc
    except httpx.TimeoutException as exc:
        # The call reached the core, which may still make the change: never said to have failed, nor sent again
        raise CoreUnreachable(f"Hiro runs, but didn't answer within {timeout_seconds:.0f} s: the change may still be "
                              "made; check it before trying again.") from exc
    except (RuntimeError, httpx.HTTPError) as exc:
        raise CoreUnreachable(f"Hiro runs, but didn't take the change: {exc}") from exc
    log.info("✅ A command's tool run by the running core — its one writer", tool=tool.name)
    return Ran(result_of(tool, out), live=True)


def _run_here(tool: Any, workspace_path: Path, workspace: str | None, params: dict[str, Any]) -> Any:
    """The tool in this process, with no core running. Opening the core's databases writes (their tables, the first
    roles) even for a read: another account's terminal, whose copy is read-only, is told so in words. A fix (Ground B):
    `hiro people list` from another account crashed on SQLite's "attempt to write a readonly database"."""
    from .callers import OWNER_AT_THIS_MACHINE, acting

    try:
        # Ground B phase 11: the hiro command's own process is the owner at this machine, a caller of its own
        with acting(OWNER_AT_THIS_MACHINE):
            return tool.execute(**params, workspace=workspace)
    except sqlite3.OperationalError as exc:
        if "readonly database" not in str(exc):
            raise
        log.warning("⚠️ A command couldn't open Hiro's workspace: this account may only read it", tool=tool.name,
                    path=str(workspace_path))
        raise WorkspaceError(
            f"This account may not change Hiro's workspace ({workspace_path}), and opening it changes it: run the "
            "command as the account that runs Hiro, or as an administrator."
        ) from exc


def result_of(tool: Any, out: dict[str, Any]) -> Any:
    """The port's answer (the tool's result as a dict) as the tool's own result type, from its ``execute``'s return
    annotation."""
    answer = typing.get_type_hints(type(tool).execute).get("return")
    if answer is None or answer is Any:
        return out
    return TypeAdapter(answer).validate_python(out)


def workspace_server_invoke_url(workspace_path: Path) -> str:
    cfg = load_config(workspace_path)
    host = (cfg.http_host or "127.0.0.1").strip() or "127.0.0.1"
    return f"http://{host}:{cfg.http_port}"


def require_workspace_server_running(workspace_path: Path) -> None:
    pid, started = read_pid_record(workspace_path, PID_FILENAME)
    if not is_running(pid, started):
        raise RuntimeError(
            "Hiro workspace server is not running. Start it with `hiro start`, then retry."
        )


def control_headers(workspace_path: Path) -> dict[str, str]:
    """The control token every call to the running core's port carries (``domain/control_token.py``); a terminal
    that can't read it gets the reason in words."""
    try:
        return auth_headers(workspace_path)
    except ControlTokenError as exc:
        raise RuntimeError(str(exc)) from exc


def post_invoke_sync(
    workspace_path: Path,
    tool: str,
    params: dict[str, Any],
    *,
    timeout_seconds: float = 120.0,
    wait_seconds: float = 0.0,
) -> dict[str, Any]:
    """POST ``/invoke``; return the tool result dict. Raises on transport or HTTP error. ``wait_seconds``: a core that
    is starting (its pid written, its port not open yet) is tried again for that long; only a connection refused is
    tried again, so a call the core may have run is never sent twice."""
    require_workspace_server_running(workspace_path)
    base = workspace_server_invoke_url(workspace_path).rstrip("/")
    url = f"{base}/invoke"
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            # Read each time: a core that is starting writes its token just after its pid.
            headers = control_headers(workspace_path)
            with httpx.Client(timeout=timeout_seconds, headers=headers) as client:
                response = client.post(url, json={"tool": tool, "params": params})
            break
        except httpx.ConnectError as exc:
            if not wait_seconds:
                raise
            if time.monotonic() >= deadline:
                raise RuntimeError("The running Hiro didn't answer on its control port.") from exc
            if not core_runs_elsewhere(workspace_path):  # it ended while it started: no port will open
                raise RuntimeError("Hiro stopped while it was starting.") from exc
        except RuntimeError:
            # Only a token not written yet is waited for; one this terminal can't read fails at once.
            if time.monotonic() >= deadline or token_path(workspace_path).exists():
                raise
        time.sleep(0.25)
    if response.status_code >= 400:
        raise _failure(response, tool)
    body = response.json()
    return dict(body["result"])


def _failure(response: httpx.Response, tool: str) -> RuntimeError:
    """A call the core didn't do, in words: its refusal (``CoreRefusal``), or why it couldn't. A fix: a bug in the
    core came back with its exception's text (house rule 1.5.4); the core logs its traceback, the caller gets words."""
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict) and isinstance(body.get("detail"), str):
        if response.status_code == 422 and isinstance(body.get("error"), str):
            return CoreRefusal(body["detail"], body["error"])
        if response.status_code < 500:
            return RuntimeError(f"Hiro refused {tool} ({response.status_code}): {body['detail']}")
    if response.status_code >= 500:
        return RuntimeError(f"Hiro couldn't run {tool}: something went wrong there (`hiro logs problems` shows it).")
    return RuntimeError(f"Hiro refused {tool} ({response.status_code}): {response.reason_phrase}")


def put_package_sync(workspace_path: Path, package: Package, *, timeout_seconds: float = 300.0) -> str:
    """Hand a package's wheels to the running core (``PUT /packages``): the app's wheel, then its libraries; returns
    its id. The core's account may not read the person's files (a service core on Windows can't read their
    Downloads), so the bytes travel, not a path."""
    require_workspace_server_running(workspace_path)
    url = f"{workspace_server_invoke_url(workspace_path).rstrip('/')}/packages"
    package_id = ""
    with httpx.Client(timeout=timeout_seconds, headers=control_headers(workspace_path)) as client:
        for path in (package.path, *package.libraries):
            params = {"file": path.name, **({"package": package_id} if package_id else {})}
            with path.open("rb") as body:
                response = client.put(url, params=params, content=body,
                                      headers={"content-type": "application/octet-stream"})
            if response.status_code >= 400:
                detail = response.text.strip() or response.reason_phrase
                raise RuntimeError(f"Hiro server /packages failed ({response.status_code}): {detail}")
            package_id = str(response.json()["package"])
    return package_id
