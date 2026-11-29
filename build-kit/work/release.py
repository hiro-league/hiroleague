r"""Releases: what a deploy releases of each repo it ships (the Versioning design, §6 "How it runs" and §8).

A release is a deploy. Each repo the deploy puts live gets the next patch on its line (version_rule.py), unless what
it ships is a release already: the same commit deployed again is the same release. Before anything is built, the
deploy (deploy.py):

1. writes the release's notes at the top of the repo's CHANGELOG.md (Keep a Changelog's layout: newest first, a
   heading per release; the core repo's lines under Core or Kits) and marks the releases before it that failed;
2. commits that file alone on env0's dev/main (the release commit) and tags it (``v0.3.14``);
3. pushes both with the code, to GitHub and to Simone.

After it, one release event per repo for CodeHiro's Releases tab, a failed one marked: a version names one commit, so
a failed release keeps its tag, and a fix takes the next patch.

**The notes:** one line per plan, its tasks' notes under it, then one line per task outside any plan. A task's note is
its ``merge --note``, else its about line. Which task brought a commit is what its merge recorded (the commits events,
as CodeHiro reads them); commits no task brought are counted.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import version_rule

CHANGELOG = "CHANGELOG.md"
# The release commit's subject (ASCII, as git objects are read in every terminal); its commits are no task's work, so a
# release's notes leave them out
SUBJECT = "Release {name} {version}, build {build}"
RELEASE_SUBJECT = re.compile(r"^Release .+ \d+\.\d+\.\d+, build \d+$")
# Whose commits a commit is when two events say (CodeHiro's HOW_RANK): a task's merge, a phase's merge into its plan's
# branch, then a landing (whose own commit is only its merge commit)
HOW_RANK = {"merge": 0, "plan": 1, "land": 2}
CORE_PART, KITS_PART = "core", "kits"
FAILED_MARK = " [FAILED]"


class ReleaseError(Exception):
    """Why a release can't be made, in words for people: the deploy stops before anything moves."""


@dataclass
class TaskNote:
    task: str
    note: str
    part: str = ""  # the core repo: core or kits, by the files the task changed


@dataclass
class PlanNote:
    plan: str
    tasks: list[TaskNote]
    part: str = ""


@dataclass
class Notes:
    plans: list[PlanNote] = field(default_factory=list)
    tasks: list[TaskNote] = field(default_factory=list)
    outside: int = 0  # commits no task brought

    @property
    def empty(self) -> bool:
        return not (self.plans or self.tasks or self.outside)

    def as_event(self) -> list[dict]:
        """The release event's ``notes``: per plan {plan, tasks}, then per task alone {task, note}."""
        def one(t: TaskNote) -> dict:
            return {"task": t.task, "note": t.note, **({"part": t.part} if t.part else {})}

        return ([{"plan": p.plan, "tasks": [one(t) for t in p.tasks], **({"part": p.part} if p.part else {})}
                 for p in self.plans] + [one(t) for t in self.tasks])


@dataclass(frozen=True)
class TaskInfo:
    id: str
    note: str        # its merge --note, else its about line, else its title
    plan: str = ""   # what it is part of
    landing: bool = False  # a plan's landing: its own commit is a merge commit, its work the phases'


@dataclass
class Release:
    """One repo's release in a deploy, from the dry run to its event."""
    repo: str
    piece: str                      # version_rule's kind: core or app
    name: str                       # "Hiro League", "HomeHiro"
    version: version_rule.Version   # what it ships as: a release, with its build
    previous: tuple[int, int, int] | None  # the release before it on this piece
    again: bool = False             # what ships is this release already (the same commit deployed again)
    notes: Notes = field(default_factory=Notes)
    kits: str | None = None         # Hiro League: the release in which the kits last changed
    built_with: str | None = None   # an app: the Hiro League release it is built with
    commit: str = ""                # the release commit, once made (or the tagged commit deployed again)

    @property
    def tag(self) -> str:
        return version_rule.PIECES[self.piece].tag_prefix + self.version.release

    @property
    def moved(self) -> str:
        return moved(self.previous, self.version.numbers)

    @property
    def said(self) -> str:
        """``Hiro League 0.3.14 · build 87``"""
        return f"{self.name} {self.version.release} · build {self.version.build}"


# --------------------------------------------------------------------------------------------- the pure parts


def moved(previous: tuple[int, int, int] | None, now: tuple[int, int, int]) -> str:
    """What a release moved from the one before it: major, minor or patch. A piece's first release moved its line."""
    if previous is None:
        return "major" if now[1:] == (0, 0) and now[0] > 0 else "minor" if now[2] == 0 else "patch"
    if now[0] != previous[0]:
        return "major"
    return "minor" if now[1] != previous[1] else "patch"


