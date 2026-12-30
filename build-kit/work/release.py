r"""Releases: what a deploy releases of each repo it ships (the Versioning design, §6 "How it runs" and §8).

A release is a deploy. Each repo the deploy puts live gets the next patch on its line (version_rule.py), unless what
it ships is a release already: the same commit deployed again is the same release.

**Its notes are a changelog for the people who use it,** not a list of the work: what was added, changed and fixed,
written by the session that runs the deploy, from the whole release at once (changelog-guide.md says how). The dry run
gathers each release's **work** (its plans and tasks, their commits, what each touched) into a material file and says
where the notes go; the session writes them; the dry run read again shows them, and the deploy stops while one is
missing or malformed. Before anything is built, the deploy (deploy.py):

1. writes the notes at the top of the repo's CHANGELOG.md (Keep a Changelog's layout: newest first, a heading per
   release; the core repo's under its components) and marks the releases before it that failed;
2. commits that file alone on env0's dev/main (the release commit) and tags it (``v0.3.14``);
3. pushes both with the code, to GitHub and to Simone.

After it, one release event per repo for CodeHiro's Releases tab, a failed one marked: a version names one commit, so
a failed release keeps its tag, and a fix takes the next patch. The event carries the notes and the work they came
from.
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
GUIDE = Path(__file__).with_name("changelog-guide.md")
# The standard's page on versions and releases: what the numbers mean, what the dry run stops, writing the notes. Named
# where the dry run asks the session for notes, so the session reads it then (the Versioning plan, "The standard")
STANDARD = r"C:\hiro\env0\hiro-docs\standards\workflow\versioning.md"
# The release commit's subject (ASCII, as git objects are read in every terminal); its commits are no task's work, so a
# release's work leaves them out
SUBJECT = "Release {name} {version}, build {build}"
RELEASE_SUBJECT = re.compile(r"^Release .+ \d+\.\d+\.\d+, build \d+$")
# Whose commits a commit is when two events say (CodeHiro's HOW_RANK): a task's merge, a phase's merge into its plan's
# branch, then a landing (whose own commit is only its merge commit)
HOW_RANK = {"merge": 0, "plan": 1, "land": 2}
FAILED_MARK = " [FAILED]"

# Keep a Changelog's kinds of change, in the order a release lists them
KINDS = ("Added", "Changed", "Deprecated", "Removed", "Fixed", "Security")
# The core repo's components, in the order its changelog names them: each has its own readers (a household, a
# developer building an app), so its changes sit under its own heading
COMPONENTS = ("Core", "Device app", "Backend kit", "UI kit", "Build kit", "Channel SDK")
INTERNAL = "Internal"  # what no user sees: tests, docs, the PC's tooling (hiro-work)
NO_CHANGES = "No user-facing changes."


class ReleaseError(Exception):
    """Why a release can't be made, in words for people: the deploy stops before anything moves."""


# ------------------------------------------------------------------------------------------- the release's work


@dataclass
class TaskWork:
    task: str
    title: str
    about: str
    where: list[str] = field(default_factory=list)    # the core repo: its components; an app: its folders
    commits: list[str] = field(default_factory=list)  # its own commits in this release, oldest first


@dataclass
class PlanWork:
    plan: str
    tasks: list[TaskWork]


@dataclass
class Work:
    """What a release brings, as the work was organised: the material its notes are written from."""
    plans: list[PlanWork] = field(default_factory=list)
    tasks: list[TaskWork] = field(default_factory=list)
    outside: list[str] = field(default_factory=list)  # commits no task brought

    @property
    def empty(self) -> bool:
        return not (self.plans or self.tasks or self.outside)

    def all_tasks(self) -> list[TaskWork]:
        return [t for p in self.plans for t in p.tasks] + self.tasks

    def as_event(self) -> list[dict]:
        """The release event's ``work``: per plan {plan, tasks}, then per task alone {task, title}."""
        def one(t: TaskWork) -> dict:
            return {"task": t.task, "title": t.title}

        return [{"plan": p.plan, "tasks": [one(t) for t in p.tasks]} for p in self.plans] + [one(t) for t in self.tasks]


