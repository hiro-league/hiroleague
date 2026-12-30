r"""hiro-work deploy: the deploy (hiro-docs standards/workflow.md, "The deploy").

One run, started when Michel says, ships everything committed since the last one:

    hiro-work deploy [repo ...] [--dry-run]
    hiro-work deploy <app> ... --rebuild [--dry-run]
    hiro-work deploy --stop [--force]

1. The plan: for each repo, what GitHub lacks (origin's branch..dev/main) and what live lacks (what runs..dev/main),
   shown before anything moves. What runs is read where it runs, not from the server's bare repo, which a push moves
   even when the deploy behind it fails: an app's running container says the commit its image is built from (the
   label deploy.sh gives it), the core's current release folder names its commit, aicam is ~/aicam's commit and
   hiro-docs is its bare repo (its push is its deploy). A repo whose GitHub or server has commits this PC lacks stops
   the whole deploy here: nothing is ever forced.
2. No question: the go is Michel's word in the session that starts it (workflow/deploy.md).
   The releases, shown with it (release.py): each repo it will put live gets its next patch (or is the release its
   commit carries already), with its notes; it stops when a release isn't newer than what runs, an app would be
   built with a newer Hiro League than the core that will run, or a release's notes aren't written (the session that
   runs the deploy writes them, from the material the dry run puts beside them: release.py, changelog-guide.md), and
   it names the apps behind the kits.
3. Release: one release commit per repo released (its notes, at the top of its CHANGELOG.md) on env0's dev/main,
   tagged; the plan is read again from them. Every tag is made before anything is built, and pushed with its code.
4. Push: every repo with new commits to GitHub, side by side (a plain push, which git refuses unless it fast-forwards),
   its release tag with it.
5. Deploy: the core first when live lacks something (its own hook: `git push server dev:main`), then the apps and aicam
   side by side (`git push server main`; aicam: then `git -C ~/aicam pull --ff-only` on Simone, and which service may
   need a restart: the deploy never restarts one). A repo whose bare repo already has the commit but doesn't run it
   (its last deploy failed) is deployed again by running its post-receive hook on Simone, as the push would have. A
   repo that runs its latest but whose last deploy failed (aicam's pull went in, then its check said no) is deployed
   again too, so its check runs again: the deploys' own events say how each repo's last deploy ended. A packaged app
   there is only checked again (Facts.check_only): Simone's core installs no version it runs already. Each deploy's
   own safety (database copies, migration trials, going back by itself) is the hook's, untouched here. A failed core
   deploy stops the apps. A packaged app (apps.toml's deploy = "package": CodeHiro) has no hook: the deploy builds its
   wheel on the PC from the commit, runs its checks there, and hands it to Simone's core (`hiro extension upgrade`),
   whose upgrade copies its data, tries it on a copy, checks its health and goes back by itself.
6. Verify each (it answers; no new errors in its log since its deploy started), then one report, and one release
   event per release (CodeHiro's Releases), marked failed unless it went live.
7. Each plan phase Merged whose every merged task's work now runs live moves to Live in CodeHiro (plan.went_live).

An app behind the kits takes them at its own next deploy: a kit change never rebuilds the apps by itself
(workflow/versioning.md). `--rebuild` asks it for the apps named: an app that runs its latest already has its hook run
again on Simone (the "again" path), so its image is built anew with the kits in Simone's ~/hiroleague. It is the same
release deployed again (no new number, no new notes), its release event saying what it is now built with, so it is no
longer listed as behind. Those kits must be the core's that runs (or the core deploys first in the same run, which
brings ~/hiroleague to it); a commit that carries no release tag is no release to deploy again. The core may be named
beside the apps; aicam, hiro-docs and a packaged app have no image to rebuild.

Without --dry-run, it runs in a tab of the one Windows Terminal window "hiro-deploy", which Michel watches; the call
that opens it waits until the deploy has started, or says why it didn't (another deploy runs). A deploy that went live
closes its tab after 5 minutes; a failed one stays. One deploy at a time: the lock (C:\hiro\run\deploy.lock) names its
process and task, and a lock whose process is gone is taken over. `--stop` ends the running deploy cleanly (its events,
its lock); it refuses to cut off a push or a deploy unless --force.

Every step is timed into C:\hiro\logs\events.jsonl (task "deploy-<time>", kind "deploy"), and the
window's whole output is kept in C:\hiro\logs\deploy\<task>.log.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import apps as appfile
import hiro_work as hw
import release
import version_rule
from stages import Stages

# How each repo goes live (the standard's table). hiro-docs goes to Simone's ~/hiro-docs.git (its dev as that repo's
# main), which CodeHiro reads for its Workflow Docs; publishing its site (dev merged into main, then the mintdocs
# policy script) stays a step of its own.
CORE, APP, PACKAGE, AICAM, DOCS = "core", "app", "package", "aicam", "docs"
DEPLOY = {"hiroleague": CORE, **{a.repo: PACKAGE if a.deploy == "package" else APP for a in appfile.APPS},
          "aicam": AICAM, "hiro-docs": DOCS}
# Kinds whose push has no deploy hook: a push git took is the deploy
NO_HOOK = (AICAM, DOCS)
# Where each deploy is checked on Simone (127.0.0.1 there): the core's /status, each app's /api/health
CORE_HEALTH = "http://127.0.0.1:18080/status"
# /status answers only a call with the live workspace's control token (new at each start), handed to curl on its
# standard input: never a command's argument on Simone (safety.md). The token is in the core's data folder,
# <home>/data, which Michel reads through the core's group (Ground B, phase 13); a core still under his own account
# keeps it in his ~/.local/share/hiro until `sudo hiro service install` moves it.
CORE_TOKEN = "workspaces/default/run/control.token"
CORE_HEALTH_CURL = ("printf 'header = \"Authorization: Bearer %s\"\\n' "
                    f"\"$(cat /opt/hiroleague/data/{CORE_TOKEN} 2>/dev/null || cat ~/.local/share/hiro/{CORE_TOKEN} "
                    "2>/dev/null)\" "
                    f"| curl -fsS --max-time 5 -K - {CORE_HEALTH}")
# What runs: the core's release folder (<time>-<commit>, deploy/deploy.sh) behind this link; each app's container (named
# as its repo, compose.yaml) runs an image labelled with its commit (the build kit's and CodeHiro's Dockerfile)
CORE_CURRENT = "/opt/hiroleague/current"
REVISION_LABEL = "org.opencontainers.image.revision"
APPS_HOME = "/opt/hiroleague/apps"  # each app the core installed, in a folder named by its key
# Kinds whose deploy builds and starts something, so what runs can lag what was sent
BUILT = (CORE, APP, PACKAGE)
APP_PORT = {a.repo: a.live_port for a in appfile.APPS}  # apps.toml
APP_KEY = {a.repo: a.name for a in appfile.APPS}  # its key in the core
# What people call each released piece, and its kind for the version rule
NAME = {"hiroleague": "Hiro League", **{a.repo: a.title for a in appfile.APPS}}
PIECE = {CORE: version_rule.CORE, APP: version_rule.APP, PACKAGE: version_rule.APP}
# A packaged app: its version is the version rule's (a dev build names its commit), and the core's install row says it
CORE_HIRO = f"{CORE_CURRENT}/bin/hiro"
HANDED = "~/.cache/hiro-deploy"  # where its wheels wait on Simone for the core's upgrade, removed after it
# Where the core's packages wait on Simone for its deploy (deploy/deploy.sh takes them into the release by commit)
CORE_HANDED = f"{HANDED}/hiroleague"
SERVER = "simone"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", SERVER]
# Log lines that count as an error after a deploy
ERROR_RE = re.compile(r"\b(ERROR|CRITICAL)\b|Traceback \(most recent call last\)")
# A page's report (the backend kit's page_problems.py) that it couldn't get one of the UI's built files, in the words of
# Chrome, of Firefox, and of Vite for a page's CSS. The file's name goes into a command on Simone: plain names only
PAGE_FILE_RE = re.compile(
    r"\.page: Page \S+ (?:stopped working|had an error): \w*Error: (?:Failed to fetch dynamically imported module:"
    r"|error loading dynamically imported module:|Unable to preload CSS for) "
    r"\S*/_app/immutable/((?:[\w-]+/)+[\w.-]+\.(?:js|css))(?![\w./-])", re.ASCII)
# Camera addresses are redacted from anything shown (working rules, LAN only)
CAMERA_URL_RE = re.compile(r"\b(rtsps?|rtmp)://\S+")
# aicam: a changed top folder -> what to restart for it (compose.yaml's services; host/ and ha/ have their own steps)
AICAM_RESTART = {
    "netmon": "docker compose up -d netmon netprobe camwatch dhcplog",
    "dhcp": "docker compose up -d dhcp", "adguard": "docker compose up -d adguard",
    "caddy": "docker compose up -d caddy (or a Caddy reload)", "mosquitto": "docker compose up -d mosquitto",
    "piper": "docker compose up -d piper", "talker": "docker compose up -d talker",
    "frigate": "docker compose up -d frigate (then Frigate's two patches: CLAUDE.md rule 7)",
    "wakeword": "docker compose up -d wakeword", "toon": "docker compose up -d toon",
    "compose.yaml": "docker compose up -d <the services whose block changed>",
    "host": "sudo ~/aicam/host/install.sh, then ~/aicam/host/check.sh",
    "ha": "Home Assistant: Michel's call (CLAUDE.md rule 4)",
}


# ------------------------------------------------------------------------------------------------- the pure parts


@dataclass
class Facts:
    """What the PC, GitHub and Simone hold for one repo, read before anything moves."""
    repo: str
    head: str                                   # env0's dev/main
    github: str | None = None                   # origin's same branch (None: not there yet)
    live: str | None = None                     # what runs (None: no server for this repo, nothing deployed yet, or
                                                # it can't be told: live_unknown)
    server: str | None = None                   # the server's bare repo's main: what was last pushed there
    live_unknown: str = ""                      # why what runs can't be told (deployed again, to be sure)
    github_lacks: list[str] = field(default_factory=list)   # "sha subject" lines, newest first
    live_lacks: list[str] = field(default_factory=list)
    github_ahead: bool = False                  # GitHub has commits dev/main lacks
    live_ahead: bool = False                    # the server has commits dev/main lacks
    server_ahead: bool = False                  # aicam: Simone's bare repo has commits dev/main lacks
    live_dirty: int = 0                         # aicam: uncommitted files in ~/aicam
    last_failed: bool = False                   # it runs dev/main, but its last deploy failed: deployed again
    rebuild: bool = False                       # an app whose rebuild was asked (--rebuild): deployed again even
                                                # when it runs its latest, its image built with Simone's kits
    uninstalled: bool = False                   # an app that isn't on Simone yet: a packaged one its core hasn't
                                                # installed, or one with no `server` remote. Its first setup is by
                                                # hand, never a deploy
    error: str = ""                             # couldn't be read
    tag: str = ""                               # the release tag head carries, pushed with it
    core: str = ""                              # a packaged app: the core's commit its package is built with, the
                                                # one that runs once the deploy ends (make_releases pins it)

    @property
    def check_only(self) -> bool:
        """A packaged app that runs dev/main already, whose last deploy failed: it is installed, so its check said no.
        Only the check runs again. A fix: it was deployed again like the others, but Simone's core refuses a version
        that isn't newer than the one it runs, so a release marked failed by mistake (MoneyHiro 0.1.4) stayed so."""
        return DEPLOY.get(self.repo) == PACKAGE and self.last_failed and not self.live_lacks


