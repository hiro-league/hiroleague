"""A service's release install, on every system: Hiro League installed with uv into a new folder of the Hiro home,
which the service runs, the newest ones kept (the design's phase 13: the administrator's, never the core's account's).

    <home>/python/            the Python uv installs (UV_PYTHON_INSTALL_DIR)
    <home>/releases/<time>/   one install of Hiro League (its tools and its bin/hiro)
    <home>/current            Linux and the Mac: the release the service runs (a link; Windows names it in WinSW's file)
    <home>/bin/uv             the home's own uv, for the core's installs of apps and channels
    <data>/                   the core's data: the workspace registry and workspaces (HIRO_DATA_DIR), <home>/data

Windows' service install made it first (windows_service); the Linux and Mac installs use it the same way.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tomllib
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath

from hiro_commons.log import Logger
from hiro_commons.systemd_service import ServiceError, is_root

from .domain import core_packages
from .person_files import give_back_uv_cache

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


@dataclass(frozen=True)
class Layout:
    """Where one service install keeps its parts (the module's docstring), on its system (``sys.platform``'s names:
    the tests build another system's layout)."""

    home: Path
    data_dir: Path
    system: str = sys.platform

    @property
    def windows(self) -> bool:
        return self.system == "win32"

    def program(self, name: str) -> str:
        """A program's file name on this layout's system: ``hiro.exe`` on Windows, ``hiro`` elsewhere."""
        return f"{name}.exe" if self.windows else name

    @property
    def current(self) -> Path:
        """Linux and the Mac: the link to the release the service runs (Windows names its release in WinSW's file)."""
        return self.home / "current"

    @property
    def next(self) -> Path:
        """Linux: the link to the release a server deploy is about to start (deploy/hiro-db-snapshot's trial)."""
        return self.home / "next"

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


def _pure(system: str) -> type[PurePath]:
    """The path flavour of ``system``'s paths, whatever system reads them (the tests run on each)."""
    return PureWindowsPath if system == "win32" else PurePosixPath


def _is_within(path: Path, folder: Path, system: str = "win32") -> bool:
    pure = _pure(system)
    child, parent = pure(path), pure(folder)
    return child == parent or parent in child.parents


def find_uv(home: Path, system: str = sys.platform) -> str | None:
    """The uv to install with: the one on PATH, else the Hiro home's own copy, else (Linux and the Mac, run through
    sudo, whose PATH leaves out a person's folders) the one in the installing person's own folders, where uv's
    installer puts it. A fix (Ground B, phase 13): `sudo hiro service install` found no uv on the Mac and Linux."""
    found = shutil.which("uv")
    if found:
        return found
    candidates = [home / "bin" / ("uv.exe" if system == "win32" else "uv")]
    person = os.environ.get("SUDO_USER", "")
    if system != "win32" and person and person != "root":
        try:
            import pwd

            own = Path(pwd.getpwnam(person).pw_dir)
        except (ImportError, KeyError):
            own = None
        if own is not None:
            candidates += [own / ".local" / "bin" / "uv", own / ".cargo" / "bin" / "uv"]
    return next((str(c) for c in candidates if c.is_file()), None)


def install_release(lay: Layout, source: str, release_id: str | None = None) -> Path:
    """Install Hiro League (``source``: a package spec or a checkout's path) into a new release folder (``release_id``,
    else the time); return its ``hiro`` program. A failed install leaves nothing behind. On Linux and the Mac it runs as
    root and the release is root's (the design's phase 13: the core's account reads the program it runs, never
    changes it); ``switch_current`` then points the service at it."""
    uv = find_uv(lay.home, lay.system)
    if uv is None:
        raise ServiceError("uv is needed to install Hiro League for the service, and it is not on PATH.")
    release = lay.releases_dir / (release_id or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"))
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
        if lay.system.startswith("linux"):
            # The processor-only torch, as the documented install and Simone's deploy: PyPI's Linux torch brings
            # NVIDIA's ~2 GB, which the local reranker doesn't need
            args += ["--torch-backend", "cpu"]
        if Path(source).is_dir():
            source = str(checkout_package(Path(source)))
            args += _checkout_args(uv, Path(source), release)
        elif (packages := core_packages.folder_of_wheel(Path(source))) is not None:
            if not lay.windows:
                packages, source = _packages_in_release(packages, Path(source), release, lay.system)
            args += core_packages.install_args(packages)
        # Its output goes to this terminal: a first install takes minutes, and the person watches it.
        with _readable_by_all(lay.system):
            result = subprocess.run(  # noqa: S603 — uv by its full path, fixed arguments
                [*args, source], env=env, timeout=_INSTALL_TIMEOUT_S, check=False,
            )
        exe = release / "bin" / lay.program("hiro")
        if result.returncode != 0 or not exe.is_file():
            raise ServiceError(
                f"Installing Hiro League ({source}) for the service failed (uv exit code {result.returncode}); "
                "nothing was changed."
            )
        check = subprocess.run([str(exe), "--help"], capture_output=True, timeout=300, check=False)  # noqa: S603
        if check.returncode != 0:
            raise ServiceError(f"The new install's {exe.name} does not run ({exe}); nothing was changed.")
        # The check above runs as the person installing, who can read their own profile: prove the Python is one
        # the service's account can read too.
        python_home = python_home_of(release)
        if python_home is None or not _python_readable(python_home, lay):
            raise ServiceError(
                f"The new install's Python is {python_home or 'unknown'}, outside {lay.home}: the service's account "
                "could not start it. Nothing was changed."
            )
    except (ServiceError, OSError, subprocess.TimeoutExpired) as exc:
        shutil.rmtree(release, ignore_errors=True)  # only the folder this install made
        if isinstance(exc, ServiceError):
            raise
        raise ServiceError(f"Installing Hiro League for the service failed: {exc}") from exc
    finally:
        _leave_uv_cache()
    return exe


def _leave_uv_cache() -> None:
    """A fix: on the Mac root's uv left folders of root's in the person's uv cache (person_files), which their own uv
    could then neither write in nor clean."""
    if not is_root():
        return
    try:
        give_back_uv_cache()
    except OSError as exc:  # the install's own outcome stands
        log.warning("⚠️ Your uv cache couldn't be checked for root's files — HiroServer · service", error=str(exc))


def _packages_in_release(packages: Path, wheel: Path, release: Path, system: str) -> tuple[Path, str]:
    """Linux and the Mac: the core's packages copied into the release (root's, readable by all), and the wheel to
    install from there. The release records where it came from, and the core installs a channel of the same release
    from that folder (core_packages.installed_from), as its own account. A fix (Ground B, phase 13): the folder was the
    installing person's, which the core's account can't read, so WhatsApp's install failed ("Permission denied: ...
    /VERSION"). Simone's deploy does the same (deploy/hiro-release)."""
    copied = release / "packages"
    with _readable_by_all(system):
        shutil.copytree(packages, copied, symlinks=False)
    return copied, str(copied / wheel.name)


def _python_readable(python_home: Path, lay: Layout) -> bool:
    """Whether the service's account can read the release's Python: in the Hiro home, or (Linux and the Mac) a system
    Python outside every person's own folders (Simone's releases run on /usr/bin's)."""
    if _is_within(python_home, lay.home, lay.system):
        return True
    if lay.windows:
        return False
    return not any(_is_within(python_home, Path(p), lay.system) for p in ("/home", "/Users", "/root"))


class _readable_by_all:  # noqa: N801 — a context manager read as a phrase
    """Linux and the Mac: files made inside are readable by all and writable by their owner alone (umask 022), whatever
    the administrator's own umask (Ubuntu's 002 made the releases group-writable once, Simone, Dec 5, 2026)."""

    def __init__(self, system: str) -> None:
        self.system = system
        self.before: int | None = None

    def __enter__(self) -> None:
        if self.system != "win32" and os.name == "posix":
            self.before = os.umask(0o022)

    def __exit__(self, *_: object) -> None:
        if self.before is not None:
            os.umask(self.before)


def switch_current(lay: Layout, release: Path) -> None:
    """Linux and the Mac: point ``current`` at ``release``, at once (a new link renamed over the old one), as the
    server deploy does."""
    new = lay.home / "current.new"
    new.unlink(missing_ok=True)
    os.symlink(release, new)
    os.replace(new, lay.current)


def _link_target(link: Path) -> str | None:
    try:
        return Path(os.readlink(link)).name
    except OSError:
        return None


def releases_in_use(lay: Layout) -> set[str]:
    """The releases a service runs: on Windows those its WinSW configurations name (every workspace's service shares
    the home's releases); on Linux and the Mac those ``current`` and ``next`` link to."""
    if not lay.windows:
        return {name for name in (_link_target(lay.current), _link_target(lay.next)) if name}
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


def copy_uv_into(home: Path, system: str = sys.platform) -> None:
    """A service core has no PATH of the person's, yet installs an app's release and a channel's program with uv: the
    Hiro home keeps its own copy (``<home>/bin/uv``, ``uv.exe`` on Windows), taken from this person's uv once, readable
    by all. Run as an administrator (the home admits no one else's writes)."""
    target = home / "bin" / ("uv.exe" if system == "win32" else "uv")
    if target.is_file():
        return
    found = find_uv(home, system)
    if not found:
        raise ServiceError("uv isn't on this PATH: install uv (https://docs.astral.sh/uv/), then run this again.")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(found, target)
    if system != "win32":
        target.chmod(0o755)
    log.info("The Hiro home has its own uv now — HiroServer · service", path=str(target))
