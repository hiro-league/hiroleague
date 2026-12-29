"""The Hiro server as a Windows service: what `hiro service install` puts on the system.

The service runs as its own virtual account (``NT SERVICE\\hiro``), which can't read anything under a person's
profile: not uv's Python, not the `hiro` that `uv tool install` put there, not their workspace. So everything the
service runs and keeps lives in one machine-wide folder, the Hiro home (``%ProgramData%\\HiroLeague`` unless the
install names another), the way Simone's deploy uses ``/opt/hiroleague``:

    <home>\\python\\              the Python uv installs (UV_PYTHON_INSTALL_DIR)
    <home>\\releases\\<time>\\    one install of Hiro League (its tools and its bin\\hiro.exe)
    <home>\\service\\<name>.exe   the service's own copy of WinSW, and <name>.xml beside it
    <home>\\cache\\downloads\\    one checked copy of each pinned download (WinSW, Caddy) for every service
    <home>\\channels\\            the channels' programs the service installs (domain/hiro_home.py), which it may change
    <home>\\<name>.env            the secrets file (provider keys), read by the server itself
    <data>\\                      the workspace registry and workspaces (HIRO_DATA_DIR); <home>\\data unless named
    <data>\\service-logs\\        WinSW's own log and what the server writes before its log file is open

Builds the Hiro-specific parts and hands them to the generic ``hiro_commons.winsw_service``; mirrors
``hirocli.linux_service``. The release install is every system's (``hirocli.release_install``).
"""

from __future__ import annotations

import os
from pathlib import Path, PureWindowsPath

from hiro_commons.log import Logger
from hiro_commons.systemd_service import NULL_KEYRING_BACKEND, ServiceError, render_env_file
from hiro_commons.winsw_service import WinswSpec

from .constants import ENV_DATA_DIR, ENV_SECRETS_FILE, ENV_SERVICE_MANAGER
from .domain.hiro_home import ENV_HIRO_HOME, channels_folder
from .linux_service import SERVICE_DESCRIPTION, provider_env_sections, service_name
from .release_install import DATA_FOLDER, Layout

log = Logger.get("CLI.SERVICE")

def default_home() -> Path:
    return Path(os.environ.get("ProgramData") or r"C:\ProgramData") / "HiroLeague"


def layout(home: str | None, data_dir: str | None) -> Layout:
    """The install's folders: the ones named, else the defaults. Both must be absolute."""
    home_path = Path(home).expanduser() if home else default_home()
    data_path = Path(data_dir).expanduser() if data_dir else home_path / DATA_FOLDER
    for label, path in (("--home", home_path), ("--data-dir", data_path)):
        # PureWindowsPath: these are Windows paths, whatever system checks them (the tests run on Linux too).
        if not PureWindowsPath(path).is_absolute():
            raise ServiceError(f"{label} must be a full path, such as D:\\HiroLeague (got '{path}').")
    return Layout(home=home_path, data_dir=data_path, system="win32")


def _system_path(bin_dir: Path, channels_bin: Path) -> str:
    # The service gets the machine's environment, not a person's; spelled out (WinSW would expand a %NAME%) with the
    # release's own bin first (it also holds hirogate), then the Hiro home's channels' commands the server starts.
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    parts = [str(bin_dir), str(channels_bin),rf"{root}\System32", root, rf"{root}\System32\Wbem", rf"{root}\System32\WindowsPowerShell\v1.0"]
    return ";".join(parts)


def build_spec(*, exe: Path, lay: Layout, workspace: str | None) -> WinswSpec:
    name = service_name(workspace)
    arguments = ["start", "--foreground"]
    if workspace:
        arguments += ["--workspace", workspace]
    return WinswSpec(
        id=name,
        name=f"HiroLeague ({name})",
        description=SERVICE_DESCRIPTION if not workspace else f"{SERVICE_DESCRIPTION} ({workspace})",
        executable=exe,
        arguments=arguments,
        working_directory=lay.data_dir,
        log_dir=lay.logs_dir,
        environment={
            # The service's account has an empty keyring nobody can fill: keys come from the secrets file.
            "PYTHON_KEYRING_BACKEND": NULL_KEYRING_BACKEND,
            ENV_SERVICE_MANAGER: "winsw",
            ENV_SECRETS_FILE: str(lay.secrets_file(name)),
            ENV_DATA_DIR: str(lay.data_dir),
            ENV_HIRO_HOME: str(lay.home),  # an install's --home: the core installs apps and channels there
            "PATH": _system_path(exe.parent, channels_folder(lay.home).bin),
            "PYTHONUNBUFFERED": "1",
            # WinSW writes what the server prints to a file: UTF-8, so a line with an emoji doesn't fail.
            "PYTHONIOENCODING": "utf-8",
        },
    )


def env_file_content(name: str) -> str:
    return render_env_file(
        service_name=name,
        user=f"NT SERVICE\\{name}",
        restart_command=f"Restart-Service {name}   (in an administrator PowerShell)",
        sections=provider_env_sections(),
        reader_line=f"# Secrets for the HiroLeague service '{name}': the server reads this file each time it starts.",
        access_line=f"# Only administrators and the service's own account (NT SERVICE\\{name}) can read and change it: a key you "
                    "type in Hiro is saved here.",
    )


def write_secrets_file(path: Path, content: str) -> bool:
    """Create the secrets file unless it exists; True when created. An existing one keeps its values."""
    if path.exists():
        return False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        log.error("❌ Could not write the service's secrets file — HiroServer · service", path=str(path), error=str(exc))
        raise ServiceError(f"Could not write {path}: {exc}") from exc
    return True


def exe_from_config(binary_path: str) -> Path | None:
    """The service's WinSW path, as the service manager has it registered (``sc qc``), quotes and arguments off."""
    text = binary_path.strip()
    if text.startswith('"'):
        text = text[1:].split('"', 1)[0]
    else:
        text = text.split(" ", 1)[0]
    return Path(text) if text else None