def problems(f: Facts) -> list[str]:
    """Why a repo can't move. Any of these stops the whole deploy before anything moves: never forced."""
    out = []
    if f.error:
        out.append(f.error)
    if f.github_ahead:
        out.append("GitHub has commits this PC lacks: pull them into env0 first")
    if f.live_ahead or f.server_ahead:
        out.append("the server has commits this PC lacks: bring them to the PC first (they'd be lost otherwise)")
    if f.live_dirty:
        out.append(f"~/aicam has {f.live_dirty} uncommitted file(s) on Simone: commit them there first "
                   "(aicam's CLAUDE.md, rule 2)")
    return out


@dataclass
class Plan:
    push: list[str]                  # to GitHub, side by side
    first: list[str]                 # deployed alone, first (the core)
    then: list[str]                  # deployed side by side after it (apps, aicam)
    stops: dict[str, list[str]]      # repo -> why the deploy can't go
    # Deployed again: the bare repo has the commit already (a push would carry nothing and run no hook), but it
    # doesn't run it
    again: list[str] = field(default_factory=list)

    @property
    def deploys(self) -> list[str]:
        return self.first + self.then

    @property
    def empty(self) -> bool:
        return not (self.push or self.deploys)


def choose(names: list[str]) -> list[str]:
    """The repos a deploy covers, in the standard's order (the core first): the ones named, or every repo."""
    if not names:
        return list(hw.REPOS)
    unknown = [n for n in names if n not in hw.REPOS]
    if unknown:
        raise hw.Stop(f"Unknown repo(s): {', '.join(unknown)}. Repos: {', '.join(hw.REPOS)}.")
    return [r for r in hw.REPOS if r in names]


def ask_rebuild(facts: list[Facts], named: list[str]) -> None:
    """Mark the apps a rebuild was asked for (--rebuild); refuses in words what has no image to rebuild."""
    check_rebuild_names(named)
    for f in facts:
        f.rebuild = DEPLOY.get(f.repo) == APP


def check_rebuild_names(named: list[str]) -> None:
    """The names --rebuild is given, refused in words when one has no image to rebuild. Checked before the deploy's
    window opens too (cmd_deploy): a fix, a wrong name was said only after STARTED was logged."""
    if not named:
        raise hw.Stop("--rebuild names the apps to build again: hiro-work deploy <app> ... --rebuild")
    others = [r for r in named if r != "hiroleague" and DEPLOY.get(r) != APP]
    if others:
        raise hw.Stop(f"{', '.join(others)}: no image to rebuild (--rebuild is for the apps Simone builds; the core "
                      "may be named beside them)")
    if not any(DEPLOY.get(r) == APP for r in named):
        raise hw.Stop("--rebuild names no app: hiro-work deploy <app> ... --rebuild")


def make_plan(facts: list[Facts]) -> Plan:
    """What moves: GitHub gets every repo it lacks commits of; the core deploys first when live lacks something,
    then the other deploys side by side."""
    stops = {f.repo: p for f in facts if (p := problems(f))}
    push = [f.repo for f in facts if f.github_lacks]
    moves = [f for f in facts if (f.live_lacks or f.live_unknown or f.last_failed or f.rebuild) and f.repo in DEPLOY
             and not f.uninstalled]
    live = [f.repo for f in moves]
    again = [f.repo for f in moves if DEPLOY[f.repo] in (CORE, APP) and f.server == f.head]
    return Plan(push=push, first=[r for r in live if DEPLOY[r] == CORE],
                then=[r for r in live if DEPLOY[r] != CORE], stops=stops, again=again)


def runs_commit(kind: str, raw: str) -> str | None:
    """The commit (maybe abbreviated) in what Simone says runs, or the release tag that names it: the core's current
    release folder (/opt/hiroleague/releases/<time>-<version>-<commit>), an app's container label, a packaged app's
    version (a dev build's 0.2.1.dev3+g<commit>; a release's 0.2.0+b1, read as its tag v0.2.0, which the caller's
    rev-parse turns into the commit). None when it names none."""
    raw = raw.strip()
    if kind == CORE:
        m = re.search(r"-([0-9a-f]{7,40})/?$", raw)
        return m.group(1) if m else None
    if kind == PACKAGE:
        m = re.search(r"\+g([0-9a-f]{7,40})$", raw)
        if m:
            return m.group(1)
        # A release names no commit, only its version: its tag does (without this, every deploy after a packaged
        # app's first release found what runs unknown and deployed it again)
        m = re.fullmatch(r"(\d+\.\d+\.\d+)\+b\d+", raw)
        return version_rule.PIECES[PIECE[PACKAGE]].tag_prefix + m.group(1) if m else None
    return raw if re.fullmatch(r"[0-9a-f]{7,40}", raw) else None


def release_of(d: Path, piece: str, commit: str) -> str:
    """The version the deploy builds ``commit`` with (the version rule, the commit alone): a release when it carries
    its tag, else a dev build of the next patch that names the commit."""
    try:
        return version_rule.of(d, piece, commit, edits=False).carried
    except version_rule.VersionError as exc:
        raise hw.Stop(str(exc)) from exc


def handed_over(output: str, version: str) -> bool:
    """The core's upgrade said the new version runs ("CodeHiro runs 0.1.523+g1a2b3c4d5.")."""
    return re.search(r"\sruns " + re.escape(version) + r"\.?\s*$", output, re.M) is not None


def deployed(repo: str, output: str) -> bool:
    """A hook's own last word: the core says "hiroleague: deployed <release>", an app "<app>: deployed". A post-receive
    hook can't fail the push, so its output is the only way to know."""
    if DEPLOY.get(repo) == CORE:
        return re.search(r"^(remote:\s*)?hiroleague: deployed \S", output, re.M) is not None
    return re.search(rf"^(remote:\s*)?{re.escape(repo)}: deployed\s*$", output, re.M) is not None


def redact(line: str) -> str:
    return CAMERA_URL_RE.sub(r"\1://<redacted>", line)


def error_lines(log: str, limit: int = 5, others: frozenset[str] = frozenset()) -> tuple[int, list[str]]:
    """The error lines in a log: how many, and the first few, camera addresses redacted. ``others``: built files of
    another release (others_files); a page's line about one of them isn't this release's error."""
    hits = [redact(ln.strip()) for ln in log.splitlines() if ERROR_RE.search(ln) and page_file(ln) not in others]
    return len(hits), hits[:limit]


def page_file(line: str) -> str | None:
    """The built file (under _app/immutable/) a page says it couldn't get, when the line is that report."""
    m = PAGE_FILE_RE.search(line)
    return m[1] if m else None


def others_files(repo: str, files: list[str]) -> frozenset[str]:
    """Of the built files pages couldn't get, those of another release: the release that runs neither has the file nor
    names it anywhere in its built UI, so only a tab opened on another version can have asked for it.
    A fix: a tab still open on 0.1.3 asked for a page's file as MoneyHiro 0.1.4 went live, and 0.1.4 was marked failed
    for it. A file the release names but lacks is its own fault, and one it has did fail to load: both count, as does
    everything when Simone can't say. Asked on the disk, since an app answers a missing file with its page, not a 404."""
    if not files:
        return frozenset()
    script = ('[ -d "$ui/_app/immutable" ] || exit 1; '
              f"for f in {' '.join(files)}; do "
              '[ -e "$ui/_app/immutable/$f" ] && continue; '
              'grep -rqF -e "${f##*/}" "$ui"; [ $? -eq 1 ] && echo "$f"; done; exit 0')
    if DEPLOY[repo] == PACKAGE:
        cmd = f"ui=$(echo {APPS_HOME}/{APP_KEY[repo]}/current/tools/*/lib/python*/site-packages/*/static); {script}"
    else:
        cmd = f"docker exec {repo} sh -c {shlex.quote(f'ui=/app/static; {script}')}"
    try:
        res = subprocess.run([*SSH, cmd], capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=60)
    except subprocess.TimeoutExpired:
        return frozenset()
    return frozenset(res.stdout.split()) & frozenset(files) if res.returncode == 0 else frozenset()


def service_of(repo: str) -> str | None:
    """The systemd service a repo's deploy restarts on Simone: the core's, or a packaged app's (hiro-<key>, the core
    names it so); none for an app in a container, aicam or the docs."""
    if DEPLOY.get(repo) == CORE:
        return "hiro"
    if DEPLOY.get(repo) == PACKAGE:
        return f"hiro-{APP_KEY[repo].replace('.', '-')}"
    return None


def journal_since(service: str, since: int, errors_only: bool = False) -> str:
    """A shell command for a service's journal since a time, one JSON object a line, each with its run's id.
    ``errors_only``: a long span (a release that has run for hours), so only the lines that can hold an error come, and
    the cut at 2000 can't drop one behind the pages' requests (a message that isn't UTF-8 comes as bytes: kept)."""
    pick = r""" | grep -E 'ERROR|CRITICAL|Traceback|"MESSAGE":\['""" if errors_only else ""
    return (f"journalctl -u {service} --since @{since} --no-pager -o json"
            f" --output-fields=MESSAGE,_SYSTEMD_INVOCATION_ID,INVOCATION_ID 2>/dev/null{pick} | tail -n 2000")