def owners(events: Iterable[dict], repo: str) -> dict[str, str]:
    """Which task brought each commit of a repo, from the commits events its merges wrote (best ``how`` first, then
    the first said)."""
    best: dict[str, tuple[int, str]] = {}
    for e in events:
        rank = HOW_RANK.get(e.get("how"))
        if e.get("step") != "commits" or e.get("repo") != repo or rank is None or not e.get("task"):
            continue
        for sha in e.get("commits") or []:
            if sha not in best or rank < best[sha][0]:
                best[sha] = (rank, str(e["task"]))
    return {sha: task for sha, (_, task) in best.items()}


def notes_of(commits: list[tuple[str, bool]], owner: dict[str, str], tasks: dict[str, TaskInfo],
             kit_tasks: set[str] | None = None) -> Notes:
    """A release's notes from its commits (oldest first, each ``(sha, is_merge)``): its tasks in the order their work
    came, grouped by plan, each plan's line where its first task came. ``kit_tasks``: the core repo's tasks that
    changed the kits (their lines go under Kits, the others under Core); None for an app. Commits no known task
    brought count as ``outside``; merge commits nobody owns (a branch brought up to date) don't. Pure."""
    order: list[str] = []
    outside = 0
    for sha, merge in commits:
        task = owner.get(sha)
        info = tasks.get(task) if task else None
        if info is None:
            outside += 0 if merge else 1
        elif not info.landing and task not in order:
            order.append(task)
    notes = Notes(outside=outside)
    by_plan: dict[tuple[str, str], PlanNote] = {}
    for task in order:
        info = tasks[task]
        part = "" if kit_tasks is None else KITS_PART if task in kit_tasks else CORE_PART
        line = TaskNote(task, info.note, part)
        if not info.plan:
            notes.tasks.append(line)
            continue
        if (info.plan, part) not in by_plan:
            by_plan[(info.plan, part)] = PlanNote(info.plan, [], part)
            notes.plans.append(by_plan[(info.plan, part)])
        by_plan[(info.plan, part)].tasks.append(line)
    return notes


def when(at: datetime) -> str:
    """A release's date as people read it: ``Mon, Nov 30, 2026, 4:42 PM`` (12-hour, the day always said)."""
    hour = at.hour % 12 or 12
    return f"{at:%a}, {at:%b} {at.day}, {at.year}, {hour}:{at:%M} {'AM' if at.hour < 12 else 'PM'}"


def heading(name: str, version: str, build: int, at: datetime) -> str:
    return f"## {name} {version} · build {build} - {when(at)}"


def intro(name: str, core: bool) -> str:
    what = "Hiro League (the core, the SDK, the channels and both kits)" if core else name
    return (f"# Changelog\n\nEvery release of {what}, newest first. The deploy writes it when it releases this repo "
            "(`hiro-work deploy`), in the layout of [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). A "
            "release that failed is marked [FAILED]: it never ran live, and the fix is the next release.\n")


def lines(rel: Release, markdown: bool = False) -> list[str]:
    """A release's notes as lines: per group (the core repo's Core, then Kits), each plan with its tasks under it,
    then each task alone; the commits no task brought last. ``markdown``: as the changelog writes them (### groups,
    bold plans, blank lines between groups). Pure."""
    out: list[str] = []
    core = rel.piece == version_rule.CORE
    for title, part in [("Core", CORE_PART), ("Kits", KITS_PART)] if core else [("", "")]:
        plans = [p for p in rel.notes.plans if p.part == part]
        tasks = [t for t in rel.notes.tasks if t.part == part]
        if not (plans or tasks):
            continue
        if title:
            out += [f"### {title}", ""] if markdown else [f"{title}:"]
        for p in plans:
            out.append(f"- **{p.plan}**" if markdown else f"- {p.plan}:")
            out += [f"  - {t.note}" for t in p.tasks]
        out += [f"- {t.note}" for t in tasks]
        if markdown:
            out.append("")
    last = []
    if rel.notes.outside:
        n = rel.notes.outside
        last.append(f"- {n} commit{'' if n == 1 else 's'} made outside any task")
    if rel.notes.empty:
        last.append("- No change of its own: the same code released again")
    if markdown and out:  # inside the last group's list, before its blank line
        out[-1:-1] = last
    else:
        out += last + ([""] if markdown and last else [])
    return out


def entry(rel: Release, at: datetime) -> str:
    """One release's part of the changelog: its heading, then its lines (the core repo's under Core and Kits)."""
    return "\n".join([heading(rel.name, rel.version.release, rel.version.build or 0, at), "", *lines(rel, True)])


