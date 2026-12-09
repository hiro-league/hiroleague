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
``hirocli.linux_service``.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tomllib
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath

from hiro_commons.log import Logger
from hiro_commons.systemd_service import NULL_KEYRING_BACKEND, ServiceError, render_env_file
from hiro_commons.winsw_service import WinswSpec

from .constants import ENV_DATA_DIR, ENV_SECRETS_FILE, ENV_SERVICE_MANAGER
from .domain import core_packages
from .domain.hiro_home import ENV_HIRO_HOME, channels_folder
from .linux_service import SERVICE_DESCRIPTION, provider_env_sections, service_name

log = Logger.get("CLI.SERVICE")

PYTHON_VERSION = "3.12"
DATA_FOLDER = "data"
SERVICE_LOGS_FOLDER = "service-logs"
# Where a checkout keeps the admin's built pages, from its uv workspace's root (admin_svelte/static_server.py).
ADMIN_ASSETS = Path("hirocli/src/hirocli/admin_svelte/static")
# What the admin's pages are built from, from the repo's top folder: one of them newer than the built pages means
# they are stale.
ADMIN_SOURCES = (
    "admin_frontend/src", "admin_frontend/static", "admin_frontend/package.json", "admin_frontend/package-lock.json",
    "admin_frontend/svelte.config.js", "admin_frontend/vite.config.ts", "ui-kit/src", "ui-kit/package.json",
)
# The hiroleague package's folder, from a checkout's top folder or its hiroserver folder.
_PACKAGE_FOLDERS = (Path("."), Path("hiroleague"), Path("hiroserver/hiroleague"))
# uv downloads Python and every package on a first install: minutes on a slow line.
_INSTALL_TIMEOUT_S = 1800
# The releases kept after an install, as an app keeps (services/app_upgrade.py) and Simone's deploy does
KEEP_RELEASES = 3
REMOVING = ".removing-"  # a release renamed to be removed: no longer one any service or person runs


def default_home() -> Path:
    return Path(os.environ.get("ProgramData") or r"C:\ProgramData") / "HiroLeague"


@dataclass(frozen=True)
class Layout:
    """Where one Windows install keeps its parts (the module's docstring)."""

    home: Path
    data_dir: Path

    @property
    def python_dir(self) -> Path:
        return self.home / "python"

    @property
    def releases_dir(self) -> Path:
        return self.home / "releases"

    @property
    def service_dir(self) -> Path:
        return self.home / "service"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / SERVICE_LOGS_FOLDER

    def secrets_file(self, name: str) -> Path:
        return self.home / f"{name}.env"


def layout(home: str | None, data_dir: str | None) -> Layout:
    """The install's folders: the ones named, else the defaults. Both must be absolute."""
    home_path = Path(home).expanduser() if home else default_home()
    data_path = Path(data_dir).expanduser() if data_dir else home_path / DATA_FOLDER
    for label, path in (("--home", home_path), ("--data-dir", data_path)):
        # PureWindowsPath: these are Windows paths, whatever system checks them (the tests run on Linux too).
        if not PureWindowsPath(path).is_absolute():
            raise ServiceError(f"{label} must be a full path, such as D:\\HiroLeague (got '{path}').")
    return Layout(home=home_path, data_dir=data_path)


def installed_package_spec() -> str:
    """What to install for the service when the install names nothing: this same Hiro League.

    Run from a checkout, that is the checkout itself: its version number (0.2.0) also names an older release on PyPI,
    which knows nothing of the service's data folder or secrets file. Installed from the core's packages, it is their
    hiroleague wheel (its version is on no index).
    """
    from importlib.metadata import PackageNotFoundError, version

    from hiro_commons.process import find_workspace_root

    packages = core_packages.installed_from()
    found = core_packages.wheel(packages, "hiroleague") if packages else None
    if found is not None:
        return str(found)
    root = find_workspace_root(Path(__file__))
    if root is not None and (root / "hiroleague" / "pyproject.toml").is_file():
        return str(root / "hiroleague")
    try:
        return f"hiroleague=={version('hiroleague')}"
    except PackageNotFoundError:
        return f"hiroleague=={version('hirocli')}"