def new_run_lines(journal: list[str], old_run: str) -> str:
    """The journal's lines less the run that was stopped for the deploy (``old_run``, its systemd invocation id).
    A fix: counted from the deploy's start, the window held the old release's own words as it stopped (0.3.22's uvicorn
    lifespan CancelledError traceback), and 0.3.23 was marked failed for them. Its lines are told by their run's id, not
    by time or words, so every line of the new release counts, a run restarted after a crash included. With no old run
    known, nothing is left out; a line that isn't JSON is kept as it reads."""
    kept = []
    for line in journal:
        try:
            entry = json.loads(line)
        except ValueError:
            kept.append(line)
            continue
        if not isinstance(entry, dict):
            kept.append(line)
            continue
        # A service's own line carries _SYSTEMD_INVOCATION_ID; systemd's line about it ("Stopping...", "Failed with
        # result...") carries INVOCATION_ID
        run = entry.get("_SYSTEMD_INVOCATION_ID") or entry.get("INVOCATION_ID") or ""
        if old_run and run == old_run:
            continue
        message = entry.get("MESSAGE") or ""
        if isinstance(message, list):  # journald writes a message that isn't UTF-8 as its bytes
            message = bytes(message).decode("utf-8", errors="replace")
        kept.append(str(message))
    return "\n".join(kept)


def running_run(service: str) -> str:
    """The systemd invocation id of the service's run now, read before the deploy restarts it; empty when it can't be
    read or nothing runs (then the verify leaves no line out)."""
    try:
        res = subprocess.run([*SSH, f"systemctl show -p InvocationID --value {service}"], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=60)
    except subprocess.TimeoutExpired:
        return ""
    run = res.stdout.strip()
    return run if res.returncode == 0 and re.fullmatch(r"[0-9a-f]{32}", run) else ""


def started_at(service: str) -> int:
    """When the service's run now started, in epoch seconds. Stops the check when it can't be read: with no start, a
    release's errors could be missed."""
    try:
        res = subprocess.run([*SSH, f'date -d "$(systemctl show -p ActiveEnterTimestamp --value {service})" +%s'],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except subprocess.TimeoutExpired as e:
        raise hw.Stop(f"when {service} started can't be read: Simone didn't answer") from e
    # An empty time (a service that doesn't run) is today's midnight to `date`: the health check says it is down
    if res.returncode != 0 or not res.stdout.strip().isdigit():
        raise hw.Stop(f"when {service} started can't be read: {res.stderr.strip()[-200:] or 'no answer'}")
    return int(res.stdout)


def restart_hints(changed: list[str]) -> list[str]:
    """aicam: what may need a restart (or another step) for the files a pull brought, by their top folder."""
    tops = sorted({path.split("/", 1)[0] for path in changed if path})
    return [f"{top}: {AICAM_RESTART[top]}" for top in tops if top in AICAM_RESTART]


def iso(at: float) -> str:
    """Epoch seconds as hiro-work's events say a time."""
    return datetime.fromtimestamp(at).astimezone().isoformat(timespec="seconds")


def task_id(now: datetime) -> str:
    return "deploy-" + now.strftime("%Y%m%d-%H%M%S")


# --------------------------------------------------------------------------------------------------- output


class Out:
    """Every line on screen and in the deploy's log, whole lines even from threads."""

    def __init__(self, log: Path | None):
        self.log, self.lock = log, threading.Lock()
        if log:
            log.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, msg: str = "") -> None:
        with self.lock:
            print(msg, flush=True)
            if self.log:
                with open(self.log, "a", encoding="utf-8") as f:
                    f.write(msg + "\n")


@contextlib.contextmanager
def timed(out: Out, task: str, name: str, repo: str | None = None, log: Path | None = None):
    """One timed step, as hiro-work's own (start and end events), printed through the deploy's output. ``log``: its
    own log, whose last lines go with a failed end (CodeHiro's Work area shows them)."""
    label = name + (f" [{repo}]" if repo else "")
    out(f"> {label}")
    hw.event(task=task, env=0, repo=repo, step=name, phase="start", **({"log": str(log)} if log else {}))
    t = time.monotonic()
    try:
        yield
    except BaseException as e:
        s = round(time.monotonic() - t, 1)
        hw.event(task=task, env=0, repo=repo, step=name, phase="end", ok=False, seconds=s, error=str(e)[:300],
                 tail=hw.tail(log))
        out(f"x {label} failed after {s} s: {e}")
        raise
    s = round(time.monotonic() - t, 1)
    hw.event(task=task, env=0, repo=repo, step=name, phase="end", ok=True, seconds=s)
    out(f"  {label} done in {s} s")


# ------------------------------------------------------------------------------------------- reading the state


def bare_name(repo: str) -> str | None:
    """The server's bare repo for a repo (its `server` remote, simone:<name>.git), or None when it has none."""
    url = hw.git(hw.repo_dir(0, repo), "remote", "get-url", "server", check=False)
    m = re.match(rf"^{SERVER}:(?:~/)?([\w.-]+?)(?:\.git)?$", url.strip())
    return m.group(1) if m else None


def read_server(repos: list[str]) -> dict[str, str]:
    """One ssh call: each bare repo's main, what runs ("<repo>-runs": the core's current release, each app's container
    label; "none" when there is none), and ~/aicam's commit and uncommitted files."""
    lines = []
    for repo in repos:
        if DEPLOY.get(repo) == PACKAGE:
            # No bare repo: its version as the core's install row says it ("none": not installed by the core)
            pick = (f"import json,sys; d=json.load(sys.stdin); print(next((r['version'] for r in d['installs'] "
                    f"if r['key']=='{APP_KEY[repo]}'), 'none'))")
            lines.append(f'echo "{repo}-runs $({CORE_HIRO} extension list --json 2>/dev/null | python3 -c "{pick}" '
                         '2>/dev/null || echo none)"')
            continue
        name = bare_name(repo) if repo in DEPLOY else None
        if name:
            lines.append(f'echo "{repo} $(git --git-dir="$HOME/{name}.git" rev-parse -q --verify refs/heads/main '
                         '|| echo none)"')
        if name and DEPLOY[repo] == CORE:
            lines.append(f'echo "{repo}-runs $(readlink {CORE_CURRENT} || echo none)"')
        elif name and DEPLOY[repo] == APP:
            lines.append(f'echo "{repo}-runs $(docker inspect -f \'{{{{index .Config.Labels "{REVISION_LABEL}"}}}}\' '
                         f'{repo} 2>/dev/null || echo none)"')
    if any(DEPLOY.get(r) in (APP, PACKAGE) for r in repos):
        # The core an app will run beside, and the checkout its image takes the kits from (build-kit/deploy.sh)
        if "hiroleague" not in repos:
            lines.append(f'echo "hiroleague-runs $(readlink {CORE_CURRENT} || echo none)"')
        lines.append('echo "hiroleague-checkout $(git -C "$HOME/hiroleague" rev-parse -q --verify HEAD || echo none)"')
    if "aicam" in repos:
        lines += ['echo "aicam-live $(git -C "$HOME/aicam" rev-parse HEAD)"',
                  'echo "aicam-dirty $(git -C "$HOME/aicam" status --porcelain | wc -l)"']
    if not lines:
        return {}
    out = subprocess.run([*SSH, "\n".join(lines)], capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=60)
    if out.returncode != 0:
        raise hw.Stop(f"Simone didn't answer over ssh: {(out.stderr or out.stdout).strip()[-500:]}")
    return dict(ln.split(" ", 1) for ln in out.stdout.splitlines() if " " in ln)


def has(d: Path, sha: str) -> bool:
    return subprocess.run(["git", "-C", str(d), "cat-file", "-e", f"{sha}^{{commit}}"],
                          capture_output=True).returncode == 0


def ancestor(d: Path, a: str, b: str) -> bool:
    return subprocess.run(["git", "-C", str(d), "merge-base", "--is-ancestor", a, b],
                          capture_output=True).returncode == 0


def lacks(d: Path, since: str | None, head: str) -> list[str]:
    rng = head if since is None else f"{since}..{head}"
    return [ln for ln in hw.git(d, "log", "--format=%h %s", rng).splitlines() if ln]


def empty_github(d: Path) -> bool:
    """True when GitHub answers and holds no branch yet: a new app's repo, made empty before its first deploy, which
    then lacks every commit (its fetch of main fails, which is no reason to stop the deploy)."""
    heads = subprocess.run(["git", "-C", str(d), "ls-remote", "--heads", "origin"], capture_output=True, text=True)
    return heads.returncode == 0 and not heads.stdout.strip()


def read_facts(repo: str, server: dict[str, str], failed: bool = False) -> Facts:
    """A repo's facts: GitHub fetched again (the standard: fetch before deploying), the server as read; ``failed``:
    its last deploy failed (last_failed)."""
    d, main = hw.repo_dir(0, repo), hw.main_of(repo)
    head = hw.git(d, "rev-parse", main)
    f = Facts(repo=repo, head=head)
    fetched = subprocess.run(["git", "-C", str(d), "fetch", "-q", "origin", main], capture_output=True, text=True)
    if fetched.returncode != 0 and not empty_github(d):
        f.error = f"GitHub couldn't be read: {fetched.stderr.strip()[-200:]}"
        return f
    f.github = hw.git(d, "rev-parse", "-q", "--verify", f"refs/remotes/origin/{main}", check=False) or None
    f.github_ahead = bool(f.github) and not ancestor(d, f.github, head)
    if not f.github_ahead:
        f.github_lacks = lacks(d, f.github, head)
    if repo not in DEPLOY:
        return f
    if DEPLOY[repo] == APP and repo not in server:
        # No `server` remote (read_server asked nothing of it): the app is being built and has no place on Simone
        # yet. Without this, every deploy tried to push it there and failed
        f.uninstalled = True
        return f
    bare = server.get(repo, "none").strip()
    f.server = None if bare == "none" else bare
    kind = DEPLOY[repo]
    if kind == AICAM:
        f.live = server.get("aicam-live", "").strip() or None
        f.live_dirty = int(server.get("aicam-dirty", "0").strip() or 0)
    elif kind == DOCS:
        f.live = f.server  # its push is its deploy
    if kind != DOCS:
        f.server_ahead = bool(f.server) and not (has(d, f.server) and ancestor(d, f.server, head))
    if kind in BUILT:
        raw = server.get(f"{repo}-runs", "none").strip()
        if kind == PACKAGE and raw == "none":
            f.uninstalled = True
            return f
        short = runs_commit(kind, raw)
        if short:
            # The PC knows every commit that ever ran (the deploy pushes from here); one it doesn't know is left to
            # the check below, which stops the deploy
            f.live = hw.git(d, "rev-parse", "-q", "--verify", f"{short}^{{commit}}", check=False) or short
        elif f.server:  # pushed before, yet nothing says what runs: deploy it again to be sure
            f.live_unknown = ("its container doesn't say its commit (its image is older than the label)"
                              if kind == APP and raw != "none" else "nothing runs it" if raw == "none"
                              else f"what runs doesn't name a commit ({raw[:60]})")
    if f.live_unknown:
        return f
    if f.live and not (has(d, f.live) and ancestor(d, f.live, head)):
        f.live_ahead = True
    elif not f.live_ahead:
        f.live_lacks = lacks(d, f.live, head)
    # Why: a deploy can fail after what runs moved (aicam's pull went in, then its check found a file left over), so
    # what runs looks up to date and nothing would ever check it again; it isn't live until a deploy ends well
    f.last_failed = failed and f.live == head
    return f