def written(text: str | None, rel: Release, at: datetime, failed: Iterable[str] = ()) -> str:
    """The changelog with ``rel``'s entry on top (under its intro), and the headings of the ``failed`` versions marked
    [FAILED]. Pure."""
    text = (text or intro(rel.name, rel.piece == version_rule.CORE)).replace("\r\n", "\n")
    for version in failed:
        text = re.sub(rf"(?m)^(## .* {re.escape(version)} · build \d+ - [^\n]*?)(?<!\[FAILED\])$",
                      lambda m: m[1] + FAILED_MARK, text, count=1)
    first = re.search(r"(?m)^## ", text)
    top, rest = (text[:first.start()], text[first.start():]) if first else (text.rstrip("\n") + "\n\n", "")
    return top + entry(rel, at) + "\n" + rest if rest else top + entry(rel, at)


def failed_versions(events: Iterable[dict], repo: str) -> set[str]:
    """The releases of a repo whose last release event says failed (a later good one replaces a failed one)."""
    last: dict[str, bool] = {}
    for e in events:
        if e.get("step") == "release" and e.get("repo") == repo and e.get("version"):
            last[str(e["version"])] = bool(e.get("failed"))
    return {v for v, bad in last.items() if bad}


def event_fields(rel: Release, failed: bool) -> dict:
    """The release event's own fields (the deploy's task id is the event's task)."""
    return {"piece": rel.repo, "version": rel.version.release, "build": rel.version.build, "moved": rel.moved,
            "failed": failed, "commit": rel.commit, "notes": rel.notes.as_event(), "outside": rel.notes.outside,
            **({"kits": rel.kits} if rel.kits else {}), **({"built_with": rel.built_with} if rel.built_with else {})}


def newer(a: str | None, b: str | None) -> bool:
    """Whether release ``a`` is newer than ``b`` by its three numbers (a dev build counts as the patch it leads to);
    no release (None) is older than any release."""
    def nums(v: str) -> tuple[int, ...]:
        return tuple(int(x) for x in re.match(r"(\d+)\.(\d+)\.(\d+)", v).groups())

    if a is None:
        return False
    return b is None or nums(a) > nums(b)


# ------------------------------------------------------------------------------------------------ reading git


def _git(d: Path, *args: str, env: dict | None = None, stdin: str | None = None) -> str:
    # Bytes in and out: a text-mode pipe on Windows would write the changelog's line ends as CRLF into its blob
    done = subprocess.run(["git", "-C", str(d), *args], capture_output=True, env=env, check=False,
                          input=stdin.encode("utf-8") if stdin is not None else None)
    if done.returncode != 0:
        raise ReleaseError(f"git {args[0]} failed in {d}: {done.stderr.decode('utf-8', 'replace').strip()[-300:]}")
    return done.stdout.decode("utf-8", "replace").replace("\r\n", "\n")


def read_events(path: Path) -> list[dict]:
    """The commits and release events of hiro-work's log (the lines that can't hold them are skipped unread)."""
    out = []
    if not path.exists():
        return out
    with open(path, encoding="utf-8") as f:
        for line in f:
            if '"commits"' not in line and '"release"' not in line:
                continue
            with contextlib.suppress(ValueError):  # a line cut short by a crash says nothing
                out.append(json.loads(line))
    return out


def read_tasks(tasks_dir: Path) -> dict[str, TaskInfo]:
    """Every task hiro-work knows, open and ended, by id."""
    out = {}
    for p in [*tasks_dir.glob("*.json"), *(tasks_dir / "done").glob("*.json")]:
        with contextlib.suppress(OSError, ValueError):
            d = json.loads(p.read_text(encoding="utf-8"))
            out[d["id"]] = TaskInfo(d["id"], d.get("note") or d.get("about") or d.get("title") or d["id"],
                                    d.get("part_of") or "", bool(d.get("lands")))
    return out


def commits(d: Path, since: str | None, head: str) -> list[tuple[str, bool]]:
    """The commits a release brings, oldest first, as (sha, is a merge), release commits left out."""
    span = f"{since}..{head}" if since else head
    out = []
    for line in _git(d, "log", "--reverse", "--format=%H %P%x09%s", span).splitlines():
        shas, _, subject = line.partition("\t")
        sha, *parents = shas.split()
        if not RELEASE_SUBJECT.match(subject):
            out.append((sha, len(parents) > 1))
    return out


def kit_tasks(d: Path, shas: list[str], owner: dict[str, str]) -> set[str]:
    """The core repo's tasks whose commits changed what apps are built with (version_rule.KIT_SPEC)."""
    if not shas:
        return set()
    out, sha = set(), None
    for line in _git(d, "diff-tree", "-r", "--name-only", "--stdin", stdin="\n".join(shas) + "\n").splitlines():
        if re.fullmatch(r"[0-9a-f]{40}", line):
            sha = line
        elif sha and version_rule.is_kit_file(line) and sha in owner:
            out.add(owner[sha])
    return out