def _system_path(bin_dir: Path, channels_bin: Path) -> str:
    # The service gets the machine's environment, not a person's; spelled out (WinSW would expand a %NAME%) with the
    # release's own bin first (it also holds hirogate), then the Hiro home's channels' commands the server starts.
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    parts = [str(bin_dir), str(channels_bin),rf"{root}\System32", root, rf"{root}\System32\Wbem", rf"{root}\System32\WindowsPowerShell\v1.0"]
    return ";".join(parts)


def _package_name(pyproject: Path) -> str | None:
    try:
        return tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {}).get("name")
    except (OSError, tomllib.TOMLDecodeError):
        log.debug("A pyproject.toml can't be read for its name", path=str(pyproject), exc_info=True)
        return None


def checkout_package(source: Path) -> Path:
    """The folder of the hiroleague package in a checkout ``source`` names: the package's own folder, the checkout's
    top folder or its hiroserver folder.

    Fix: ``--from`` with a checkout's top folder, as its help says, failed in uv ("does not appear to be a Python
    project", this PC, Dec 7, 2026): uv takes only a package's own folder.
    """
    for folder in _PACKAGE_FOLDERS:
        candidate = source / folder
        pyproject = candidate / "pyproject.toml"
        if pyproject.is_file() and _package_name(pyproject) == "hiroleague":
            return candidate.resolve()
    raise ServiceError(
        f"{source} isn't a Hiro League checkout: the hiroleague package is in none of it, its hiroleague folder or "
        "its hiroserver\\hiroleague folder. Nothing was changed."
    )


def _newest_change(paths: list[Path]) -> tuple[float, Path] | None:
    newest: tuple[float, Path] | None = None
    for path in paths:
        files = path.rglob("*") if path.is_dir() else [path]
        for file in files:
            if file.is_file() and (newest is None or file.stat().st_mtime > newest[0]):
                newest = (file.stat().st_mtime, file)
    return newest


def _check_admin_pages(root: Path) -> None:
    """The admin's pages are built into the package by npm, not by uv: refuse a checkout whose pages aren't built (a
    service whose admin never opens, seen Nov 25, 2026) or are older than what they're built from. Simone's deploy
    builds them first; so must whoever installs here.

    Fix: stale pages passed without a word (this PC, Dec 7, 2026: pages built Nov 13 went into a 0.3.12 service).
    """
    build = f"npm --prefix {root.parent / 'admin_frontend'} run package:python"
    index = root / ADMIN_ASSETS / "index.html"
    if not index.is_file():
        raise ServiceError(
            f"This checkout's admin pages aren't built, so the service's admin would not open. Build them first: {build}"
        )
    newest = _newest_change([root.parent / name for name in ADMIN_SOURCES])
    if newest is not None and newest[0] > index.stat().st_mtime:
        raise ServiceError(
            f"This checkout's admin pages are older than their sources ({newest[1].relative_to(root.parent)} "
            f"changed after the last build), so the service would show an old admin. Build them first: {build}"
        )


def _checkout_args(uv: str, source: Path, release: Path) -> list[str]:
    """For an install from a checkout, what Simone's deploy does too (deploy/deploy.sh):

    - rebuild every package of the checkout's workspace: uv keeps a build of a local package by its version and
      pyproject.toml alone, so a changed checkout whose version didn't change would install the old code;
    - pin the rest to the checkout's uv.lock, the versions its checks tested.
    """
    root = next((p for p in (source, *source.parents) if (p / "uv.lock").is_file()), None)
    if root is None:
        return ["--refresh"]
    _check_admin_pages(root)
    names = {
        name
        for pyproject in root.glob("**/pyproject.toml")
        if not {".venv", "node_modules"} & set(pyproject.relative_to(root).parts)
        and (name := _package_name(pyproject))
    }
    out: list[str] = []
    for name in sorted(names):
        out += ["--refresh-package", name]
    package = _package_name(source / "pyproject.toml")
    if package:
        constraints = release / "constraints.txt"
        release.mkdir(parents=True, exist_ok=True)
        export = subprocess.run(  # noqa: S603 — uv by its full path, fixed arguments
            [uv, "export", "--frozen", "--no-emit-workspace", "--no-dev", "--no-hashes", "--package", package,
             "-o", str(constraints)],
            cwd=root, capture_output=True, text=True, timeout=300, check=False,
        )
        if export.returncode != 0:
            raise ServiceError(f"Could not read {root / 'uv.lock'} to pin the install; nothing was changed.")
        out += ["--constraints", str(constraints)]
    return out


