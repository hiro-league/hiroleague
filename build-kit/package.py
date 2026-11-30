"""Build a package of Hiro League: an app's wheel, which the core installs (`hiro extension install <wheel>`), or the
core's own packages, which the deploy and the fresh-install test install. Every wheel is named by its release, as the
version rule works it out (work/version_rule.py), so two builds of different code never share a wheel's name.

    python build-kit/package.py <app folder> [--out <folder>] [--ui-built]
    python build-kit/package.py --core [--rev <commit>] [--admin-pages <folder>] [--out <folder>]

Run with the core's Python (`uv run --project hiroserver python build-kit/package.py ...`): it needs the SDK's
manifest model.

**An app.** The app folder holds `backend/` (pyproject.toml, uv.lock, src/<module>) and `frontend/` (a SvelteKit app
built to `frontend/build`, or just that folder). It writes into `--out` the app's wheel and, beside it, the wheels of
its libraries that aren't on PyPI (the kits):

    <module>-<version>-py3-none-any.whl     the app: its code, its built UI (<module>/static) and two files beside them
        <module>/hiro-extension.toml        its manifest, written from the app's declaration (hiro_channel_sdk.manifest)
        <module>/hiro-constraints.txt       every version its uv.lock pins (name==version), the kits' included
        <module>/hiro-changelog.md          its CHANGELOG.md, when it has one: an upgrade's What's new
    hiro_extension_kit-<release>-....whl    each kit's wheel, stamped with the Hiro League release it is built from

The manifest's fields come from the app itself: its key, port, title, address and asks from its `Extension(...)` and
`setup(...)` (read in its own environment; the asks as the kit declares them to the core, `asks_for()`), its version
from pyproject.toml (the declaration must say the same; a deploy stamps it with the app's version first), its build
from that version, its command from its one console script, its predeploy when it has `<module>/predeploy.py`. Its
`built_with` is the Hiro League release of the core checkout its kits come from, and the core it needs is that release
or newer (the kits, the SDK and the core share one number).

**The core** (`--core`): the core repo's packages at a commit (`git archive`: nothing uncommitted), every one stamped
with that commit's release and pinned on the others at it, built into `--out`:

    hiroleague-<release>-py3-none-any.whl   the package to install (`uv tool install <it> --find-links <out>`), and
    hirocli-, hirogate-, hiro_*-....whl      the core's other packages, the channels' and the kits' wheels beside it
    hiro-constraints.txt                    every version the core's uv.lock pins, and its own packages at the release
    hiro-release.txt                        its own packages at the release alone, for a channel's own tool
    VERSION                                 the release they carry (0.3.14+b87, or a dev build's version)

The admin pages are built into hirocli's wheel from that commit (npm), or taken from `--admin-pages` (built already).
The repo's CHANGELOG.md goes into hirocli's wheel as `hirocli/changelog.md`: the core's What's new after an upgrade.

Nothing here changes the app's folder or the core's checkout: everything is built from a copy.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from io import BytesIO
from pathlib import Path

from hiro_channel_sdk.manifest import KIND_APP, MANIFEST_FILE, Manifest, render_manifest
from hiro_commons.versions import HANDED, parse

sys.path.insert(0, str(Path(__file__).resolve().parent / "work"))
import version_rule  # noqa: E402  (build-kit/work: the one version rule)

CONSTRAINTS_FILE = "hiro-constraints.txt"  # the core's domain/packages.py reads it by this name
CHANGELOG_FILE = "hiro-changelog.md"  # the same; an upgrade's What's new (Onboarding, phase 6)
CORE_CHANGELOG = "hiroserver/hirocli/src/hirocli/changelog.md"  # the core's domain/whats_new.py reads it
VERSION_FILE = "VERSION"  # beside the core's packages: the release they carry
RELEASE_FILE = "hiro-release.txt"  # beside them: the core's own packages at that release, and nothing else
# Where the admin pages go inside the core's tree: hirocli's wheel takes them (its pyproject's artifacts)
ADMIN_PAGES = Path("hiroserver/hirocli/src/hirocli/admin_svelte/static")
# What a copy of a package's folder leaves out
_NOT_COPIED = shutil.ignore_patterns(".venv", "data", "__pycache__", ".pytest_cache", "tests", ".ruff_cache", "dist")

KIT = "hiro-extension-kit"
HEALTH = "/api/health"

# What the app's own environment prints about it: run there, since its declaration imports the app's package
_DECLARATION = """
import json, sys
import importlib
module = importlib.import_module(sys.argv[1])
from hiro_extension_kit import identity
from hiro_extension_kit.extension import ext
from hiro_extension_kit.hiroleague import asks_for
e = ext()
asks = asks_for()
print(json.dumps({"key": e.name, "port": e.port, "version": e.version, "title": identity.app().title,
                  "site": e.site_default or "",
                  "asks": None if asks is None else [a.model_dump(exclude_none=True) for a in asks]}))