def prepare(d: Path, repo: str, piece: str, name: str, head: str, live: str | None, events: list[dict],
            tasks: dict[str, TaskInfo]) -> Release:
    """What the deploy would release of ``repo`` at ``head``: its version (the tag head carries, or the next patch on
    the line its version file says) and its notes since the release before it (or since what runs live, for a
    piece's first)."""
    p = version_rule.PIECES[piece]
    tags = version_rule.release_tags(_git(d, "tag", "--list", f"{p.tag_prefix}*").splitlines(), p.tag_prefix)
    here = version_rule.release_tags(_git(d, "tag", "--points-at", head, "--list", f"{p.tag_prefix}*").splitlines(),
                                     p.tag_prefix)
    try:
        if here:
            version = version_rule.Version(here[-1], build=tags.index(here[-1]) + 1)
        else:
            line = version_rule.line_of(_git(d, "show", f"{head}:{p.version_file}"), p.kind)
            version = version_rule.next_release(line, tags)
    except version_rule.VersionError as exc:
        raise ReleaseError(f"{repo}: {exc}") from exc
    before = [t for t in tags if t < version.numbers]
    previous = before[-1] if before else None
    since = (p.tag_prefix + ".".join(map(str, previous))) if previous else live
    # Why: the notes are what the release brings to what runs. A release before it that runs, or that failed after it
    # (its tag past what runs), starts them; an old tag behind what runs (a publish to PyPI, made before releases
    # were deploys) doesn't, or a first release would list every task since that tag
    if previous and live and _ancestor(d, since, live):
        since = live
    found = commits(d, since, head)
    owner = owners(events, repo)
    kits = kit_tasks(d, [s for s, merge in found if not merge], owner) if piece == version_rule.CORE else None
    rel = Release(repo, piece, name, version, previous, again=bool(here), notes=notes_of(found, owner, tasks, kits),
                  commit=head if here else "")
    return rel


# ------------------------------------------------------------------------------------------- making a release


def cut(d: Path, branch: str, rel: Release, head: str, failed: Iterable[str] = (), at: datetime | None = None) -> str:
    """Make ``rel`` in the checkout ``d``: its CHANGELOG.md lines committed alone on ``branch`` (which must still be at
    ``head``), and its tag on that commit. Returns the release commit.

    Why plumbing (a temporary index, commit-tree, a compare-and-swap of the branch) and not ``git commit``: env0 is
    Michel's working checkout, whose other edits and staged files must stay as they are, and the release commit
    changes one file the deploy itself writes, so no check has anything to run on it. When the checkout has the
    branch out, its CHANGELOG.md follows the new commit."""
    at = at or datetime.now().astimezone()
    if _git(d, "status", "--porcelain", "--", CHANGELOG).strip():
        raise ReleaseError(f"{d.name}'s {CHANGELOG} in env0 has edits: the deploy writes it. Commit or undo them.")
    if _git(d, "rev-parse", f"refs/heads/{branch}").strip() != head:
        raise ReleaseError(f"{d.name}'s {branch} moved since the deploy read it: run the deploy again.")
    if _git(d, "tag", "--list", rel.tag).strip():
        raise ReleaseError(f"{d.name} has a tag {rel.tag} already on another commit: a version names one commit.")
    old = _git(d, "cat-file", "-p", f"{head}:{CHANGELOG}") if _exists(d, head, CHANGELOG) else None
    text = written(old, rel, at, failed)
    blob = _git(d, "hash-object", "-w", "--no-filters", "--stdin", stdin=text).strip()
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}
        _git(d, "read-tree", head, env=env)
        _git(d, "update-index", "--add", "--cacheinfo", f"100644,{blob},{CHANGELOG}", env=env)
        tree = _git(d, "write-tree", env=env).strip()
    message = SUBJECT.format(name=rel.name, version=rel.version.release, build=rel.version.build)
    commit = _git(d, "commit-tree", tree, "-p", head, "-m", message).strip()
    _git(d, "update-ref", "-m", message, f"refs/heads/{branch}", commit, head)
    _git(d, "tag", "-a", rel.tag, "-m", f"{rel.name} {rel.version.release}, build {rel.version.build}", commit)
    if _git(d, "symbolic-ref", "-q", "HEAD").strip() == f"refs/heads/{branch}":
        _git(d, "update-index", "--add", "--cacheinfo", f"100644,{blob},{CHANGELOG}")
        _git(d, "checkout-index", "-f", "--", CHANGELOG)
    rel.commit = commit
    return commit


def _ancestor(d: Path, older: str, newer: str) -> bool:
    return subprocess.run(["git", "-C", str(d), "merge-base", "--is-ancestor", older, newer],
                          capture_output=True).returncode == 0


def _exists(d: Path, rev: str, path: str) -> bool:
    return subprocess.run(["git", "-C", str(d), "cat-file", "-e", f"{rev}:{path}"], capture_output=True).returncode == 0
