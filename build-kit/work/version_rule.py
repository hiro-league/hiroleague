r"""The version rule: a piece's version and build, worked out from its repo (the Versioning design, §8).

    python build-kit/work/version_rule.py [repo] [--piece core|app|device] [--rev REV] [--git-dir DIR] [--release]
                                          [--flutter | --kits | --new-line X.Y]

Every build reads the same rule, so any checkout works out the same numbers for the same commit:

- **The line** (major.minor) is written in the piece's version file and moves only when Michel says.
- **The patch** comes from the repo's release tags on that line: the next one after the highest (with no gap, that is
  how many the line has); **the build** counts every release tag of the piece, plus one for the next.
- **A release** is a commit that carries the piece's tag: ``0.3.14+b87``, said ``0.3.14 · build 87``.
- **A dev build** is any other commit, or a checkout with uncommitted edits: the next patch, then how many commits
  since the last tag and the commit, ``0.3.15.dev4+g1a2b3c4d5``, and ``.dirty`` with edits. It has no build.

The pieces: the core repo is **Hiro League** (the core, the SDK, commons, the channels, both kits: tags ``v0.3.14``),
but for **the device app** in ``device_apps`` (tags ``device/v0.1.0``); every app repo is its own piece (``v0.1.7``).
- **Where the kits last changed** (``--kits``): the Hiro League release whose changes touched what apps are built with
  (the SDK, commons, both kits, the build kit): an app built with an older release is behind.
- **A new line** (``--new-line 0.4``): the version files moved when Michel says, in a small task; its next deploy
  releases its patch zero.

Only git and the standard library: Simone's builds run it with the system's python3.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

CORE, APP, DEVICE = "core", "app", "device"


@dataclass(frozen=True)
class Piece:
    kind: str
    tag_prefix: str     # its release tags are <prefix>X.Y.Z
    version_file: str   # where its line is written, from the repo's root
    paths: tuple[str, ...] = ()  # the paths whose commits count for it (empty: the whole repo)


PIECES = {
    CORE: Piece(CORE, "v", "hiroserver/hiroleague/pyproject.toml"),
    APP: Piece(APP, "v", "backend/pyproject.toml"),
    DEVICE: Piece(DEVICE, "device/v", "device_apps/pubspec.yaml", ("device_apps",)),
}


class VersionError(Exception):
    """Why the version can't be worked out, in words for people."""


@dataclass(frozen=True)
class Version:
    """One build's version. A release has a build; a dev build has the commits since the last tag instead."""

    numbers: tuple[int, int, int]
    build: int | None = None   # a release's build
    dev: int | None = None     # a dev build's commits since the last release tag
    commit: str = ""           # a dev build's commit (9 characters)
    edited: bool = False       # a dev build with uncommitted edits

    @property
    def release(self) -> str:
        return ".".join(map(str, self.numbers))

    @property
    def carried(self) -> str:
        """The one string a build stamps or hands over (PEP 440): ``0.3.14+b87``, ``0.3.15.dev4+g1a2b3c4d5.dirty``."""
        if self.build is not None:
            return f"{self.release}+b{self.build}"
        local = f"g{self.commit}" + (".dirty" if self.edited else "")
        return f"{self.release}.dev{self.dev or 0}+{local}"

    def __str__(self) -> str:
        return self.carried


# --------------------------------------------------------------------------------------------- the pure rule


def line_of(text: str, kind: str) -> tuple[int, int]:
    """The line (major, minor) a version file says: a pyproject's ``[project] version``, or pubspec's ``version:``."""
    if kind == DEVICE:
        m = re.search(r"(?m)^version:\s*['\"]?(\d+)\.(\d+)\.\d+", text)
    else:
        written = tomllib.loads(text).get("project", {}).get("version", "")
        m = re.match(r"(\d+)\.(\d+)\.\d+", written)
    if not m:
        raise VersionError("its version file doesn't say a version as major.minor.patch")
    return int(m[1]), int(m[2])