@dataclass(frozen=True)
class TaskInfo:
    id: str
    title: str
    about: str = ""
    plan: str = ""         # what it is part of
    landing: bool = False  # a plan's landing: its own commit is a merge commit, its work the phases'


# ------------------------------------------------------------------------------------------------ the notes


@dataclass
class Change:
    """One block of a release's notes: a kind of change (Added, Fixed...), under a component in the core repo."""
    kind: str
    items: list[str]
    component: str = ""


@dataclass
class Release:
    """One repo's release in a deploy, from the dry run to its event."""
    repo: str
    piece: str                      # version_rule's kind: core or app
    name: str                       # "Hiro League", "HomeHiro"
    version: version_rule.Version   # what it ships as: a release, with its build
    previous: tuple[int, int, int] | None  # the release before it on this piece
    again: bool = False             # what ships is this release already (the same commit deployed again)
    work: Work = field(default_factory=Work)
    notes: list[Change] | None = None  # None: not written yet; []: no user-facing change
    kits: str | None = None         # Hiro League: the release in which the kits last changed
    built_with: str | None = None   # an app: the Hiro League release it is built with
    commit: str = ""                # the release commit, once made (or the tagged commit deployed again)
    head: str = ""                  # what it releases: env0's dev/main as the deploy read it
    since: str | None = None        # where its work starts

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

    @property
    def core(self) -> bool:
        return self.piece == version_rule.CORE

    def notes_file(self, folder: Path) -> Path:
        """Where the session writes its notes: one file per repo, release and commit, so notes written for a dev/main
        that moved since are never used."""
        return folder / f"{self.repo}-{self.version.release}-{self.head[:9]}.md"

    def material_file(self, folder: Path) -> Path:
        return folder / f"{self.repo}-{self.version.release}-{self.head[:9]}.material.md"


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


def component_of(path: str) -> tuple[str, ...]:
    """Which of the core repo's components a changed file belongs to (hiro-commons is the core's and the backend
    kit's both). Pure."""
    def under(*roots: str) -> bool:
        return any(path == r or path.startswith(r + "/") for r in roots)

    name = path.rsplit("/", 1)[-1]
    if "/tests/" in f"/{path}" or name.startswith("test_") or name.endswith((".test.ts", ".spec.ts")):
        return (INTERNAL,)
    if under(*version_rule.PC_TOOLING, "docs", "scripts", "utils", ".github", ".claude") or "/" not in path:
        return (INTERNAL,)
    if under("device_apps"):
        return ("Device app",)
    if under("hiroserver/hiro-extension-kit"):
        return ("Backend kit",)
    if under("hiroserver/hiro-commons"):
        return ("Core", "Backend kit")
    if under("hiroserver/hiro-channel-sdk"):
        return ("Channel SDK",)
    if under("ui-kit"):
        return ("UI kit",)
    if under("build-kit"):
        return ("Build kit",)
    return ("Core",)


def folder_of(path: str) -> str:
    """An app's changed file as the folder a reader of the material recognises (its feature or service). Pure."""
    parts = path.split("/")[:-1]
    for root in ("frontend/src/lib/features", "frontend/src/routes", "backend/src"):
        n = root.count("/") + 1
        if "/".join(parts[:n]) == root:
            return "/".join(parts[:n + 2] if root == "backend/src" else parts[:n + 1]) or root
    return "/".join(parts[:2]) or "(top)"


def where_of(files: Iterable[str], core: bool) -> list[str]:
    """What a set of changed files touches: the core repo's components (in their order, Internal last), an app's
    folders (in the order first met). Pure."""
    if core:
        found = {c for f in files for c in component_of(f)}
        return [c for c in (*COMPONENTS, INTERNAL) if c in found]
    return list(dict.fromkeys(folder_of(f) for f in files))