def python_home_of(release: Path) -> Path | None:
    """The Python a release's tool environment runs on (``home`` in its ``pyvenv.cfg``)."""
    for cfg in sorted(release.glob("tools/*/pyvenv.cfg")):
        try:
            for line in cfg.read_text(encoding="utf-8").splitlines():
                key, sep, value = line.partition("=")
                if sep and key.strip() == "home":
                    return Path(value.strip())
        except OSError:
            log.debug("A pyvenv.cfg can't be read", path=str(cfg), exc_info=True)
    return None


def _is_within(path: Path, folder: Path) -> bool:
    child, parent = PureWindowsPath(path), PureWindowsPath(folder)
    return child == parent or parent in child.parents


def install_release(lay: Layout, source: str) -> Path:
    """Install Hiro League (``source``: a package spec or a checkout's path) into a new release folder; return its
    ``hiro.exe``. A failed install leaves nothing behind."""
    uv = shutil.which("uv")
    if uv is None:
        raise ServiceError("uv is needed to install Hiro League for the service, and it is not on PATH.")
    release = lay.releases_dir / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    env = {
        **os.environ,
        "UV_TOOL_DIR": str(release / "tools"),
        "UV_TOOL_BIN_DIR": str(release / "bin"),
        "UV_PYTHON_INSTALL_DIR": str(lay.python_dir),
        # Copies, never hard links: Windows keeps one set of permissions per file, shared by every link. The person's
        # uv cache's are ones the service's account can't read (a clean laptop, Nov 26, 2026: "DLL load failed while
        # importing _pydantic_core: Access is denied" at every start); and once the Hiro home's were set on the links,
        # the person could no longer replace those files in their own environments (`uv sync`: "Access is denied",
        # this PC, Nov 27, 2026, with protobuf). The app install does the same.
        "UV_LINK_MODE": "copy",
    }
    log.info("Installing Hiro League for the service", source=source, release=str(release))
    try:
        # --managed-python: uv's own Python, in the Hiro home. Without it uv takes a Python already on this PC, which
        # sits in a person's profile the service's account can't read (seen Nov 25, 2026: every start exited 103).
        args = [uv, "tool", "install", "--python", PYTHON_VERSION, "--managed-python"]
        if Path(source).is_dir():
            source = str(checkout_package(Path(source)))
            args += _checkout_args(uv, Path(source), release)
        elif (packages := core_packages.folder_of_wheel(Path(source))) is not None:
            args += core_packages.install_args(packages)
        # Its output goes to this terminal: a first install takes minutes, and the person watches it.
        result = subprocess.run(  # noqa: S603 — uv by its full path, fixed arguments
            [*args, source], env=env, timeout=_INSTALL_TIMEOUT_S, check=False,
        )
        exe = release / "bin" / "hiro.exe"
        if result.returncode != 0 or not exe.is_file():
            raise ServiceError(
                f"Installing Hiro League ({source}) for the service failed (uv exit code {result.returncode}); "
                "nothing was changed."
            )
        check = subprocess.run([str(exe), "--help"], capture_output=True, timeout=300, check=False)  # noqa: S603
        if check.returncode != 0:
            raise ServiceError(f"The new install's hiro.exe does not run ({exe}); nothing was changed.")
        # The check above runs as the person installing, who can read their own profile: prove the Python is one
        # the service's account can read too.
        python_home = python_home_of(release)
        if python_home is None or not _is_within(python_home, lay.home):
            raise ServiceError(
                f"The new install's Python is {python_home or 'unknown'}, outside {lay.home}: the service's account "
                "could not start it. Nothing was changed."
            )
    except (ServiceError, OSError, subprocess.TimeoutExpired) as exc:
        shutil.rmtree(release, ignore_errors=True)  # only the folder this install made
        if isinstance(exc, ServiceError):
            raise
        raise ServiceError(f"Installing Hiro League for the service failed: {exc}") from exc
    return exe