def release_tags(names: list[str], prefix: str) -> list[tuple[int, int, int]]:
    """The piece's release tags as numbers, oldest version first; other tags (another piece's, a phase's) are left
    out."""
    found = set()
    for name in names:
        m = re.fullmatch(re.escape(prefix) + r"(\d+)\.(\d+)\.(\d+)", name.strip())
        if m:
            found.add((int(m[1]), int(m[2]), int(m[3])))
    return sorted(found)


def work_out(line: tuple[int, int], tags: list[tuple[int, int, int]], at: tuple[int, int, int] | None,
             since: int, commit: str, edited: bool) -> Version:
    """The version of a build: ``at`` is the release tag the commit carries (None: none), ``since`` the commits since
    the last tag, ``edited`` whether the checkout has uncommitted edits. Pure."""
    if at is not None and not edited:
        return Version(at, build=tags.index(at) + 1)
    on_line = [t[2] for t in tags if t[:2] == line]
    patch = max(on_line) + 1 if on_line else 0
    return Version((*line, patch), dev=since, commit=commit[:9], edited=edited)


def next_release(line: tuple[int, int], tags: list[tuple[int, int, int]]) -> Version:
    """The release the next deploy would make: the next patch on the line, the next build. Pure."""
    on_line = [t[2] for t in tags if t[:2] == line]
    return Version((*line, max(on_line) + 1 if on_line else 0), build=len(tags) + 1)


# The core repo's own packages, as one package's pyproject names another (hirocli's "hiro-commons~=0.3.0")
_CORE_PIN = re.compile(r'"(hiro-[a-z-]+|hirocli|hirogate|hiroleague)~=[0-9.]+"')


def stamp(pyproject: str, version: str) -> str:
    """A pyproject.toml's text as a build of ``version`` carries it: its ``[project]`` version, and its pins on the
    core repo's other packages as exactly that version (one number, so they are built and installed together). Pure;
    the file in the checkout keeps its line."""
    out, n = re.subn(r'(?m)^version\s*=\s*"[^"]*"', f'version = "{version}"', pyproject, count=1)
    if not n:
        raise VersionError("its pyproject.toml has no version line")
    return _CORE_PIN.sub(lambda m: f'"{m[1]}=={version}"', out)


# ------------------------------------------------------------------------------------------------ reading git


def _git(repo: Path, git_dir: Path | None, *args: str) -> str:
    where = ["--git-dir", str(git_dir)] if git_dir else ["-C", str(repo)]
    done = subprocess.run(["git", *where, *args], capture_output=True, text=True, encoding="utf-8", check=False)
    if done.returncode != 0:
        raise VersionError(f"git {args[0]} failed in {git_dir or repo}: {done.stderr.strip()[-200:]}")
    return done.stdout.strip()


def piece_of(repo: Path, git_dir: Path | None = None) -> str:
    """A repo's own piece: the core repo (it holds hiroserver/) is Hiro League, any other repo an app."""
    try:
        _git(repo, git_dir, "cat-file", "-e", f"HEAD:{PIECES[CORE].version_file}")
        return CORE
    except VersionError:
        return APP