def last_failed(repos: list[str]) -> set[str]:
    """The repos whose last deploy failed (its deploy or its check said no), from the deploys' own events: CodeHiro
    counts a repo live only once a deploy of it ends well, so the next deploy deploys these again."""
    import json

    last: dict[str, str] = {}          # repo -> its last deploy's task
    bad: set[tuple[str, str]] = set()  # (task, repo) whose deploy or check failed
    if hw.EVENTS.exists():
        with open(hw.EVENTS, encoding="utf-8") as f:
            for line in f:
                if '"deploy-' not in line:
                    continue
                with contextlib.suppress(ValueError):  # a line cut short by a crash is no deploy's word
                    e = json.loads(line)
                    task, repo = str(e.get("task") or ""), e.get("repo")
                    if (task.startswith("deploy-") and repo in repos and e.get("phase") == "end"
                            and e.get("step") in ("deploy", "verify")):
                        last[repo] = task
                        if e.get("ok") is False:
                            bad.add((task, repo))
    return {repo for repo, task in last.items() if (task, repo) in bad}


def gather(repos: list[str]) -> tuple[list[Facts], dict[str, str]]:
    """Each repo's facts, and what Simone said (the releases read the core's there)."""
    server = read_server(repos)
    failed = last_failed(repos)
    with ThreadPoolExecutor(max_workers=len(repos)) as pool:
        return list(pool.map(lambda r: read_facts(r, server, r in failed), repos)), server


# ------------------------------------------------------------------------------------------------ the releases

# Where each release's material (what its notes are written from) and its notes (what the session wrote) are kept
NOTES = hw.LOGS / "releases"


@dataclass
class Releasing:
    """What a deploy releases (release.py): each repo's release, why it would stop, the Hiro League release that runs
    once it ends and where its kits last changed, and the apps built with older kits."""
    releases: dict[str, release.Release] = field(default_factory=dict)
    stops: dict[str, list[str]] = field(default_factory=dict)
    core: str | None = None    # None: the core that will run is no release (one deployed before versioning)
    kits: str | None = None
    core_commit: str = ""      # that core's commit: the one that runs, or the core's release commit once made
    behind: list[tuple[str, str | None]] = field(default_factory=list)  # (app, the release it is built with)

    def stop(self, repo: str, why: str) -> None:
        self.stops.setdefault(repo, []).append(why)


def tagged(d: Path, piece: str, commit: str | None) -> str | None:
    """The release a commit is (the tag it carries), or None: no commit, or one no release tag names."""
    if not commit:
        return None
    v = version_rule.of(d, piece, commit, edits=False)
    return v.release if v.build is not None else None


def last_built_with(events: list[dict], repo: str) -> str | None:
    """What an app runs built with: the Hiro League release its last good release event says (None: none yet)."""
    said = [e for e in events if e.get("step") == "release" and e.get("repo") == repo and not e.get("failed")]
    return said[-1].get("built_with") if said else None


def core_live(facts: list[Facts], server: dict[str, str]) -> str | None:
    """The commit of the core that runs now, from its facts or, when the deploy doesn't cover it, from Simone."""
    f = next((f for f in facts if f.repo == "hiroleague"), None)
    if f:
        return f.live
    short = runs_commit(CORE, server.get("hiroleague-runs", "none"))
    return hw.git(hw.repo_dir(0, "hiroleague"), "rev-parse", "-q", "--verify", f"{short}^{{commit}}",
                  check=False) or None if short else None


def app_built_with(rels: Releasing, repo: str, server: dict[str, str]) -> str | None:
    """The Hiro League release an app released now will be built with (its numbers; a dev build counts as the patch
    it leads to): the core released with it, else what its build takes the kits from: Simone's ~/hiroleague for an
    image, the core that runs for a package. Stops the deploy when it can't be told."""
    core_dir = hw.repo_dir(0, "hiroleague")
    if "hiroleague" in rels.releases:
        return rels.releases["hiroleague"].version.release
    if DEPLOY[repo] == PACKAGE:
        # The fix: a package took the kits from env0's checkout as it stood at the build; another task's merge moved
        # it past the core's release while a deploy ran, and CodeHiro's package asked for a core newer than the one
        # that went live (deploy-20261213-203323). It is built with the core that runs (build_package checks out
        # rels.core_commit); kit changes in env0 that core lacks wait for the core's own deploy.
        if rels.core is None:
            rels.stop(repo, "the core that will run is no release, so its package can't say which core it needs")
            return None
        if version_rule.kits_of(core_dir) != rels.kits:
            rels.stop(repo, f"env0's hiroleague has kit changes the core that runs ({rels.core}) lacks: deploy the "
                            "core with it")
            return None
        return rels.core
    rev = server.get("hiroleague-checkout", "none").strip()
    try:
        return version_rule.of(core_dir, version_rule.CORE, rev, edits=False).release
    except version_rule.VersionError:
        rels.stop(repo, f"the Hiro League it would be built with can't be told (Simone's ~/hiroleague: {rev[:12]})")
        return None


def plan_releases(facts: list[Facts], plan: Plan, server: dict[str, str]) -> Releasing:
    """Each repo the deploy puts live, released: its version and work (release.prepare), its material written and its
    notes read (NOTES), and the stops: a release not newer than what runs, notes not written or malformed, an app
    built with a newer Hiro League than the core that will run."""
    rels = Releasing()
    events, tasks = release.read_events(hw.EVENTS), release.read_tasks(hw.TASKS)
    core_dir = hw.repo_dir(0, "hiroleague")
    for f in facts:
        kind = DEPLOY.get(f.repo)
        if f.repo not in plan.deploys or kind not in BUILT:
            continue
        d = hw.repo_dir(0, f.repo)
        try:
            rel = release.prepare(d, f.repo, PIECE[kind], NAME[f.repo], f.head, f.live, events, tasks)
            runs = tagged(d, PIECE[kind], f.live)
        except (release.ReleaseError, version_rule.VersionError) as e:
            rels.stop(f.repo, f"its release can't be worked out: {e}")
            continue
        if not rel.again and not release.newer(rel.version.release, runs):
            rels.stop(f.repo, f"its release {rel.version.release} isn't newer than the {runs} that runs: is the line "
                              "in its version file right?")
        rels.releases[f.repo] = rel
        if rel.again:  # its notes are the ones its first deploy recorded
            rel.notes = release.said_before(events, f.repo, rel.version.release)
            continue
        try:
            release.write_material(rel, d, NOTES)
            rel.notes = release.read_notes(rel, NOTES)
        except (release.ReleaseError, OSError) as e:
            rels.stop(f.repo, str(e))
            continue
        if rel.notes is None:
            rels.stop(f.repo, f"its release notes aren't written: the session writes {rel.notes_file(NOTES).name} "
                              f"from {rel.material_file(NOTES).name} ({NOTES}), as {release.GUIDE.name} says; "
                              f"read {release.STANDARD} first")
    try:
        if core := rels.releases.get("hiroleague"):
            rels.core = core.version.release
            # Its first release: everything is new, the kits too
            rels.kits = core.kits = version_rule.kits_of(core_dir, core.commit or next(
                f.head for f in facts if f.repo == "hiroleague")) or core.version.release
        elif live := core_live(facts, server):
            rels.core, rels.kits = tagged(core_dir, version_rule.CORE, live), version_rule.kits_of(core_dir, live)
            rels.core_commit = live
    except version_rule.VersionError as e:
        rels.stop("hiroleague", f"where its kits last changed can't be told: {e}")
    checked = {f.repo for f in facts if f.check_only}
    for repo, rel in rels.releases.items():
        if rel.piece != version_rule.APP:
            continue
        if rel.again and repo in checked:  # nothing is built: it keeps what its build recorded, whatever core runs now
            rel.built_with = release.built_before(events, repo, rel.version.release)
            continue
        rel.built_with = app_built_with(rels, repo, server)
        if release.newer(rel.built_with, rels.core):
            rels.stop(repo, f"it would be built with Hiro League {rel.built_with}, newer than the core that will run "
                            f"({rels.core or 'one from before versioning'}): deploy the core with it")
    for f in facts:
        if f.rebuild:
            rebuild_stops(rels, f, facts, plan, server)
    for app in hw.KIT_READERS:
        was = last_built_with(events, app)
        if app not in rels.releases and rels.kits and (was is None or release.newer(rels.kits, was)):
            rels.behind.append((app, was))
    return rels


def rebuild_stops(rels: Releasing, f: Facts, facts: list[Facts], plan: Plan, server: dict[str, str]) -> None:
    """Why a rebuild asked for can't go. Its image takes the kits from Simone's ~/hiroleague, so the core must run
    those kits already, or deploy first in this run (its deploy brings ~/hiroleague to it); and the same commit is the
    same release deployed again, so it must carry its release tag (an app with new commits is released as usual, and
    the stop for a release not newer than what runs holds for it)."""
    rel = rels.releases.get(f.repo)
    if rel is not None and not f.live_lacks and not rel.again:
        rels.stop(f.repo, "a rebuild deploys the release it runs again, but its commit carries no release tag: deploy "
                          "it without --rebuild, as a release")
    if "hiroleague" in plan.deploys:
        return
    core_dir = hw.repo_dir(0, "hiroleague")
    checkout = server.get("hiroleague-checkout", "none").strip()
    live = core_live(facts, server)
    known = live and checkout != "none" and all(
        hw.git(core_dir, "rev-parse", "-q", "--verify", f"{c}^{{commit}}", check=False) for c in (live, checkout))
    if known and not hw.git(core_dir, "diff", "--name-only", live, checkout, "--", *version_rule.KIT_SPEC):
        return
    differs = "runs other kits" if known else "can't be compared with it"
    rels.stop(f.repo, f"a rebuild takes the kits from Simone's ~/hiroleague ({checkout[:8]}), and the core that runs "
                      f"({live[:8] if live else 'unknown'}) {differs}: deploy the core first (hiro-work deploy "
                      "hiroleague), or name it beside the app")