def work_of(commits: list[tuple[str, bool]], owner: dict[str, str], tasks: dict[str, TaskInfo],
            files: dict[str, list[str]] | None = None, core: bool = False) -> Work:
    """A release's work from its commits (oldest first, each ``(sha, is_merge)``): its tasks in the order their work
    came, grouped by plan, each plan where its first task came. Commits no known task brought are ``outside``; merge
    commits nobody owns (a branch brought up to date) aren't. ``files``: what each commit changed. Pure."""
    files = files or {}
    order: dict[str, TaskWork] = {}
    work = Work()
    for sha, merge in commits:
        task = owner.get(sha)
        info = tasks.get(task) if task else None
        if info is None:
            if not merge:
                work.outside.append(sha)
            continue
        if info.landing:
            continue
        if task not in order:
            order[task] = TaskWork(task, info.title, info.about)
        if not merge:
            order[task].commits.append(sha)
    by_plan: dict[str, PlanWork] = {}
    for task, tw in order.items():
        tw.where = where_of([f for sha in tw.commits for f in files.get(sha, [])], core)
        plan = tasks[task].plan
        if not plan:
            work.tasks.append(tw)
            continue
        if plan not in by_plan:
            by_plan[plan] = PlanWork(plan, [])
            work.plans.append(by_plan[plan])
        by_plan[plan].tasks.append(tw)
    return work


def parse_notes(text: str, core: bool) -> list[Change]:
    """A release's notes as the session wrote them (changelog-guide.md): ``### Kind`` blocks of ``- `` items, under
    ``### Component`` then ``#### Kind`` in the core repo; or the line "No user-facing changes." alone, which is [].
    Returned in the changelog's order (components, then kinds). Raises ReleaseError naming the line at fault. Pure."""
    lines_ = text.replace("\r\n", "\n").strip().split("\n")
    if [ln.strip() for ln in lines_ if ln.strip()] == [NO_CHANGES]:
        return []
    kind_level, comp_level = ("####", "###") if core else ("###", None)
    blocks: dict[tuple[str, str], list[str]] = {}
    component = kind = ""
    item: list[str] | None = None
    for n, raw in enumerate(lines_, 1):
        line = raw.rstrip()
        head = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if head:
            level, title = head[1], head[2]
            if comp_level and level == comp_level:
                if title not in COMPONENTS:
                    raise ReleaseError(f"line {n}: '{title}' is no component ({', '.join(COMPONENTS)})")
                component, kind = title, ""
            elif level == kind_level:
                if title not in KINDS:
                    raise ReleaseError(f"line {n}: '{title}' is no kind of change ({', '.join(KINDS)})")
                if core and not component:
                    raise ReleaseError(f"line {n}: '{title}' is under no component: start with ### Core (or another)")
                kind = title
                blocks.setdefault((component, kind), [])
            else:
                want = f"{comp_level} Component, then {kind_level} Kind" if core else f"{kind_level} Kind"
                raise ReleaseError(f"line {n}: a heading the notes don't take ('{line}'): {want}")
            item = None
            continue
        if not line.strip():
            item = None
            continue
        if line.startswith("- "):
            if not kind:
                raise ReleaseError(f"line {n}: an item under no kind of change: put it under {kind_level} Added, "
                                   "Changed, Fixed...")
            blocks[(component, kind)].append(line[2:].strip())
            item = blocks[(component, kind)]
        elif line.startswith("  ") and item:  # an item's next line
            item[-1] += " " + line.strip()
        else:
            raise ReleaseError(f"line {n}: text outside an item ('{line[:60]}'): every change is a '- ' item")
    changes = [Change(k, items, c) for (c, k), items in blocks.items() if items]
    if not changes:
        raise ReleaseError(f"no change written: write the changes, or the line '{NO_CHANGES}' alone")
    order_c = {c: i for i, c in enumerate(COMPONENTS)}
    changes.sort(key=lambda ch: (order_c.get(ch.component, -1), KINDS.index(ch.kind)))
    return changes