def releases_in_use(lay: Layout) -> set[str]:
    """The releases a service's WinSW configuration runs: every workspace's service shares the home's releases."""
    used: set[str] = set()
    for config in sorted(lay.service_dir.glob("*.xml")) if lay.service_dir.is_dir() else []:
        try:
            program = ET.parse(config).getroot().findtext("executable") or ""  # noqa: S314 — our own file
        except (OSError, ET.ParseError):
            # A configuration that can't be read may name any release: keep them all this time
            log.warning("⚠️ A service's configuration can't be read: no old release removed", path=str(config))
            return {p.name for p in lay.releases_dir.iterdir() if p.is_dir()}
        path, releases = PureWindowsPath(program), PureWindowsPath(lay.releases_dir)
        if releases in path.parents:
            used.add(path.relative_to(releases).parts[0])
    return used


def prune_releases(lay: Layout, current: Path, newest: int = KEEP_RELEASES) -> list[str]:
    """Delete the releases beyond the newest ``newest``, never ``current`` or one a service runs; return their names.

    A fix: every install made a new ``releases\\<time>`` and nothing removed the old ones (each holds a whole Python
    environment). A release with a file in use (a `hiro` still running from it) is kept, with a log line, and goes at
    a later install."""
    if not lay.releases_dir.is_dir():
        return []
    keep = releases_in_use(lay) | {current.name}
    names = sorted((p.name for p in lay.releases_dir.iterdir()
                    if p.is_dir() and not p.name.startswith(REMOVING)), reverse=True)  # <time>: newest first
    for left in sorted(lay.releases_dir.glob(f"{REMOVING}*")):  # one a past install renamed but couldn't finish
        _remove_renamed(left)
    gone: list[str] = []
    for name in names[newest:]:
        if name in keep:
            continue
        # Renamed first: Windows refuses the rename while a file in it is open, so a release in use stays whole. A
        # fix: rmtree deleted what it could and left a release in use half gone.
        renamed = lay.releases_dir / f"{REMOVING}{name}"
        try:
            (lay.releases_dir / name).rename(renamed)
        except OSError as exc:
            log.warning(f"⚠️ An old release is kept: a file in it is in use — {name}", error=str(exc))
            continue
        _remove_renamed(renamed)
        gone.append(name)
    if gone:
        log.info(f"🧹 Old releases removed — {', '.join(gone)}", kept=newest)
    return gone


def _remove_renamed(folder: Path) -> None:
    """A renamed release, deleted; what can't go yet is said, and the next install tries again."""
    failed: list[str] = []
    shutil.rmtree(folder, onexc=lambda _fn, path, _exc, failed=failed: failed.append(path))
    if failed:
        log.warning(f"⚠️ An old release couldn't be removed whole: the next install tries again — {folder.name}",
                    path=failed[0], files=len(failed))


def copy_uv_into(home: Path) -> None:
    """A service core has no PATH of the person's, yet installs an app's release and a channel's program with uv: the
    Hiro home keeps its own copy (``<home>/bin/uv.exe``), taken from this person's uv once. Run as an administrator
    (the home admits no one else's writes)."""
    target = home / "bin" / "uv.exe"
    if target.is_file():
        return
    found = shutil.which("uv")
    if not found:
        raise ServiceError("uv isn't on this PATH: install uv (https://docs.astral.sh/uv/), then run this again.")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(found, target)
    log.info("The Hiro home has its own uv now — HiroServer · service", path=str(target))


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
        access_line=f"# Only administrators and the service's own account (NT SERVICE\\{name}) can read it. Keep it that way.",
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