def make_releases(out: Out, task: str, facts: list[Facts], rels: Releasing) -> None:
    """Every release of the deploy made before anything is built: its release commit (CHANGELOG.md) on env0's
    dev/main and its tag (release.cut), and the repo's facts moved to it, so the plan read again pushes and deploys
    it. A release whose commit carries its tag already (the same commit deployed again) only goes with its tag."""
    events = release.read_events(hw.EVENTS)
    by = {f.repo: f for f in facts}
    for repo, rel in rels.releases.items():
        f = by[repo]
        f.tag = rel.tag
        if rel.again:
            out(f"{repo}  release {rel.said}: the same commit again ({rel.tag})")
            continue
        with timed(out, task, "release commit", repo):
            try:
                commit = release.cut(hw.repo_dir(0, repo), hw.main_of(repo), rel, f.head,
                                     release.failed_versions(events, repo))
            except release.ReleaseError as e:
                raise hw.Stop(f"{repo}: {e}") from e
        made = f"{commit[:9]} " + release.SUBJECT.format(name=rel.name, version=rel.version.release,
                                                         build=rel.version.build)
        f.github_lacks.insert(0, made)
        f.live_lacks.insert(0, made)
        f.head = commit
        out(f"{repo}  released {rel.said}: {rel.tag} on {commit[:9]}")
    if "hiroleague" in rels.releases:
        rels.core_commit = by["hiroleague"].head
    for f in facts:  # each package is built with that core's commit, whatever env0's checkout does meanwhile
        if DEPLOY.get(f.repo) == PACKAGE:
            f.core = rels.core_commit


def record_releases(out: Out, task: str, facts: list[Facts], plan: Plan, rels: Releasing,
                    results: list[Result]) -> None:
    """One release event per release (CodeHiro's Releases), failed unless its repo now runs it: a deploy that failed,
    went back, or never came to it."""
    good = runs_head(facts, plan, results)
    for repo, rel in rels.releases.items():
        failed = repo not in good
        hw.event(task=task, env=0, repo=repo, step="release", phase="end", ok=not failed,
                 **release.event_fields(rel, failed))
        out(f"  {repo:11} {rel.said}" + (" FAILED: it keeps its tag; a fix takes the next patch" if failed else ""))


# --------------------------------------------------------------------------------------------- showing the plan


def show(out: Out, facts: list[Facts], plan: Plan, rels: Releasing | None = None) -> None:
    rels = rels or Releasing()
    for f in facts:
        where = "GitHub only" if f.repo not in DEPLOY else ("live: " + (
            f.live[:8] if f.live else "unknown" if f.live_unknown else "nothing yet"))
        if f.repo in DEPLOY and DEPLOY[f.repo] in BUILT and f.server and f.server != f.live:
            where += f"; Simone's repo: {f.server[:8]}"
        out(f"{f.repo}  ({hw.main_of(f.repo)} {f.head[:8]}; {where})")
        for why in plan.stops.get(f.repo, []):
            out(f"  x {why}")
        if f.live_unknown:
            out(f"  ! {f.live_unknown}: deployed again")
        elif f.check_only:
            out("  ! it runs its latest, but its last deploy's check failed: checked again, nothing is installed")
        elif f.last_failed:
            out("  ! it runs its latest, but its last deploy failed (its deploy or its check): deployed again")
        elif f.rebuild and not f.live_lacks:
            out("  ! rebuild asked: it runs its latest, so its hook runs again and its image is built with the kits "
                "in Simone's ~/hiroleague (the same release)")
        elif f.repo in plan.again:
            out(f"  ! its last deploy didn't go live (Simone's repo has {f.server[:8]}, it runs "
                f"{f.live[:8] if f.live else 'nothing'}): deployed again")
        if f.github_lacks:
            out(f"  GitHub lacks {len(f.github_lacks)}:")
            out("\n".join(f"    {c}" for c in f.github_lacks[:15]))
        if f.live_lacks:
            out(f"  live lacks {len(f.live_lacks)}:")
            out("\n".join(f"    {c}" for c in f.live_lacks[:15]))
        if len(f.live_lacks) > 15 or len(f.github_lacks) > 15:
            out("    ...")
        if f.uninstalled:
            out("  ! Simone's core hasn't installed it: its first install is by hand (it moves its data in), "
                "then deploys upgrade it" if DEPLOY[f.repo] == PACKAGE else
                "  ! not on Simone yet (no `server` remote): its first setup is by hand (hiro-docs "
                "standards/new-extension.md, §4), then deploys put it live")
        if not (f.github_lacks or f.live_lacks or f.live_unknown or f.last_failed or f.rebuild
                or plan.stops.get(f.repo)):
            out("  up to date")
        if rel := rels.releases.get(f.repo):
            mark = {"major": ", a new major", "minor": ", a new minor"}.get(rel.moved, "")
            out(f"  release: {rel.said}{mark}" + (" again (the same commit)" if rel.again else "")
                + (f"; built with Hiro League {rel.built_with}" if rel.built_with else "")
                + (f"; its kits last changed in {rel.kits}" if rel.kits else ""))
            if rel.notes is not None or not rel.again:
                out("\n".join(f"    {line}" for line in release.lines(rel)))
        for why in rels.stops.get(f.repo, []):
            out(f"  x {why}")
        for line in copy_list_changes(f):
            out(line)
    out("")
    out("Plan:")
    out("  1. push to GitHub, side by side: " + (", ".join(plan.push) or "nothing"))
    def named(repos: list[str]) -> str:
        checked = {f.repo for f in facts if f.check_only}
        return ", ".join(r + (" (again)" if r in plan.again else " (its check only)" if r in checked else "")
                         for r in repos)

    out("  2. deploy first: " + (named(plan.first) or "(the core has nothing new)"))
    out("  3. then deploy side by side: " + (named(plan.then) or "nothing"))
    out("  4. verify each deploy, then one report")
    if rels.releases:
        out("  releases (tagged before anything is built): " + ", ".join(r.said for r in rels.releases.values()))
    if rels.kits:
        out(f"  Hiro League that runs after it: {rels.core or 'one from before versioning'}, its kits last changed in "
            f"{rels.kits}")
    if rels.behind:
        out("  behind (built with older kits; each takes them at its next deploy): " + ", ".join(
            f"{app} ({f'built with {was}' if was else 'built before versioning'})" for app, was in rels.behind))


def copy_list_changes(f: Facts) -> list[str]:
    """How the repo's copy list (data.toml: what a test environment's copy of its data holds) changes from what runs
    live to what ships, in words; a change that widens what live gives the copies is marked as Michel's to approve
    (workflow.md, "Data and real systems")."""
    if f.repo not in DEPLOY or not f.live_lacks:
        return []
    d = hw.repo_dir(0, f.repo)
    group = hw.data.copylist.CORE if f.repo == hw.data.copylist.CORE_REPO else f.repo

    def at(rev: str | None) -> hw.data.copylist.CopyList | None:
        if rev is None:
            return None
        text = hw.git(d, "show", f"{rev}:{hw.data.copylist.FILE}", check=False)
        return hw.data.copylist.parse(text, group) if text else None

    try:
        new, old = at(f.head), at(f.live)
    except hw.data.copylist.ListError as e:
        return [f"  copy list: can't be read ({e})"]
    if new is None:
        return []
    found = hw.data.copylist.changes(old, new)
    if not found:
        return []
    widens = sum(w for _, w in found)
    head = f"new, {len(new.items)} item(s)" if old is None else f"{len(found)} change(s)"
    lines = [f"  copy list {head}" + (f", {widens} widening what live gives the copies (Michel's OK)" if widens else "")]
    shown = [(t, w) for t, w in found if w] if old is None else found  # a new list: only what live now gives
    lines += [f"    {text}{'   <- widens' if w else ''}" for text, w in shown[:20]]
    if len(shown) > 20:
        lines.append("    ...")
    return lines


# ---------------------------------------------------------------------------------------------- moving things


@dataclass
class Result:
    repo: str
    pushed: int = 0
    deployed: bool | None = None     # None: not deployed by this deploy
    answers: bool | None = None
    errors: int = 0
    error_samples: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    failed: str = ""


def stream(out: Out, args: list[str], cwd: Path | None, repo: str, log: Path,
           on_line: Callable[[str], None] | None = None, env: dict[str, str] | None = None) -> tuple[int, str]:
    """A command's output, live with the repo's name before each line, and kept in its own log. ``on_line`` reads
    each line as it comes (a deploy's stages); ``env``, the command's environment when not this process's."""
    log.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", env=env)
    lines = []
    with open(log, "w", encoding="utf-8") as f:
        for line in proc.stdout:
            line = line.rstrip()
            if not line:
                continue
            lines.append(line)
            f.write(line + "\n")
            out(f"  {repo:10} | {redact(line)}")
            if on_line:
                on_line(line)
    return proc.wait(), "\n".join(lines)


def push_github(out: Out, task: str, f: Facts, r: Result) -> None:
    main = hw.main_of(f.repo)
    log = hw.LOGS / "deploy" / f"{task}-{f.repo}-github.log"
    with timed(out, task, "push github", f.repo, log):
        code, text = stream(out, ["git", "-C", str(hw.repo_dir(0, f.repo)), "push", "origin", f"{main}:{main}",
                                  *tag_ref(f)], None, f.repo, log)
        if code != 0:
            raise hw.Stop(f"git refused the push to GitHub (never forced): {text[-300:]}")
    r.pushed = len(f.github_lacks)
    hw.record_commits(task, 0, f.repo, f.github, f.head, "push")


def tag_ref(f: Facts) -> list[str]:
    """The release tag a push carries with the code (none: the repo isn't released by this deploy)."""
    return [f"refs/tags/{f.tag}"] if f.tag else []


def again_script(f: Facts) -> str:
    """Runs the repo's post-receive hook on Simone as a push of its main would, for a commit the bare repo already
    has (a push would carry nothing, so git would run no hook): it checks the commit out and runs the deploy."""
    return (f'cd "$HOME/{bare_name(f.repo)}.git" && '
            f"printf '%s %s refs/heads/main\\n' {f.server} {f.server} | hooks/post-receive")