def render(changes: list[Change], core: bool) -> list[str]:
    """The notes as the changelog writes them (the layout the session writes them in, put in order). Pure."""
    if not changes:
        return [NO_CHANGES, ""]
    out: list[str] = []
    component = None
    for ch in changes:
        if core and ch.component != component:
            component = ch.component
            out += [f"### {component}", ""]
        out += [f"{'####' if core else '###'} {ch.kind}", "", *(f"- {i}" for i in ch.items), ""]
    return out


def notes_from_event(e: dict) -> list[Change] | None:
    """The notes a release event carries, as parsed notes (None: the event has none)."""
    if "changes" not in e:
        return None
    return [Change(c["kind"], list(c["items"]), c.get("component", "")) for c in e["changes"]]


def when(at: datetime) -> str:
    """A release's date as people read it: ``Mon, Nov 30, 2026, 4:42 PM`` (12-hour, the day always said)."""
    hour = at.hour % 12 or 12
    return f"{at:%a}, {at:%b} {at.day}, {at.year}, {hour}:{at:%M} {'AM' if at.hour < 12 else 'PM'}"


def heading(name: str, version: str, build: int, at: datetime) -> str:
    return f"## {name} {version} · build {build} - {when(at)}"


def intro(name: str, core: bool) -> str:
    if core:
        what = ("Every release of Hiro League, newest first: the core (its server and admin), the device app, and "
                "the kits and SDK apps are built with, each under its own heading.")
    else:
        what = f"Every release of {name}, newest first."
    return (f"# Changelog\n\n{what} The deploy writes it when it releases this repo, in the layout of "
            "[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). A release marked [FAILED] never ran live; the "
            "fix is the next release.\n")


def needs(rel: Release) -> list[str]:
    """An app's line on the Hiro League it needs: the release it is built with (the deploy stops it on an older)."""
    return [f"Needs Hiro League {rel.built_with} or newer.", ""] if rel.built_with else []


def entry(rel: Release, at: datetime) -> str:
    """One release's part of the changelog: its heading, an app's Hiro League line, then its notes."""
    if rel.notes is None:
        raise ReleaseError(f"{rel.repo}: its release notes aren't written")
    body = [*needs(rel), *render(rel.notes, rel.core)]
    return "\n".join([heading(rel.name, rel.version.release, rel.version.build or 0, at), "", *body]).rstrip() + "\n"


def written(text: str | None, rel: Release, at: datetime, failed: Iterable[str] = ()) -> str:
    """The changelog with ``rel``'s entry on top (under its intro), and the headings of the ``failed`` versions marked
    [FAILED]. Pure."""
    text = (text or intro(rel.name, rel.core)).replace("\r\n", "\n")
    for version in failed:
        text = re.sub(rf"(?m)^(## .* {re.escape(version)} · build \d+ - [^\n]*?)(?<!\[FAILED\])$",
                      lambda m: m[1] + FAILED_MARK, text, count=1)
    first = re.search(r"(?m)^## ", text)
    top, rest = (text[:first.start()], text[first.start():]) if first else (text.rstrip("\n") + "\n\n", "")
    return top + entry(rel, at) + "\n" + rest if rest else top + entry(rel, at)


def summary(work: Work) -> str:
    """``3 tasks in 1 plan, 2 more tasks, 1 commit outside any task``"""
    def n(count: int, word: str) -> str:
        return f"{count} {word}{'' if count == 1 else 's'}"

    in_plans = sum(len(p.tasks) for p in work.plans)
    said = [f"{n(in_plans, 'task')} in {n(len(work.plans), 'plan')}"] if work.plans else []
    if work.tasks:
        said.append(n(len(work.tasks), "more task" if work.plans else "task"))
    if work.outside:
        said.append(f"{n(len(work.outside), 'commit')} outside any task")
    return ", ".join(said) or "no work of its own"