def of(repo: Path, piece: str | None = None, rev: str = "HEAD", git_dir: Path | None = None,
       edits: bool = True) -> Version:
    """The version of ``rev`` in ``repo`` (a work tree, or a bare repo through ``git_dir``). ``edits``: a work tree's
    uncommitted edits make it a dev build (a build from a commit alone, a git archive, says False)."""
    p = PIECES[piece or piece_of(repo, git_dir)]
    commit = _git(repo, git_dir, "rev-parse", f"{rev}^{{commit}}")
    paths = ["--", *p.paths] if p.paths else []
    edited = bool(edits and git_dir is None
                  and _git(repo, None, "rev-parse", "HEAD") == commit
                  and _git(repo, None, "status", "--porcelain", "--untracked-files=no", *paths))
    # The line as the checkout says it when it has edits (a line being moved), else as the commit does
    text = ((repo / p.version_file).read_text(encoding="utf-8") if edited
            else _git(repo, git_dir, "show", f"{commit}:{p.version_file}"))
    tags = release_tags(_git(repo, git_dir, "tag", "--list", f"{p.tag_prefix}*").splitlines(), p.tag_prefix)
    here = release_tags(_git(repo, git_dir, "tag", "--points-at", commit, "--list", f"{p.tag_prefix}*").splitlines(),
                        p.tag_prefix)
    try:
        last = _git(repo, git_dir, "describe", "--tags", "--abbrev=0", "--match", f"{p.tag_prefix}[0-9]*", commit)
        span = f"{last}..{commit}"
    except VersionError:  # no release tag before it: every commit counts
        span = commit
    since = int(_git(repo, git_dir, "rev-list", "--count", span, *paths) or 0)
    return work_out(line_of(text, p.kind), tags, here[-1] if here else None, since, commit, edited)


# --------------------------------------------------------------------------------------------- the kits


# The core repo's paths an app is built with: the SDK, commons, the backend kit, the UI kit and the build kit (an app's
# image and package come from them). The build kit's PC tooling is left out (hiro-work, the check command's engine, the
# fresh-install test, the git hooks, the test app): it is built into no app, so a change there leaves every app as it was.
KIT_PATHS = ("hiroserver/hiro-extension-kit", "hiroserver/hiro-channel-sdk", "hiroserver/hiro-commons", "ui-kit",
             "build-kit")
PC_TOOLING = ("build-kit/work", "build-kit/check-engine.sh", "build-kit/fresh-install", "build-kit/git-hooks",
              "build-kit/test-app")
KIT_SPEC = (*KIT_PATHS, *(f":(exclude){p}" for p in PC_TOOLING))


def is_kit_file(path: str) -> bool:
    """Whether a changed file of the core repo is one an app is built with (KIT_SPEC as a test of one path)."""
    def under(p: str) -> bool:
        return path == p or path.startswith(p + "/")

    return any(map(under, KIT_PATHS)) and not any(map(under, PC_TOOLING))


def kits_of(repo: Path, rev: str = "HEAD", git_dir: Path | None = None) -> str | None:
    """The Hiro League release in which the kits last changed, as of ``rev`` (the design's ``kits``): the newest release
    tag at or before it whose changes since the release before it touch the kits. An untagged ``rev`` whose commits
    since the last release touch them counts as the release it leads to (a dev build counts as its next patch). None:
    no release yet, and nothing to say."""
    p = PIECES[CORE]
    commit = _git(repo, git_dir, "rev-parse", f"{rev}^{{commit}}")
    reached = release_tags(_git(repo, git_dir, "tag", "--merged", commit, "--list", f"{p.tag_prefix}*").splitlines(),
                           p.tag_prefix)
    names = [p.tag_prefix + ".".join(map(str, t)) for t in reached]

    def touches(older: str | None, newer: str) -> bool:
        span = [f"{older}..{newer}"] if older else [newer]
        return bool(_git(repo, git_dir, "log", "-1", "--format=%H", *span, "--", *KIT_SPEC))

    if names and touches(names[-1], commit):
        return of(repo, CORE, commit, git_dir, edits=False).release
    if not names:
        return None
    for i in range(len(names) - 1, -1, -1):
        if touches(names[i - 1] if i else None, names[i]):
            return ".".join(map(str, reached[i]))
    return None


# ------------------------------------------------------------------------------------------------ a new line


# The core repo's version files: every package's pyproject (with its pins on the others) and the UI kit's package.json
CORE_LINE_FILES = ("hiroserver/*/pyproject.toml", "hiroserver/channels/*/pyproject.toml", "ui-kit/package.json")