"""


class PackageError(Exception):
    """Why the package can't be built, in words for people."""


def _run(args: list[str], cwd: Path, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", check=False)
    if done.returncode != 0:
        raise PackageError(f"{' '.join(args[:3])} failed in {cwd}:\n{done.stderr.strip() or done.stdout.strip()}")
    return done.stdout


def _project(backend: Path) -> tuple[dict, str]:
    """The backend's pyproject.toml and its Python module's name."""
    pyproject = tomllib.loads((backend / "pyproject.toml").read_text(encoding="utf-8"))
    project = pyproject.get("project", {})
    module = pyproject.get("tool", {}).get("uv", {}).get("build-backend", {}).get("module-name") \
        or project["name"].replace("-", "_")
    return project, module


def local_packages(lock_text: str) -> dict[str, str]:
    """The packages the app's uv.lock takes from local folders (the kits), by name → their path from the backend;
    the app itself (``editable = "."``) is left out."""
    found: dict[str, str] = {}
    for package in tomllib.loads(lock_text).get("package", []):
        source = package.get("source", {})
        path = source.get("editable") or source.get("directory") or source.get("path")
        if path and path != ".":
            found[package["name"]] = path
    return found


def core_floor(built_with: str) -> str:
    """The core versions an app built with this Hiro League release works with: that release or newer, read by its three
    numbers (a dev build counts as the patch it leads to): 0.3.14+b87 → >=0.3.14."""
    version = parse(built_with)
    if version.numbers == (0, 0, 0):
        raise PackageError(f"The kits' release {built_with!r} isn't major.minor.patch.")
    return f">={version.release}"


def command_of(project: dict) -> str:
    """The app's one console script: the program its service runs."""
    scripts = project.get("scripts", {})
    if len(scripts) != 1:
        raise PackageError(
            "The app needs exactly one console script in [project.scripts], the program its service runs "
            f"(it has {len(scripts)})."
        )
    return next(iter(scripts))


def _build_ui(frontend: Path, ui_built: bool) -> Path:
    built = frontend / "build"
    if (frontend / "package.json").is_file() and not ui_built:
        npm = shutil.which("npm")
        if npm is None:
            raise PackageError("npm isn't on the PATH: the app's UI can't be built (or pass --ui-built).")
        _run([npm, "ci"], frontend)
        _run([npm, "run", "build"], frontend)
    if not (built / "index.html").is_file() and not (built / "200.html").is_file():
        raise PackageError(f"The app's UI isn't built: {built} has no index.html.")
    return built


def constraints(lock_text: str, exported: str, built_with: str) -> str:
    """Every version the app's lock pins, one ``name==version`` a line: PyPI's as ``uv export`` gives them (markers
    kept), then the local packages' (the kits) at the release their wheels are stamped with, which the export leaves
    out. The app itself isn't in it."""
    lines = [line for line in exported.splitlines() if line.strip() and not line.lstrip().startswith(("#", "-"))]
    lines += [f"{name}=={built_with}" for name in sorted(local_packages(lock_text))]
    return "\n".join(lines) + "\n"


def kits_release(backend: Path, local: dict[str, str]) -> version_rule.Version:
    """The Hiro League release of the core checkout the app's kits come from (its uncommitted edits make it a dev
    build, so the wheels say so)."""
    kit = (backend / local[KIT]).resolve()
    top = Path(_run(["git", "rev-parse", "--show-toplevel"], kit).strip())
    try:
        return version_rule.of(top, version_rule.CORE)
    except version_rule.VersionError as exc:
        raise PackageError(f"The kits' release can't be told: {exc}") from exc


def stamp_tree(folder: Path, version: str) -> None:
    """Every package's pyproject.toml in ``folder`` (and one level below: the channels) stamped with ``version``."""
    for pyproject in [*folder.glob("*/pyproject.toml"), *folder.glob("*/*/pyproject.toml")]:
        text = pyproject.read_text(encoding="utf-8")
        if re.search(r"(?m)^\[project\]", text):
            pyproject.write_text(version_rule.stamp(text, version), encoding="utf-8", newline="")


def _stage_backend(backend: Path, module: str, ui: Path, stage: Path) -> Path:
    """A copy of the backend with the UI inside the module (<module>/static), its local sources made absolute so the
    copy builds from anywhere."""
    copy = stage / "backend"
    shutil.copytree(backend, copy, ignore=_NOT_COPIED)
    static = copy / "src" / module / "static"
    if static.exists():
        shutil.rmtree(static)
    shutil.copytree(ui, static)
    text = (copy / "pyproject.toml").read_text(encoding="utf-8")

    def absolute(match: re.Match[str]) -> str:
        return f'{match[1]}"{(backend / match[2]).resolve().as_posix()}"'

    (copy / "pyproject.toml").write_text(re.sub(r'(path\s*=\s*)"([^"]+)"', absolute, text), encoding="utf-8")
    return copy


def _declaration(backend: Path, module: str, data: Path) -> dict:
    # Never the versions handed to this process (a server `hiro-work up` started): the app says its own
    env = {**{k: v for k, v in os.environ.items() if k not in HANDED}, "DATA_DIR": str(data)}
    out = _run(["uv", "run", "--frozen", "--no-dev", "python", "-c", _DECLARATION, module], backend, env)
    return json.loads(out.strip().splitlines()[-1])


def build(app: Path, out: Path, *, ui_built: bool = False) -> Path:
    """Build the app's wheel and its kits' wheels into ``out``; returns the app's wheel. Raises PackageError with
    words."""
    backend = app / "backend"
    if not (backend / "pyproject.toml").is_file() or not (backend / "uv.lock").is_file():
        raise PackageError(f"{backend} needs pyproject.toml and uv.lock.")
    project, module = _project(backend)
    lock_text = (backend / "uv.lock").read_text(encoding="utf-8")
    local = local_packages(lock_text)
    if KIT not in local:
        raise PackageError(f"The app doesn't take {KIT} from a local folder: is it an app on the kit?")
    built_with = kits_release(backend, local)

    with tempfile.TemporaryDirectory(prefix="hiro-package-") as tmp:
        stage = Path(tmp)
        declared = _declaration(backend, module, stage / "data")
        if declared["version"] != project["version"]:
            raise PackageError(
                f"The app declares version {declared['version']} to the core but pyproject.toml says "
                f"{project['version']}."
            )
        if declared["asks"] is None:
            # The person installing it approves what it asks before anything is made: an app that says nothing
            # would be installed with its asks unknown, and every one would wait on the Extensions page
            raise PackageError(
                "The app doesn't say what it asks to do on its own: set Extension(asks=...) (asks=() for nothing)."
            )
        manifest = Manifest(
            key=declared["key"], kind=KIND_APP, title=declared["title"], version=project["version"],
            core=core_floor(built_with.carried), build=parse(project["version"]).build or 0,
            built_with=built_with.carried, command=command_of(project), port=declared["port"],
            predeploy=f"python -m {module}.predeploy" if (backend / "src" / module / "predeploy.py").is_file() else "",
            health=HEALTH, site=declared["site"], asks=tuple(declared["asks"]),
        )
        ui = _build_ui(app / "frontend", ui_built)
        copy = _stage_backend(backend, module, ui, stage)
        exported = _run(
            ["uv", "export", "--frozen", "--no-dev", "--no-emit-project", "--no-emit-local", "--no-hashes",
             "--format", "requirements.txt", "--no-header"],
            backend,
        )
        (copy / "src" / module / MANIFEST_FILE).write_text(render_manifest(manifest), encoding="utf-8")
        (copy / "src" / module / CONSTRAINTS_FILE).write_text(constraints(lock_text, exported, built_with.carried),
                                                             encoding="utf-8")
        if (app / "CHANGELOG.md").is_file():
            shutil.copy2(app / "CHANGELOG.md", copy / "src" / module / CHANGELOG_FILE)
        built = stage / "wheels"
        _run(["uv", "build", "--wheel", "--out-dir", str(built)], copy)
        wheel = next(built.glob("*.whl"))
        # Each kit from a copy stamped with its release: its wheel's name says which code it holds (the same name
        # with other code inside was the stale-kit trap). Alone outside the core's workspace, so no sources.
        kits = stage / "kits"
        for name, path in local.items():
            shutil.copytree((backend / path).resolve(), kits / name, ignore=_NOT_COPIED)
        stamp_tree(kits, built_with.carried)
        for name in local:
            _run(["uv", "build", "--wheel", "--no-sources", "--out-dir", str(built), str(kits / name)], kits)
        out.mkdir(parents=True, exist_ok=True)
        for path in built.glob("*.whl"):
            shutil.copy2(path, out / path.name)
    return out / wheel.name


def _build_admin(tree: Path) -> None:
    """The admin pages built inside the core's tree (its UI kit's packages first: the admin reads the kit's source)."""
    npm = shutil.which("npm")
    if npm is None:
        raise PackageError("npm isn't on the PATH: the admin pages can't be built (or pass --admin-pages).")
    for folder in ("ui-kit", "admin_frontend"):
        _run([npm, "ci", "--no-audit", "--no-fund"], tree / folder)
    _run([npm, "run", "package:python"], tree / "admin_frontend")
    if not (tree / ADMIN_PAGES / "index.html").is_file():
        raise PackageError(f"The admin pages weren't built: {tree / ADMIN_PAGES} has no index.html.")


# Where the core's packages carry ``kits``, the release in which the kits last changed (hiro_commons.versions reads it
# when no HIRO_KITS is handed): a module the build copy alone holds, so the checkout never carries a release's value
KITS_MODULE = "hiro-commons/src/hiro_commons/_kits.py"


def stamp_kits(server: Path, kits: str | None) -> None:
    """Write ``kits`` into a build copy of hiroserver/ (none: no release yet, nothing written)."""
    if kits:
        text = ('"""Stamped by the core\'s build (build-kit/package.py): the Hiro League release in which the kits last '
                f'changed."""\n\nKITS = "{kits}"\n')
        (server / KITS_MODULE).write_text(text, encoding="utf-8", newline="\n")


def build_core(repo: Path, out: Path, *, rev: str = "HEAD", admin_pages: Path | None = None) -> Path:
    """The core's packages at ``rev`` into ``out``, stamped with its release; returns the hiroleague wheel. Raises
    PackageError with words."""
    try:
        release = version_rule.of(repo, version_rule.CORE, rev, edits=False)
    except version_rule.VersionError as exc:
        raise PackageError(f"The core's release can't be told: {exc}") from exc
    archive = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", rev], capture_output=True, check=False)
    if archive.returncode != 0:
        raise PackageError(f"git archive {rev} failed: {archive.stderr.decode(errors='replace').strip()}")
    with tempfile.TemporaryDirectory(prefix="hiro-core-", ignore_cleanup_errors=True) as tmp:
        tree = Path(tmp) / "hiroleague"
        with tarfile.open(fileobj=BytesIO(archive.stdout)) as tar:
            tar.extractall(tree, filter="data")
        if admin_pages is not None:
            if not (admin_pages / "index.html").is_file():
                raise PackageError(f"{admin_pages} has no index.html: build the admin pages first.")
            shutil.copytree(admin_pages, tree / ADMIN_PAGES, dirs_exist_ok=True)
        else:
            _build_admin(tree)
        if (tree / "CHANGELOG.md").is_file():
            shutil.copy2(tree / "CHANGELOG.md", tree / CORE_CHANGELOG)
        server = tree / "hiroserver"
        exported = _run(["uv", "export", "--frozen", "--no-emit-workspace", "--no-dev", "--no-hashes", "--package",
                         "hiroleague", "--format", "requirements.txt", "--no-header"], server)
        stamp_tree(server, release.carried)
        stamp_kits(server, version_rule.kits_of(repo, rev))
        built = Path(tmp) / "wheels"
        _run(["uv", "build", "--all-packages", "--wheel", "--out-dir", str(built)], server)
        out.mkdir(parents=True, exist_ok=True)
        own = sorted(path.name.split("-")[0].replace("_", "-") for path in built.glob("*.whl"))
        for path in built.glob("*.whl"):
            shutil.copy2(path, out / path.name)
    # A pin names a version, never its build (torch==2.12.0+cpu → 2.12.0): the build is the installer's
    # (uv's --torch-backend), so a GPU one isn't refused by the lock's processor-only build
    pins = [re.sub(r"^([^ ;=]+==[^ ;+]+)\+[A-Za-z0-9.]+", r"\1", line) for line in exported.splitlines()
            if line.strip() and not line.lstrip().startswith(("#", "-"))]
    # The core's own packages at this release: uv takes a dev build's version (a pre-release to it) only where a
    # requirement or a constraint names it, never through one package's pin on another
    mine = [f"{name}=={release.carried}" for name in own]
    (out / CONSTRAINTS_FILE).write_text("\n".join(pins + mine) + "\n", encoding="utf-8", newline="\n")
    # A channel installs with these alone: its own tool may need other versions than the core's lock (WhatsApp's
    # neonize needs a newer protobuf than the core's)
    (out / RELEASE_FILE).write_text("\n".join(mine) + "\n", encoding="utf-8", newline="\n")
    (out / VERSION_FILE).write_text(release.carried + "\n", encoding="utf-8", newline="\n")
    wheel = next(out.glob(f"hiroleague-{release.carried}-*.whl"), None)
    if wheel is None:
        raise PackageError(f"No hiroleague wheel of {release.carried} was built in {out}.")
    return wheel


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Build an app's wheel (and its kits' wheels), or the core's packages.")
    parser.add_argument("app", type=Path, nargs="?", help="the app's folder (backend/ and frontend/)")
    parser.add_argument("--core", action="store_true", help="the core's packages, from this core repo")
    parser.add_argument("--rev", default="HEAD", help="--core: the commit to build (default: HEAD)")
    parser.add_argument("--admin-pages", type=Path, help="--core: the admin pages, built already")
    parser.add_argument("--out", type=Path, default=Path("dist"), help="where the wheels go (default: dist)")
    parser.add_argument("--ui-built", action="store_true", help="use frontend/build as it is, without npm")
    args = parser.parse_args(argv)
    if args.core == (args.app is not None):
        parser.error("name an app's folder, or --core")
    try:
        if args.core:
            package = build_core(Path(__file__).resolve().parent.parent, args.out.resolve(), rev=args.rev,
                                 admin_pages=args.admin_pages.resolve() if args.admin_pages else None)
        else:
            package = build(args.app.resolve(), args.out.resolve(), ui_built=args.ui_built)
    except PackageError as exc:
        print(f"Can't build the package: {exc}", file=sys.stderr)
        return 1
    print(package)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