def material(rel: Release, d: Path, messages: dict[str, tuple[str, str]], notes_file: Path) -> str:
    """What the session writes the notes from: the release's work, plan by plan and task by task, with each task's
    commits and what they touched, and the commits no task brought. Pure (``d`` is only named)."""
    span = f"{rel.since}..{rel.head}" if rel.since else rel.head
    out = [f"# Release material: {rel.name} {rel.version.release} ({rel.repo})", "",
           f"Write this release's notes to: {notes_file}",
           f"How to write them: {GUIDE}",
           f"The release, its stops and its notes: {STANDARD}",
           "This file is what they are written from; the deploy reads only the notes.", "",
           f"Its commits: `git -C {d} log {span}` ({summary(rel.work)}).",
           f"Kinds of change: {', '.join(KINDS)}." + (f" Components: {', '.join(COMPONENTS)}." if rel.core else ""),
           ""]

    def commit_lines(shas: list[str]) -> list[str]:
        said = []
        for sha in shas:
            subject, body = messages.get(sha, ("", ""))
            said.append(f"- {sha[:9]} {subject}")
            body_lines = [ln for ln in body.strip().splitlines() if ln.strip()]
            said += [f"    {ln}" for ln in body_lines[:15]]
            if len(body_lines) > 15:
                said.append("    ...")
        return said

    def task_lines(t: TaskWork) -> list[str]:
        return [f"### Task {t.task}" + (f": {t.title}" if t.title != t.task else ""), "", *([f"About: {t.about}"] if t.about and t.about != t.title else []),
                f"Touches: {', '.join(t.where) or 'nothing (merge commits only)'}", "", *commit_lines(t.commits), ""]

    for p in rel.work.plans:
        out += [f"## Plan: {p.plan}", ""]
        for t in p.tasks:
            out += task_lines(t)
    if rel.work.tasks:
        out += ["## Tasks in no plan", ""]
        for t in rel.work.tasks:
            out += task_lines(t)
    if rel.work.outside:
        out += ["## Commits outside any task", "", *commit_lines(rel.work.outside), ""]
    if rel.work.empty:
        out += ["Nothing new since the release before it: the notes are the line 'No user-facing changes.'", ""]
    return "\n".join(out)


def lines(rel: Release) -> list[str]:
    """What the dry run says of a release's notes: them, as the changelog will hold them, then what they came from.
    Pure."""
    if rel.notes is None:
        return [f"notes not written yet (from {summary(rel.work)})"]
    return [ln for ln in [*needs(rel), *render(rel.notes, rel.core)] if ln] + [f"(from {summary(rel.work)})"]


def failed_versions(events: Iterable[dict], repo: str) -> set[str]:
    """The releases of a repo whose last release event says failed (a later good one replaces a failed one)."""
    last: dict[str, bool] = {}
    for e in events:
        if e.get("step") == "release" and e.get("repo") == repo and e.get("version"):
            last[str(e["version"])] = bool(e.get("failed"))
    return {v for v, bad in last.items() if bad}


def said_before(events: Iterable[dict], repo: str, version: str) -> list[Change] | None:
    """The notes the last release event of ``repo``'s ``version`` carried (the same commit deployed again)."""
    found = None
    for e in events:
        if e.get("step") == "release" and e.get("repo") == repo and e.get("version") == version:
            found = notes_from_event(e) if "changes" in e else found
    return found


def built_before(events: Iterable[dict], repo: str, version: str) -> str | None:
    """The Hiro League release the last release event of ``repo``'s ``version`` says it is built with."""
    said = [e for e in events if e.get("step") == "release" and e.get("repo") == repo and e.get("version") == version]
    return said[-1].get("built_with") if said else None


def event_fields(rel: Release, failed: bool) -> dict:
    """The release event's own fields (the deploy's task id is the event's task)."""
    changes = [{**({"component": c.component} if c.component else {}), "kind": c.kind, "items": c.items}
               for c in rel.notes or []]
    return {"piece": rel.repo, "version": rel.version.release, "build": rel.version.build, "moved": rel.moved,
            "failed": failed, "commit": rel.commit, "changes": changes, "work": rel.work.as_event(),
            "outside": len(rel.work.outside), **({"kits": rel.kits} if rel.kits else {}),
            **({"built_with": rel.built_with} if rel.built_with else {})}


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
            out[d["id"]] = TaskInfo(d["id"], d.get("title") or d["id"], d.get("about") or "", d.get("part_of") or "",
                                    bool(d.get("lands")))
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