def _writable_then_again(func: Callable[..., object], path: str, exc: BaseException) -> None:
    """rmtree's retry for a read-only file (git's and npm's), which Windows won't delete."""
    if isinstance(exc, FileNotFoundError):
        return
    os.chmod(path, 0o700)
    func(path)


def core_python() -> Path:
    """env0's core Python: build-kit/package.py needs the SDK's manifest model."""
    venv = hw.repo_dir(0, "hiroleague") / "hiroserver" / ".venv"
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def passed_already(f: Facts) -> set[str]:
    """The folders of a packaged app ("backend", "frontend") whose every check passed already on exactly what the deploy
    ships: the app's commit beside the core it is built with. The repo's own check says it, from what each environment's
    last passes were on. No answer is no: the deploy then runs the check itself."""
    d = hw.repo_dir(0, f.repo)
    if not (d / "scripts" / "check.sh").exists():
        return set()
    asked = subprocess.run([hw.bash(), "-lc", f"./scripts/check.sh --passed={f.head}:{f.core}"], cwd=d,
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    if asked.returncode != 0:
        return set()
    said = [line.split("\t") for line in asked.stdout.splitlines() if line.count("\t") == 2]
    return {folder for _, folder, _ in said} - {folder for how, folder, _ in said if how != "passed"}


def build_package(out: Out, f: Facts, log: Path) -> tuple[list[Path], str]:
    """A packaged app's wheels, built on the PC from the commit the deploy ships. Its checks (ruff, the tests, the
    dashboard's check) run on that same tree first, but for those that passed on exactly it (passed_already). Returns
    the wheels (the app's first) and its version. The app's tree is a copy, and beside it a checkout of the core it is
    built with (f.core: the core that runs once the deploy ends), so its paths to ../../hiroleague (the kits, the UI
    kit, the shared ruff rules) find that core, never env0's checkout, which another task's merge can move while the
    deploy runs."""
    import tarfile

    if not f.core:
        raise hw.Stop("the core its package is built with isn't known: nothing was sent to Simone")
    work, core_dir = hw.env_dir(0) / f".deploy-{f.repo}", hw.repo_dir(0, "hiroleague")
    app, core = work / f.repo, work / "hiroleague"
    hw.git(core_dir, "worktree", "remove", "--force", str(core), check=False)  # one a deploy cut off left
    if work.exists():
        shutil.rmtree(work, onexc=_writable_then_again)
    work.mkdir(parents=True)
    d = hw.repo_dir(0, f.repo)
    archive = subprocess.run(["git", "-C", str(d), "archive", "--format=tar", f.head], capture_output=True, check=True)
    with tarfile.open(fileobj=__import__("io").BytesIO(archive.stdout)) as tar:
        tar.extractall(app, filter="data")
    # A checkout, not a copy: package.py reads the release the kits come from in its git (the tag f.core carries)
    hw.git(core_dir, "worktree", "add", "--force", "--detach", str(core), f.core)
    try:
        return _build_package(out, f, log, app, core, work / "dist")
    finally:
        hw.git(core_dir, "worktree", "remove", "--force", str(core), check=False)


def _build_package(out: Out, f: Facts, log: Path, app: Path, core: Path, dist: Path) -> tuple[list[Path], str]:
    """build_package's checks and build, in the app's copy beside the core's checkout."""
    d = hw.repo_dir(0, f.repo)
    pyproject = app / "backend" / "pyproject.toml"
    project = pyproject.read_text(encoding="utf-8")
    version = release_of(d, version_rule.APP, f.head)
    passed = passed_already(f)

    def run(what: str, args: list[str], cwd: Path | None, env: dict[str, str] | None = None) -> None:
        out(f"  {f.repo:10} | {what}")
        code, said = stream(out, args, cwd, f.repo, log.with_name(f"{log.stem}-{what.split()[-1]}.log"), env=env)
        if code != 0:
            raise hw.Stop(f"{what} failed: nothing was sent to Simone ({said[-300:]})")

    def check(what: str, args: list[str], folder: str) -> None:
        if folder in passed:
            out(f"  {f.repo:10} | {what}: skipped, it already passed on exactly this code")
        else:
            run(what, args, app / folder)

    # The commit as it is: its tests pin the version pyproject.toml says, so they run before the stamp
    check("ruff", ["uv", "run", "--frozen", "ruff", "check", "src", "tests"], "backend")
    check("the tests", ["uv", "run", "--frozen", "pytest", "-q", "-p", "no:cacheprovider"], "backend")
    pyproject.write_text(version_rule.stamp(project, version), encoding="utf-8", newline="")
    # env0's Python, with the pinned core's SDK and commons ahead of env0's (the manifest it writes is the one the
    # core that runs reads)
    pinned = os.pathsep.join(str(core / "hiroserver" / p / "src") for p in ("hiro-channel-sdk", "hiro-commons"))
    run("the package", [str(core_python()), str(core / "build-kit" / "package.py"), str(app), "--out", str(dist)],
        None, {**os.environ, "PYTHONPATH": pinned})
    check("the dashboard's check", [shutil.which("npm") or "npm", "run", "check"], "frontend")  # after npm ci
    wheels = sorted(dist.glob("*.whl"), key=lambda w: not w.name.startswith(f"{f.repo}-"))
    return wheels, version


def hand_core(out: Out, f: Facts, log: Path) -> str:
    """The core's packages, built on the PC from the commit the deploy ships (build-kit/package.py --core: its admin
    pages, every wheel stamped with its release), copied to Simone where its deploy (deploy/deploy.sh) installs them
    and keeps them in the release. Returns the release they carry."""
    d = hw.repo_dir(0, f.repo)
    dist = hw.env_dir(0) / ".deploy-hiroleague"
    if dist.exists():
        shutil.rmtree(dist, onexc=_writable_then_again)
    out(f"  {f.repo:10} | the core's packages")
    code, said = stream(out, [str(core_python()), str(d / "build-kit" / "package.py"), "--core", "--rev", f.head,
                              "--out", str(dist)], d, f.repo, log.with_name(f"{log.stem}-packages.log"))
    if code != 0:
        raise hw.Stop(f"the core's packages couldn't be built: nothing was sent to Simone ({said[-300:]})")
    release = (dist / "VERSION").read_text(encoding="utf-8").strip()
    there = f"{CORE_HANDED}/{f.head}"
    code, text = stream(out, [*SSH, f"rm -rf {there} && mkdir -p {there}"], None, f.repo, log)
    if code == 0:
        code, text = stream(out, ["scp", "-q", "-o", "BatchMode=yes", *map(str, sorted(dist.iterdir())),
                                  f"{SERVER}:{there[2:]}/"], None, f.repo, log)
    shutil.rmtree(dist, onexc=_writable_then_again)
    if code != 0:
        raise hw.Stop(f"the core's packages couldn't be copied to Simone: {text[-300:]}")
    out(f"  {f.repo:10} | handed over the core's packages: {release}")
    return release


def hand_over(out: Out, task: str, f: Facts, log: Path) -> str:
    """Build the packaged app's wheels on the PC, copy them to Simone, and have Simone's core upgrade it to them; its
    upgrade copies the data, tries it on a copy, checks the new version answers and goes back by itself. Returns the
    core's words."""
    wheels, version = build_package(out, f, log)
    there = f"{HANDED}/{task}"
    code, text = stream(out, [*SSH, f"mkdir -p {there}"], None, f.repo, log)
    if code == 0:
        code, text = stream(out, ["scp", "-q", "-o", "BatchMode=yes", *map(str, wheels), f"{SERVER}:{there[2:]}/"],
                            None, f.repo, log)
    if code != 0:
        raise hw.Stop(f"its wheels couldn't be copied to Simone: {text[-300:]}")
    upgrade = (f"{CORE_HIRO} extension upgrade {APP_KEY[f.repo]} {there}/{wheels[0].name}; rc=$?; "
               f"rm -rf {there}; exit $rc")
    code, text = stream(out, [*SSH, upgrade], None, f.repo, log)
    shutil.rmtree(hw.env_dir(0) / f".deploy-{f.repo}", onexc=_writable_then_again)
    if code != 0 or not handed_over(text, version):
        raise hw.Stop(f"Simone's core didn't upgrade it to {version} (its upgrade goes back by itself): {text[-300:]}")
    out(f"  {f.repo:10} | {f.repo}: deployed {version}")
    return text


def deploy(out: Out, task: str, f: Facts, r: Result, again: bool = False) -> None:
    """The repo's own deploy (its hook on Simone, run by the push, or by hand when the push would carry nothing),
    then the checks that it went live. A packaged app that runs this commit already is only checked."""
    if f.check_only:
        check_again(out, task, f, r)
        return
    d, main = hw.repo_dir(0, f.repo), hw.main_of(f.repo)
    since = int(time.time()) - 5  # Simone's log lines from here on are this deploy's (clocks within seconds)
    service = service_of(f.repo)
    old_run = running_run(service) if service else ""  # its lines in the window are the old release's, not counted
    log = hw.LOGS / "deploy" / f"{task}-{f.repo}-deploy.log"
    # Its stages (the checks, the build and the tests in it, the migrations' trial, the start), timed inside "deploy"
    # as the deploy's own lines name them
    stages = Stages(f.repo, lambda at, **e: hw.event(task=task, env=0, repo=f.repo, parent="deploy", at=iso(at), **e))
    try:
        with timed(out, task, "deploy", f.repo, log):
            if DEPLOY[f.repo] == PACKAGE:  # no hook: built here, handed to Simone's core
                went = False
                try:
                    text = hand_over(out, task, f, log)
                    went = True
                finally:
                    stages.close(went)
            else:
                went = False
                try:
                    if DEPLOY[f.repo] == CORE:  # its hook installs the packages built here, never its checkout
                        hand_core(out, f, log)
                    if again:
                        out(f"{f.repo} | Simone's repo has {f.server[:8]} already: running its hook again")
                        if f.tag:  # the build there reads its version from the tag: it goes first, alone
                            code, text = stream(out, ["git", "-C", str(d), "push", "server", *tag_ref(f)], None,
                                                f.repo, log)
                            if code != 0:
                                raise hw.Stop(f"git refused the release tag's push to Simone: {text[-300:]}")
                    cmd = ([*SSH, again_script(f)] if again
                           else ["git", "-C", str(d), "push", "server", f"{main}:main", *tag_ref(f)])
                    code, text = stream(out, cmd, None, f.repo, log, stages.line)
                    went = code == 0 and (DEPLOY[f.repo] in NO_HOOK or deployed(f.repo, text))
                finally:
                    stages.close(went)
                if code != 0 and not again:
                    raise hw.Stop(f"git refused the push to Simone (never forced): {text[-300:]}")
            if DEPLOY[f.repo] == AICAM:
                code, text = stream(out, [*SSH, "git -C ~/aicam pull --ff-only"], None, f.repo, log)
                if code != 0:
                    raise hw.Stop(f"~/aicam's pull failed: {text[-300:]}")
                changed = hw.git(d, "diff", "--name-only", f"{f.live}..{f.head}").splitlines() if f.live else []
                r.notes += [f"may need: {h}" for h in restart_hints(changed)]
            elif DEPLOY[f.repo] not in (DOCS, PACKAGE) and not deployed(f.repo, text):
                raise hw.Stop(f"its deploy didn't finish (log: {log}); its own way back ran if it got that far")
        r.deployed = True
        # What went live, from what ran before (CodeHiro names its tasks); when that couldn't be told, from what was
        # pushed before
        hw.record_commits(task, 0, f.repo, f.live or (f.server if f.live_unknown else None), f.head, "deploy")
    except hw.Stop as e:
        r.deployed, r.failed = False, str(e)
    with contextlib.suppress(hw.Stop):
        verify(out, task, f, r, since, old_run)


def check_again(out: Out, task: str, f: Facts, r: Result) -> None:
    """A packaged app that runs its latest and whose last deploy's check failed: the same check, on its log since the
    release that runs started. Nothing is built, installed or restarted."""
    r.deployed = True  # it runs already (Facts.check_only)
    r.notes.append("it ran this release already: only checked again, on its log since it started")
    try:
        since = started_at(service_of(f.repo) or "")
    except hw.Stop as e:
        r.failed = str(e)
        return
    with contextlib.suppress(hw.Stop):
        verify(out, task, f, r, since, errors_only=True)


def verify(out: Out, task: str, f: Facts, r: Result, since: int, old_run: str = "", errors_only: bool = False) -> None:
    """The standard's "Verify after a deploy": it answers, and its log shows no new errors. A service's log is the new
    release's only: the lines of the run that was stopped for the deploy (``old_run``) aren't its, nor is a page's that
    is still open on another version and asks for that version's files (others_files)."""
    kind = DEPLOY[f.repo]
    if kind == AICAM:
        script = 'git -C ~/aicam rev-parse HEAD; git -C ~/aicam status --porcelain | wc -l'
    elif kind == DOCS:
        script = f'git --git-dir="$HOME/{bare_name(f.repo)}.git" rev-parse refs/heads/main'
    elif kind == CORE:
        script = (f"{CORE_HEALTH_CURL} | grep -q '\"running\": *true' && echo ANSWERS || echo SILENT;"
                  f" {journal_since('hiro', since)}")
    else:
        # An app's own log: its container's (a new container, so the new release's only), or a packaged app's service's
        logs = (journal_since(service_of(f.repo) or "", since, errors_only) if kind == PACKAGE
                else f"docker logs --since {since} {f.repo} 2>&1 | tail -n 2000")
        script = (f"curl -fsS --max-time 5 http://127.0.0.1:{APP_PORT[f.repo]}/api/health >/dev/null && echo ANSWERS "
                  f"|| echo SILENT; {logs}")
    with timed(out, task, "verify", f.repo):
        res = subprocess.run([*SSH, script], capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=120)
        lines = res.stdout.splitlines()
        if kind == DOCS:
            r.answers = bool(lines) and lines[0].strip() == f.head
            if not r.answers:
                raise hw.Stop(f"Simone's {bare_name(f.repo)}.git isn't at the pushed commit")
            return
        if kind == AICAM:
            r.answers = bool(lines) and lines[0].strip() == f.head and lines[-1].strip() == "0"
            if not r.answers:
                raise hw.Stop("~/aicam isn't at the pushed commit, or has uncommitted files")
            return
        r.answers = bool(lines) and lines[0].strip() == "ANSWERS"
        log = new_run_lines(lines[1:], old_run) if kind in (CORE, PACKAGE) else "\n".join(lines[1:])
        others = frozenset()
        if kind != CORE:  # the core's own admin reports no page's problems to its log
            others = others_files(f.repo, sorted({name for ln in log.splitlines() if (name := page_file(ln))}))
        r.errors, r.error_samples = error_lines(log, others=others)
        if others:
            r.notes.append("not counted: a page still open on another version asked for what this release never had: "
                           + ", ".join(sorted(others)))
        if not r.answers:
            raise hw.Stop("it doesn't answer")
        if r.errors:
            raise hw.Stop(f"{r.errors} error line(s) in the new release's log since the deploy started")


def run_deploy(out: Out, task: str, facts: list[Facts], plan: Plan) -> list[Result]:
    by = {f.repo: f for f in facts}
    results = {f.repo: Result(f.repo) for f in facts if f.repo in plan.push or f.repo in plan.deploys}

    def push_one(repo: str) -> None:
        try:
            push_github(out, task, by[repo], results[repo])
        except hw.Stop as e:
            results[repo].failed = str(e)

    with timed(out, task, "push github"):
        with ThreadPoolExecutor(max_workers=max(1, len(plan.push))) as pool:
            list(pool.map(push_one, plan.push))
        failed = [r for r in plan.push if results[r].failed]
        if failed:
            raise hw.Stop("GitHub refused " + ", ".join(failed) + ": nothing is deployed (GitHub is never behind live)")
    for repo in plan.first:
        deploy(out, task, by[repo], results[repo], repo in plan.again)
        if not results[repo].deployed:
            out(f"x {repo} didn't deploy: the apps stay as they are")
            return list(results.values())
    if plan.then:
        with ThreadPoolExecutor(max_workers=len(plan.then)) as pool:
            list(pool.map(lambda repo: deploy(out, task, by[repo], results[repo], repo in plan.again), plan.then))
    return list(results.values())


def report(out: Out, task: str, results: list[Result], started: float) -> bool:
    out("")
    out(f"Deploy {task}: {round(time.monotonic() - started)} s")
    ok = True
    for r in results:
        parts = []
        if r.pushed:
            parts.append(f"GitHub +{r.pushed}")
        if r.deployed is not None:
            parts.append("deployed" if r.deployed else "NOT deployed")
        if r.answers is not None:
            parts.append("answers" if r.answers else "DOESN'T ANSWER")
        if r.errors:
            parts.append(f"{r.errors} new error line(s)")
        out(f"  {r.repo:11} " + ", ".join(parts or ["nothing done"]))
        if r.failed:
            out(f"    x {r.failed}")
        out("\n".join(f"    | {s}" for s in r.error_samples))
        out("\n".join(f"    {n}" for n in r.notes))
        ok = ok and not r.failed and r.deployed is not False and r.answers is not False and not r.errors
    out("All went live and answer." if ok else "Not everything went live cleanly: read the lines above.")
    out(f"Logs: {hw.LOGS / 'deploy'}")
    return ok


def live_drift(out: Out) -> None:
    """After the deploys: what live's data folders hold that no copy list covers (data.drift), said here and in a
    "copy-lists" event for Work › Sweep and Work › Data. Never a failure of the deploy: only a note."""
    limits: dict = {}
    try:
        found = hw.data.report_drift(hw, hw.data.load(hw.env_dir(0)), ("live",), limits=limits)
    except Exception as e:  # noqa: BLE001 - a note, never the deploy's outcome (a list can't be read, ssh is down)
        out(f"Copy lists not compared with live: {e}")
        return
    out("Copy lists, live's data folders: " + ("every file is listed." if not found else "not listed (copied nowhere "
        "until it is): " + "; ".join(f"{f['group']}: {', '.join(f['names'])}" for f in found)))
    for line in hw.data.said_limits(limits):
        out(line)


# ---------------------------------------------------------------------------------------------- the command

LOCK = hw.RUN / "deploy.lock"
# How long the opening call waits for the window's deploy to say it started (or why it didn't)
WINDOW_WAIT_S = 30
# A deploy that went live leaves its tab open this long, then closes it; a failed one stays until closed
CLOSE_AFTER_S = 300
STARTED, REFUSED = "Deploy ", "Stopped: "
# Steps that change GitHub or Simone: --stop refuses to cut one off unless --force
MOVING_STEPS = ("push github", "deploy")


def alive(pid: int) -> bool:
    """Whether a process still runs (Windows: OpenProcess + GetExitCodeProcess; os.kill(pid, 0) would end it there)."""
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
    import ctypes

    k32 = ctypes.windll.kernel32
    handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        return bool(k32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
    finally:
        k32.CloseHandle(handle)


def lock_owner() -> tuple[int, str] | None:
    """The deploy holding the lock: its process and its task id (None: no lock, or one that can't be read)."""
    try:
        pid, _, task = LOCK.read_text(encoding="utf-8").strip().partition(" ")
        return int(pid), task
    except (OSError, ValueError):
        return None


@contextlib.contextmanager
def one_deploy(out: Out, task: str):
    """One deploy at a time. The lock names its owner (process and task), so a lock whose deploy is gone (a window
    closed, a process ended by hand) is taken over instead of refusing every deploy after it."""
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            owner = lock_owner()
            if owner and alive(owner[0]):
                raise hw.Stop(f"another deploy is running ({owner[1]}, process {owner[0]}): one at a time. "
                              "Wait for it, or end it with `hiro-work deploy --stop`.") from None
            out(f"(Taking over the lock left by {owner[1] if owner else 'a deploy'}, whose process is gone.)")
            if owner:
                end_left(owner[1], "its process was gone; the next deploy took over its lock")
            LOCK.unlink(missing_ok=True)
            continue
        os.write(fd, f"{os.getpid()} {task}".encode())
        os.close(fd)
        break
    try:
        yield
    finally:
        LOCK.unlink(missing_ok=True)


def events_of(task: str) -> list[dict]:
    """A task's events, in order."""
    import json

    if not hw.EVENTS.exists():
        return []
    out = []
    with open(hw.EVENTS, encoding="utf-8") as f:
        for line in f:
            if f'"{task}"' in line:
                with contextlib.suppress(ValueError):
                    e = json.loads(line)
                    if e.get("task") == task:
                        out.append(e)
    return out


def open_steps(task: str) -> list[dict]:
    """The steps a deploy started and hasn't ended (innermost last)."""
    started: dict[tuple, dict] = {}
    for e in events_of(task):
        key = (e.get("step"), e.get("repo"))
        if e.get("phase") == "start":
            started[key] = e
        elif e.get("phase") == "end":
            started.pop(key, None)
    return [e for k, e in started.items() if k[0] != "task"]


def end_left(task: str, why: str) -> None:
    """Close a deploy that ended without its own end event, so CodeHiro's Work area stops showing it running."""
    evs = events_of(task)
    if any(e.get("step") == "task" and e.get("phase") == "end" for e in evs):
        return
    for e in reversed(open_steps(task)):
        hw.event(task=task, env=0, repo=e.get("repo"), step=e["step"], phase="end", ok=False, error=why)
    hw.event(task=task, env=0, step="task", phase="end", ok=False, seconds=0, error=why)


def cmd_stop(force: bool) -> None:
    """End the running deploy: its process, its open steps and its end event, its lock."""
    owner = lock_owner()
    if not owner:
        hw.say("No deploy is running.")
        return
    pid, task = owner
    moving = [e for e in open_steps(task) if e.get("step") in MOVING_STEPS]
    if moving and alive(pid) and not force:
        where = ", ".join(f"{e['step']} [{e.get('repo')}]" for e in moving)
        raise hw.Stop(f"{task} is changing GitHub or Simone now ({where}). Stopping it there can leave a deploy half "
                      "done; wait for it, or add --force.")
    if alive(pid):
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    end_left(task, "stopped by hand (hiro-work deploy --stop)")
    LOCK.unlink(missing_ok=True)
    hw.say(f"Stopped {task}" + (f" during {', '.join(e['step'] for e in open_steps(task))}" if moving else "") + ".")


def open_window(a) -> None:
    """The deploy runs in a tab of the one 'hiro-deploy' window, which Michel watches, outside Claude. This call waits
    until that deploy has started, or says why it didn't, so nobody is told a deploy runs when it was refused."""
    task = task_id(datetime.now())
    log = hw.LOGS / "deploy" / f"{task}.log"
    args = [sys.executable, str(Path(hw.__file__).resolve()), "deploy", "--here", "--id", task, *a.repos,
            *(["--rebuild"] if a.rebuild else [])]
    # cmd /c: the tab ends with the deploy. Windows Terminal closes a tab whose program ended well and keeps one that
    # failed, so a failed deploy stays on screen.
    wt = [shutil.which("wt.exe") or "wt.exe", "-w", "hiro-deploy", "new-tab", "--title", f"deploy {task[-6:]}",
          "cmd", "/c", *args]
    subprocess.Popen(wt, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    deadline = time.monotonic() + WINDOW_WAIT_S
    while time.monotonic() < deadline:
        text = log.read_text(encoding="utf-8") if log.exists() else ""
        if REFUSED in text:
            raise hw.Stop(f"the deploy didn't start: {text.split(REFUSED, 1)[1].strip()}")
        if f"{STARTED}{task}" in text:
            hw.say(f"The deploy {task} is running in the 'hiro-deploy' window. Its log: {log}")
            return
        time.sleep(0.5)
    raise hw.Stop(f"the 'hiro-deploy' window didn't start the deploy within {WINDOW_WAIT_S} s; look at that window "
                  f"(its log would be {log}).")


def still_open(plan) -> list[str]:
    """Open tasks still working on a repo this deploy ships: their work isn't in it until they merge."""
    shipping = set(plan.push) | set(plan.first) | set(plan.then)
    return [f"{t.id} (env{t.env}, {t.title}): {', '.join(sorted(shipping & set(t.repos)))}"
            for t in hw.load_tasks() if t.state == "working" and shipping & set(t.repos)]


def show_open(out: Out, plan) -> None:
    lines = still_open(plan)
    if lines:
        out("\nStill working, not in this deploy: " + "; ".join(lines))
    # A plan that ships whole reaches main only when it lands: its branch's work isn't in this deploy
    import plan as plans

    if held := plans.unlanded():
        out("\nPlans not landed, not in this deploy: " + "; ".join(held))


def running_words(entry: dict) -> str:
    """One piece of the live core's running work in words (as the core's own running_work.describe says it): the app,
    or the core, what it is, its name, since when. Pure."""
    words = f"{'the core' if entry.get('who') == 'core' else entry.get('who')}: {entry.get('what')}"
    if entry.get("name"):
        words += f' "{entry["name"]}"'
    if since := entry.get("since"):
        at = datetime.fromisoformat(str(since).replace("Z", "+00:00")).astimezone()
        words += f", since {at.strftime('%a')} {at.strftime('%I:%M %p').lstrip('0')}"
    return words


def show_running(out: Out, plan: Plan) -> None:
    """What the live core runs now (Hiro's answers, the apps' asks), which its stop waits for, then cuts at the
    service's limit (Ground B, phase 12): said before a deploy that restarts the core. Never the deploy's outcome."""
    import json

    if "hiroleague" not in plan.deploys:
        return
    try:
        got = subprocess.run([*SSH, CORE_HEALTH_CURL], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=30)
        running = [e for e in json.loads(got.stdout).get("running_now") or [] if e.get("kind") != "job"]
    except Exception as e:  # noqa: BLE001 - a note, never the deploy's outcome (the core is down, ssh is down)
        out(f"\nWhat the live core runs now wasn't read: {e}")
        return
    out("\nRunning now on the live core: " + ("nothing." if not running else "; ".join(map(running_words, running))
        + ". Its stop lets this finish (35 s at most), then cuts it."))


def all_stops(plan: Plan, rels: Releasing) -> dict[str, list[str]]:
    """Why the deploy can't go: the plan's (what lacks what) and the releases'."""
    out = {r: list(w) for r, w in plan.stops.items()}
    for repo, why in rels.stops.items():
        out.setdefault(repo, []).extend(why)
    return out


def runs_head(facts: list[Facts], plan: Plan, results: list[Result]) -> set[str]:
    """The repos that run what the deploy read as env0's dev/main once it ends: each it deployed, that answers with no
    new error line; each it only pushed, pushed; each it had nothing to do for. A repo whose turn never came (the core
    failed first) or that failed isn't one."""
    by = {r.repo: r for r in results}
    out = set()
    for f in facts:
        r = by.get(f.repo)
        if f.repo in plan.deploys:
            good = r is not None and r.deployed is True and not r.failed and r.answers is not False and not r.errors
        elif f.repo in plan.push:
            good = r is not None and not r.failed
        else:
            good = True
        if good:
            out.add(f.repo)
    return out


def phases_live(out: Out, facts: list[Facts], plan: Plan, results: list[Result]) -> None:
    """Each plan phase whose merged work now runs live moves to Live in CodeHiro (plan.went_live)."""
    import plan as plans

    for line in plans.went_live({f.repo: f.head for f in facts}, runs_head(facts, plan, results)):
        out(line)


def cmd_deploy(a) -> None:
    if a.stop:
        cmd_stop(a.force)
        return
    repos = choose(a.repos)
    if a.rebuild:
        check_rebuild_names(a.repos)
    if not (a.dry_run or a.here):
        open_window(a)
        return
    task = a.id or task_id(datetime.now())
    out = Out(None if a.dry_run else hw.LOGS / "deploy" / f"{task}.log")
    started = time.monotonic()
    if a.dry_run:
        out(f"Deploy (dry run: nothing moves): {', '.join(repos)}" + (" (rebuild asked)" if a.rebuild else ""))
        facts, server = gather(repos)
        if a.rebuild:
            ask_rebuild(facts, a.repos)
        plan = make_plan(facts)
        rels = plan_releases(facts, plan, server)
        out("")
        show(out, facts, plan, rels)
        show_open(out, plan)
        show_running(out, plan)
        if stops := all_stops(plan, rels):
            out("\nThe deploy would stop here: " + "; ".join(f"{r}: {', '.join(w)}" for r, w in stops.items()))
        return
    # No question here: the go is Michel's word in the session that starts the deploy (workflow.md, "The deploy")
    ok = False
    try:
        with one_deploy(out, task):
            hw.event(task=task, env=0, step="task", phase="start", kind="deploy", repos=repos, title="Deploy")
            try:
                out(f"{STARTED}{task}: {', '.join(repos)}")
                with timed(out, task, "plan"):
                    facts, server = gather(repos)
                    if a.rebuild:
                        ask_rebuild(facts, a.repos)
                    plan = make_plan(facts)
                    rels = plan_releases(facts, plan, server)
                out("")
                show(out, facts, plan, rels)
                show_open(out, plan)
                show_running(out, plan)
                if stops := all_stops(plan, rels):
                    raise hw.Stop("nothing moved: " + "; ".join(f"{r}: {', '.join(w)}" for r, w in stops.items()))
                if plan.empty:
                    out("\nNothing to ship: GitHub has every commit, and each repo runs its latest.")
                    ok = True
                    phases_live(out, facts, plan, [])
                    return
                out("")
                # Every tag before anything is built; the plan read again pushes and deploys the release commits
                make_releases(out, task, facts, rels)
                plan = make_plan(facts)
                results: list[Result] = []
                try:
                    results = run_deploy(out, task, facts, plan)
                finally:
                    if rels.releases:
                        out("\nReleases:")
                        record_releases(out, task, facts, plan, rels, results)
                ok = report(out, task, results, started)
                phases_live(out, facts, plan, results)
                live_drift(out)
            finally:
                hw.event(task=task, env=0, step="task", phase="end", ok=ok,
                         seconds=round(time.monotonic() - started, 1))
    except hw.Stop as e:
        out(f"\n{REFUSED}{e}")
        raise
    if not ok:
        raise hw.Stop("the deploy finished with failures (above)")
    if a.id:  # in its tab: leave the report up a while, then close the tab
        out(f"\nThis tab closes in {CLOSE_AFTER_S // 60} minutes.")
        time.sleep(CLOSE_AFTER_S)


def add_parser(sub) -> None:
    t = sub.add_parser("deploy", help="the deploy: push and deploy what GitHub and live lack (when Michel says)")
    t.add_argument("repos", nargs="*", help="only these repos (none: every repo)")
    t.add_argument("--dry-run", action="store_true", help="show what lacks what and the plan; nothing moves")
    t.add_argument("--stop", action="store_true", help="end the running deploy (its events and lock too)")
    t.add_argument("--force", action="store_true", help="with --stop: even while it pushes or deploys")
    t.add_argument("--rebuild", action="store_true",
                   help="build the apps named again with the kits the core runs, even when they run their latest "
                        "(the same release deployed again; never by itself on a kit change)")
    t.add_argument("--here", action="store_true", help=argparse.SUPPRESS)  # the window's own run
    t.add_argument("--id", help=argparse.SUPPRESS)  # the window's run: the task the opening call named