def moved_line(text: str, line: tuple[int, int], json_file: bool = False) -> str:
    """A version file's text on a new line, at its patch zero: a pyproject's version and its ``~=`` pins on the core
    repo's packages, or a package.json's top ``"version"``. Pure."""
    new = f"{line[0]}.{line[1]}.0"
    if json_file:
        return re.sub(r'(?m)^(\t| {2})"version":\s*"[^"]*"', rf'\1"version": "{new}"', text, count=1)
    out = re.sub(r'(?m)^version\s*=\s*"[^"]*"', f'version = "{new}"', text, count=1)
    return re.sub(r'"(hiro-[a-z-]+|hirocli|hirogate|hiroleague)~=[0-9.]+"', rf'"\1~={new}"', out)


def new_line(repo: Path, line: tuple[int, int], piece: str | None = None) -> list[Path]:
    """Move a repo's piece to a new line (major.minor) in its version files, when Michel says ("the next release is
    0.4"). The next deploy then releases it at its patch zero, marked Minor (or Major). Returns the files changed;
    the locks that pin them are the session's to refresh in the same task."""
    p = PIECES[piece or piece_of(repo)]
    if p.kind == CORE:
        files = sorted({f for pattern in CORE_LINE_FILES for f in repo.glob(pattern)})
    else:
        files = [repo / p.version_file]
    changed = []
    for f in files:
        text = f.read_text(encoding="utf-8")
        if p.kind == DEVICE:  # pubspec's version: X.Y.Z+N, its build number kept as written
            new = re.sub(r"(?m)^version:\s*\d+\.\d+\.\d+", f"version: {line[0]}.{line[1]}.0", text, count=1)
        else:
            new = moved_line(text, line, json_file=f.suffix == ".json")
        if new != text:
            f.write_text(new, encoding="utf-8", newline="")
            changed.append(f)
    return changed


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="A piece's version and build, from its repo's tags (the version rule).")
    parser.add_argument("repo", type=Path, nargs="?", default=Path.cwd(), help="the repo (default: here)")
    parser.add_argument("--piece", choices=sorted(PIECES), help="default: the repo's own (core or app)")
    parser.add_argument("--rev", default="HEAD")
    parser.add_argument("--git-dir", type=Path, help="a bare repo to read instead of the work tree")
    parser.add_argument("--release", action="store_true", help="the commit alone: uncommitted edits don't count")
    parser.add_argument("--flutter", action="store_true",
                        help="Flutter's --build-name and --build-number (a dev build: the next release's number)")
    parser.add_argument("--kits", action="store_true",
                        help="the core repo: the Hiro League release in which the kits last changed")
    parser.add_argument("--new-line", metavar="X.Y",
                        help="move the piece to a new line in its version files (when Michel says); then relock")
    args = parser.parse_args(argv)
    try:
        if args.new_line:
            m = re.fullmatch(r"(\d+)\.(\d+)", args.new_line)
            if not m:
                raise VersionError(f"a line is major.minor (0.4), not {args.new_line!r}")
            for f in new_line(args.repo, (int(m[1]), int(m[2])), args.piece):
                print(f.relative_to(args.repo).as_posix())
            return 0
        if args.kits:
            print(kits_of(args.repo, args.rev, args.git_dir) or "")
            return 0
        v = of(args.repo, args.piece, args.rev, args.git_dir, edits=not args.release)
    except VersionError as exc:
        print(f"Can't work out the version: {exc}", file=sys.stderr)
        return 1
    if args.flutter:  # a platform's build number must be above 0 and grow: a dev build takes the next release's
        p = PIECES[args.piece or piece_of(args.repo, args.git_dir)]
        builds = len(release_tags(_git(args.repo, args.git_dir, "tag", "--list", f"{p.tag_prefix}*").splitlines(),
                                  p.tag_prefix))
        print(f"--build-name={v.release} --build-number={v.build or builds + 1}")
    else:
        print(v.carried)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