def messages_of(d: Path, since: str | None, head: str) -> dict[str, tuple[str, str]]:
    """Each commit's subject and body, by sha."""
    span = f"{since}..{head}" if since else head
    out = {}
    for rec in _git(d, "log", "--format=%H%x1f%s%x1f%b%x1e", span).split("\x1e"):
        parts = rec.strip("\n").split("\x1f")
        if len(parts) == 3:
            out[parts[0]] = (parts[1], parts[2])
    return out


def files_of(d: Path, shas: list[str]) -> dict[str, list[str]]:
    """The files each commit changed (merge commits give none)."""
    if not shas:
        return {}
    out: dict[str, list[str]] = {}
    sha = None
    for line in _git(d, "diff-tree", "-r", "--root", "--name-only", "--stdin", stdin="\n".join(shas) + "\n").splitlines():
        if re.fullmatch(r"[0-9a-f]{40}", line):
            sha = line
            out.setdefault(sha, [])
        elif sha and line:
            out[sha].append(line)
    return out


def prepare(d: Path, repo: str, piece: str, name: str, head: str, live: str | None, events: list[dict],
            tasks: dict[str, TaskInfo]) -> Release:
    """What the deploy would release of ``repo`` at ``head``: its version (the tag head carries, or the next patch on
    the line its version file says) and its work since the release before it (or since what runs live, for a piece's
    first). Its notes are read apart (read_notes): the session writes them."""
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
    # Why: the work is what the release brings to what runs. A release before it that runs, or that failed after it
    # (its tag past what runs), starts it; an old tag behind what runs (a publish to PyPI, made before releases were
    # deploys) doesn't, or a first release would list every task since that tag
    if previous and live and _ancestor(d, since, live):
        since = live
    found = commits(d, since, head)
    owner = owners(events, repo)
    files = files_of(d, [s for s, merge in found if not merge])
    work = work_of(found, owner, tasks, files, core=piece == version_rule.CORE)
    return Release(repo, piece, name, version, previous, again=bool(here), work=work, commit=head if here else "",
                   head=head, since=since)


def write_material(rel: Release, d: Path, folder: Path) -> Path:
    """The release's material file, written fresh (the work as it is now)."""
    folder.mkdir(parents=True, exist_ok=True)
    path = rel.material_file(folder)
    text = material(rel, d, messages_of(d, rel.since, rel.head), rel.notes_file(folder))
    path.write_text(text, encoding="utf-8")
    return path


def read_notes(rel: Release, folder: Path) -> list[Change] | None:
    """The notes the session wrote for this release at this commit (None: not yet). Raises ReleaseError when they
    don't parse."""
    path = rel.notes_file(folder)
    if not path.exists():
        return None
    try:
        return parse_notes(path.read_text(encoding="utf-8"), rel.core)
    except ReleaseError as e:
        raise ReleaseError(f"its notes ({path}): {e}") from e


# ------------------------------------------------------------------------------------------- making a release


def cut(d: Path, branch: str, rel: Release, head: str, failed: Iterable[str] = (), at: datetime | None = None) -> str:
    """Make ``rel`` in the checkout ``d``: its CHANGELOG.md entry committed alone on ``branch`` (which must still be at
    ``head``), and its tag on that commit. Returns the release commit.

    Why plumbing (a temporary index, commit-tree, a compare-and-swap of the branch) and not ``git commit``: env0 is
    Michel's working checkout, whose other edits and staged files must stay as they are, and the release commit
    changes one file the deploy itself writes, so no check has anything to run on it. When the checkout has the
    branch out, its CHANGELOG.md follows the new commit."""
    at = at or datetime.now().astimezone()
    if rel.notes is None:
        raise ReleaseError(f"{d.name}'s release notes aren't written: run the dry run and write them.")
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
