"""The Hiro server as a Linux systemd service: what `hiro service install` puts on the system.

Builds the Hiro-specific parts (service name, the `hiro start --foreground` command line of the Hiro home's current
release, the environment with the data folder it names, the secrets-file template from the provider catalog) and hands
them to the generic ``hiro_commons.systemd_service``. It runs as the core's own account (core_account).
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import sys
from pathlib import Path

from hiro_commons.systemd_service import (
    NULL_KEYRING_BACKEND,
    ServiceError,
    ServiceSpec,
    env_file_path,
    render_env_file,
    unit_file_name,
)

from .constants import ENV_DATA_DIR, ENV_SERVICE_MANAGER, SERVICE_RESTART_EXIT_CODE
from .domain.hiro_home import ENV_HIRO_HOME, channels_folder, default_home

SERVICE_BASE_NAME = "hiro"
SERVICE_DESCRIPTION = "HiroLeague server"
DOCS_URL = "https://docs.hiroleague.com/hiro/get-started/linux-service"
# Standard system PATH after the folder `hiro` lives in (it also holds hirogate) and the Hiro home's channels'
# commands, which the server starts.
_SYSTEM_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


def service_name(workspace: str | None) -> str:
    """``hiro`` for the default workspace, ``hiro-<workspace>`` for a named one."""
    if not workspace:
        return SERVICE_BASE_NAME
    slug = re.sub(r"[^A-Za-z0-9_.\-]+", "-", workspace).strip("-")
    if not slug:
        raise ServiceError(f"Cannot make a service name from workspace '{workspace}'.")
    return f"{SERVICE_BASE_NAME}-{slug}"


def hiro_executable() -> str:
    """Absolute path of the `hiro` being run, symlinks kept.

    Kept unresolved on purpose: a stable link such as /opt/hiroleague/current/bin/hiro is what
    the unit must call, so a new install (the link moving) is picked up on the next start.
    Under ``sudo`` the PATH is reset, so the running program's own path is preferred.
    """
    argv0 = sys.argv[0] if sys.argv else ""
    # On Windows the program is hiro.exe, and its launcher may pass the path without the suffix.
    for candidate in (argv0, f"{argv0}.exe"):
        if argv0 and Path(candidate).name.lower() in ("hiro", "hiro.exe") and os.path.isfile(candidate):
            return os.path.abspath(candidate)
    found = shutil.which("hiro")
    if found:
        return os.path.abspath(found)
    raise ServiceError(
        "Could not find the `hiro` program. Run this command through the installed `hiro`, "
        "e.g. `sudo /opt/hiroleague/current/bin/hiro service install`."
    )


def sudo_command(exe: str, action: str, *, workspace: str | None, core_name: str | None = None) -> str:
    """The exact command to re-run ``hiro service <action>`` as root: the full path to `hiro` because sudo resets
    PATH (``~/.local/bin`` is not on it)."""
    parts = ["sudo", exe, "service", action]
    if workspace:
        parts += ["--workspace", workspace]
    if core_name:
        parts += ["--name", core_name]
    return " ".join(shlex.quote(p) for p in parts)


def home() -> str:
    """The Hiro home: HIRO_HOME, else /opt/hiroleague (a POSIX path, whatever system builds it: the tests run on
    Windows too)."""
    return (os.environ.get(ENV_HIRO_HOME, "").strip() or str(default_home("linux"))).replace("\\", "/")


def program(home_folder: str) -> str:
    """What the unit runs: the release ``current`` links to, root's (the design's phase 13), so a deploy or an install
    that moves the link is picked up at the next start."""
    return f"{home_folder.rstrip('/')}/current/bin/hiro"


def data_dir(home_folder: str) -> str:
    """The core's data folder, named to the service by HIRO_DATA_DIR: ``<home>/data`` (as on Windows)."""
    return f"{home_folder.rstrip('/')}/data"


# systemd ends and restarts a core that says nothing for this long (Ground B, phase 12): its watcher thread says "I'm
# alive" every third of it, whatever its main loop does, so only a program whose every thread froze is ended
WATCHDOG_S = 120


def build_spec(*, user: str, group: str, workspace: str | None, home_folder: str | None = None) -> ServiceSpec:
    name = service_name(workspace)
    where = home_folder or home()
    exe = program(where)
    exec_args = [exe, "start", "--foreground"]
    if workspace:
        exec_args += ["--workspace", workspace]
    bin_dir = exe.rsplit("/", 1)[0]
    channels_bin = str(channels_folder(Path(where)).bin).replace("\\", "/")
    return ServiceSpec(
        name=name,
        description=SERVICE_DESCRIPTION if not workspace else f"{SERVICE_DESCRIPTION} ({workspace})",
        user=user,
        group=group,
        exec_args=exec_args,
        env_file=env_file_path(name),
        environment={
            # No desktop keyring on a server: secrets come from the env file
            # (credential_store falls back to the catalog's env variables).
            "PYTHON_KEYRING_BACKEND": NULL_KEYRING_BACKEND,
            ENV_SERVICE_MANAGER: "systemd",
            ENV_HIRO_HOME: where,
            ENV_DATA_DIR: data_dir(where),
            "PATH": f"{bin_dir}:{channels_bin}:{_SYSTEM_PATH}",
            # Log lines reach the journal as they happen, not when a buffer fills.
            "PYTHONUNBUFFERED": "1",
        },
        restart_exit_code=SERVICE_RESTART_EXIT_CODE,
        documentation=DOCS_URL,
        # The loop watcher's thread says "I'm alive" from the program's first moment (runtime/loop_sentinel.py)
        watchdog_s=WATCHDOG_S,
    )


def provider_env_sections() -> list[tuple[str, list[str]]]:
    """Every provider variable the server reads, from the bundled catalog (stays in sync with it)."""
    from .domain.model_catalog import get_model_catalog

    keys: list[str] = []
    accounts: list[str] = []
    for provider in get_model_catalog().key_holders():
        keys += [k for k in provider.credential_env_keys if k not in keys]
        accounts += [k for k in provider.account_env_keys if k not in accounts]
    return [
        ("Provider API keys: uncomment the ones you use and paste the key after '='.", keys),
        ("Provider account ids (only for the providers that need one).", accounts),
    ]


def env_file_content(name: str) -> str:
    return render_env_file(
        service_name=name,
        user="root",
        restart_command=f"sudo systemctl restart {unit_file_name(name)}",
        sections=provider_env_sections(),
        access_line="# Only root and the core's account can read and change it (mode 0600): a key you type in Hiro is saved here.",
    )
