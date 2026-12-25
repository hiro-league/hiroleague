r"""The PC's helper for CodeHiro's environment cards (workflow.md, "See your change running").

A card's Up or Down goes to CodeHiro (POST /api/work/asks). This helper, running on the PC from logon, asks CodeHiro
every few seconds for what is waiting (GET /api/work/asks/next, with the Work key the sender uses) and runs each ask:

    up <env> [servers]     hiro-work up <env> [servers]
    down <env> [servers]   hiro-work down <env> [servers]
    refresh                hiro-work refresh-data --now          (env0: a new live copy, applied)
    fetch                  hiro-work refresh-data                (a new live copy, env0 unchanged)
    apply <stamp>          hiro-work refresh-data --apply <stamp>
    data <env> <source>    hiro-work data <env> <source>         (env1..env9: env0, vanilla, live, live:<stamp>)
    switch <env> ...       hiro-work switch <env> --preset <name> [--set system=mode ...] --restart
    preset-save <name>     hiro-work preset save <name> --preset <name> [--set ...]
    preset-remove <name>   hiro-work preset remove <name>

in a tab of the environment's own window (hiro-envN), so its output shows there; the servers' events then reach the
card. Work › Hiro-Audit's Run audit and the Claude usage page's two buttons are the other asks:

    audit                  claude "/hiro-doc-audit" in env0's hiro-docs, in a tab of the hiro-audit window
    usage                  python usage.py: this PC's Claude usage, collected and sent (no window)
    usage-analysis         claude "/hiro-usage-analysis", in a tab of the hiro-usage window

the first an interactive Claude session that audits what changed since the last run and records its report (audit.py);
Michel answers it there. The usage is also collected once a day by itself (usage.due), and the analysis is a Claude
session that reads the page's numbers and records what it writes (usage.py --show, --analysis). Only these pass, with an
environment 0 to 9 and the server names hiro-work knows; anything else is refused and logged. One helper at a time
(C:\hiro\run\relay.pid; a number another program took after a reboot doesn't count, other_helper). Its log is
C:\hiro\logs\relay.log, which says why a helper didn't start, and why it stopped. Standard library only.

It runs with no console (pythonw), so nothing it doesn't log is ever seen: each part of a round runs guarded
(Helper.part), and an error nobody expected is logged with its traceback, once until that part works again, while the
helper goes on; an exit is logged with its reason, and a crash in native code with its stack (faulthandler). A Windows
scheduled task for this user starts it every 10 minutes (--revive), so one that stopped all the same is back soon,
and CodeHiro's pages say when it hasn't asked for a while.

Every minute it also says which repos each environment has changed (hiro_work.changed_repos): a "changes" event for
each environment whose list differs from the last one said (all of them when it starts), so the card can dim a reserved repo
nothing has changed yet. The same event says what the environment holds that no task there owns
(hiro_work.leftovers: uncommitted files, a stray branch, commits off main), shown at the card's foot, and where
its data came from (data.read_source: the card's data row, with any secret its task needs that the PC's store lacks);
env0's also lists the live copies on the PC (data.live_copy_list: its Data menu) and each dev secret's state, by name
only (data.secret_states: Work › Data's Secrets).

Every 10 minutes it looks at env0's data folders for what no copy list covers (data.survey): a "copy-lists" event,
with each listed item's size, when that differs from the last one said and at least every hour, shown in Work › Sweep
and Work › Data. The lists are read again each time, so a merge's new lists count at once.

    pythonw relay.py              run (what the Startup shortcut starts)
    pythonw relay.py --revive     run unless a helper runs, saying nothing then (what the scheduled task starts)
    python relay.py --install     a shortcut in this Windows user's Startup folder ("Hiro League work relay": starts it
                                  at logon, no admin needed; Settings, Apps, Startup can switch it off) and the
                                  scheduled task of the same name (every 10 minutes); started now too
    python relay.py --uninstall   removes both and stops the helper
"""

from __future__ import annotations

import contextlib
import faulthandler
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hiro_work as hw  # noqa: E402
import ship  # noqa: E402
import usage  # noqa: E402

LAUNCHER = Path(r"C:\hiro\bin\hiro-work.cmd")
AUDIT_DIR = hw.ROOT / "env0" / "hiro-docs"  # where the audit's Claude session starts (the audit doc lives there)
LOG = hw.LOGS / "relay.log"
PID = hw.RUN / "relay.pid"
URL = ship.URL.rsplit("/events", 1)[0] + "/asks/next"  # http://code.hiro.local/api/work/asks/next
EVERY_S = 3
CHANGES_EVERY_S = 60  # how often each environment's changed repos are looked at
DRIFT_EVERY_S = 600  # how often env0's data folders are compared with the copy lists, and the daily usage looked at
DRIFT = ("unlisted", "undecided")  # what of env0's survey is said as soon as it changes
SIZES_EVERY_S = 3600  # how often env0's sizes are said when nothing else changed
REVIVE_EVERY_MIN = 10  # how often the scheduled task starts a helper that stopped
NAME = "Hiro League work relay"
SHORTCUT = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / (
    NAME + ".lnk")


class Refused(Exception):
    pass


def check_data(ask: dict) -> tuple[str, int, list[str]]:
    """A Data menu's ask: (verb, the environment whose window runs it, hiro-work's arguments)."""
    verb = ask.get("verb")
    if verb == "refresh":
        return verb, 0, ["refresh-data", "--now"]
    if verb == "fetch":
        return verb, 0, ["refresh-data"]
    if verb == "apply":
        stamp = ask.get("stamp")
        try:
            hw.data.stamp_time(str(stamp))
        except ValueError:
            raise Refused(f"no live copy {stamp!r}") from None
        return verb, 0, ["refresh-data", "--apply", str(stamp)]
    if verb in ("switch", "preset-save", "preset-remove"):
        sw = hw.switches
        name, preset = str(ask.get("name") or ""), str(ask.get("preset") or "")
        changes = ask.get("changes") or {}
        try:
            if not isinstance(changes, dict):
                raise sw.SwitchError("changes aren't systems and modes")
            sets = [f"{k}={v}" for k, v in sw.check_modes({str(k): str(v) for k, v in changes.items()}, "changes").items()]
            if verb == "preset-remove":
                return verb, 0, ["preset", "remove", sw.preset(name)["name"]]
            base = sw.preset(preset)["name"]
            if verb == "preset-save":
                if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ,+_-]{0,23}", name):
                    raise sw.SwitchError(f"not a preset's name: {name!r}")
                return verb, 0, ["preset", "save", name, "--preset", base, *[x for s in sets for x in ("--set", s)]]
        except sw.SwitchError as exc:
            raise Refused(str(exc)) from None
        env = ask.get("env")
        if not isinstance(env, int) or not env or env not in hw.ENVS:
            raise Refused(f"no environment {env!r} to switch (env1 to env9)")
        # Its sign-in, when the ask says one: on, off, or as a person of its family list (their id; hiro-work finds them)
        who: list[str] = []
        mode, person = ask.get("sign_in"), str(ask.get("person") or "")
        if mode in ("on", "off"):
            who = ["--sign-in", mode]
        elif mode == "as" and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", person):
            who = ["--as", person]
        elif mode is not None:
            raise Refused(f"no sign-in {mode!r} {person!r} (on, off, or as a person's id)")
        return verb, env, ["switch", str(env), "--preset", base, *[x for s in sets for x in ("--set", s)], *who,
                           "--restart"]
    env, source = ask.get("env"), str(ask.get("source") or "")
    if not isinstance(env, int) or not env or env not in hw.ENVS:
        raise Refused(f"no environment {env!r} for data (env1 to env9)")
    try:
        hw.data.parse_source(source)
    except ValueError as exc:
        raise Refused(str(exc)) from None
    return verb, env, ["data", str(env), source]


DATA_VERBS = ("refresh", "fetch", "apply", "data", "switch", "preset-save", "preset-remove")


def check(ask: dict) -> tuple[str, int, list[str]]:
    """The command an ask is for: (verb, env, servers). Anything but a known up or down is refused."""
    verb, env, names = ask.get("verb"), ask.get("env"), ask.get("servers") or []
    if verb not in ("up", "down"):
        raise Refused(f"not up or down: {verb!r}")
    if not isinstance(env, int) or env not in hw.ENVS:
        raise Refused(f"no environment {env!r}")
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise Refused(f"servers aren't names: {names!r}")
    known = set(hw.servers(env)) | set(hw.SERVED) | {"core"} | set(hw.PORT_ALIASES)
    unknown = [n for n in names if n not in known]
    if unknown:
        raise Refused(f"no server {', '.join(unknown)} in env{env}")
    return verb, env, names


def log(line: str) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now().isoformat(timespec='seconds')} {line}\n")


def claude() -> str:
    """Claude Code's command: on the PATH, else where its installer puts it (a logon process may lack the PATH)."""
    return shutil.which("claude") or str(Path.home() / ".local" / "bin" / "claude.exe")


def run_audit() -> bool:
    """The doc audit, in Claude: a tab that stays open after it (cmd /k), so Michel reads and answers its report."""
    log("runs: claude /hiro-doc-audit")
    wt = [shutil.which("wt.exe") or "wt.exe", "-w", "hiro-audit", "new-tab", "--title", "doc audit", "-d",
          str(AUDIT_DIR), "cmd", "/k", claude(), "/hiro-doc-audit"]
    subprocess.Popen(wt, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    return True


def collect_usage() -> bool:
    """This PC's Claude usage, collected and sent in the background (usage.py, its output in usage.log)."""
    log("runs: usage.py")
    out = open(hw.LOGS / "usage.log", "a", encoding="utf-8")  # noqa: SIM115 - the child keeps it
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen([sys.executable, str(Path(usage.__file__).resolve())], stdin=subprocess.DEVNULL, stdout=out,
                     stderr=subprocess.STDOUT, creationflags=flags if os.name == "nt" else 0)
    out.close()
    return True


def run_usage_analysis() -> bool:
    """The usage analysis, in Claude: a tab that stays open after it (cmd /k), where Michel reads it."""
    log("runs: claude /hiro-usage-analysis")
    wt = [shutil.which("wt.exe") or "wt.exe", "-w", "hiro-usage", "new-tab", "--title", "usage analysis", "-d",
          str(hw.ROOT), "cmd", "/k", claude(), "/hiro-usage-analysis"]
    subprocess.Popen(wt, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    return True


# Asks that carry nothing else: whatever else they hold is ignored
ALONE = {"audit": run_audit, "usage": collect_usage, "usage-analysis": run_usage_analysis}


def run(ask: dict) -> bool:
    if ask.get("verb") in ALONE:
        return ALONE[ask["verb"]]()
    try:
        if ask.get("verb") in DATA_VERBS:
            verb, env, args = check_data(ask)
            title = f"hiro-work {' '.join(args[:2])}"
        else:
            verb, env, names = check(ask)
            args = [verb, str(env), *names]
            title = f"hiro-work {verb}" + (f" {','.join(names)}" if names else "")
    except Refused as exc:
        log(f"refused: {exc}")
        return False
    log(f"runs: hiro-work {' '.join(args)}")
    # A tab of the environment's own window: the command's output stays there a minute, then the tab closes
    wt = [shutil.which("wt.exe") or "wt.exe", "-w", f"hiro-env{env}", "new-tab", "--title", title, "cmd", "/c",
          str(LAUNCHER), *args, "&", "timeout", "/t", "60"]
    subprocess.Popen(wt, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    return True


def fetch(key: str) -> list[dict]:
    """What CodeHiro holds for the PC; [] when it can't be reached (said once in the log until it answers again)."""
    req = urllib.request.Request(URL, headers={"X-Work-Key": key})
    with urllib.request.urlopen(req, timeout=10) as r:
        return list(json.loads(r.read().decode("utf-8")).get("asks") or [])


def changes(said: dict[int, dict]) -> dict[int, dict]:
    """Each made environment's changed repos and its leftovers, and a "changes" event for each that differs from what
    was said."""
    tasks = hw.load_tasks()
    now: dict[int, dict] = {}
    for env in hw.ENVS:
        if env and not (hw.env_dir(env) / "hiroleague" / ".git").exists():
            continue  # not made yet: an event would make it look made
        now[env] = {"repos": hw.changed_repos(env, tasks), "leftovers": hw.leftovers(env, tasks),
                    "data": hw.data.read_source(hw, env),
                    # What it reaches of each outside system: its preset, its changes and every mode (switches.py)
                    "switchboard": hw.switches.read(hw.data_dir(env)) if env else None,
                    # Its family list, names and roles only, for the card's "everyone is ..." picker
                    "people": hw.people_of(env) if env else []}
        if env == 0:
            now[env]["live_copies"] = hw.data.live_copy_list(hw)
            # The presets and the systems (their names and the modes each can take), for the cards' dialog
            with contextlib.suppress(hw.switches.SwitchError, OSError, ValueError):
                now[env]["presets"] = hw.switches.presets()
                now[env]["systems"] = {k: {"name": n, "modes": list(m)} for k, (n, m) in hw.switches.SYSTEMS.items()}
            # Each dev secret's state, by name only (set, missing, never): Work › Data's Secrets
            with contextlib.suppress(hw.data.copylist.ListError, OSError, ValueError):
                now[env]["secrets"] = hw.data.secret_states(hw, hw.data.load(hw.env_dir(0)))
        if said.get(env) != now[env]:
            hw.event(task=None, env=env, step="changes", phase="end", ok=True, **now[env])
    return now


def drift(said: dict | None, said_at: float) -> tuple[dict, float]:
    """env0's files no copy list covers, and its databases' columns named like a secret that none decides; a
    "copy-lists" event, measured, when that differs from what was said or the last one is an hour old. (what is said
    now, when it was said)"""
    lists = hw.data.load(hw.env_dir(0))
    now = hw.data.survey(hw, lists, "env0", measure=False)
    now = {k: now.get(k) for k in DRIFT}
    if now != said or time.monotonic() - said_at >= SIZES_EVERY_S:
        measured = hw.data.survey(hw, lists, "env0")
        hw.event(task=None, env=None, step="copy-lists", phase="end", ok=True, place="env0", **measured)
        return {k: measured.get(k) for k in DRIFT}, time.monotonic()
    return now, said_at


def started_at(pid: int) -> float | None:
    """When a process started, in seconds since the epoch (Windows' GetProcessTimes); None when that can't be read."""
    if os.name != "nt":
        return None  # the relay runs on the PC; elsewhere only alive() is asked
    import ctypes

    k32 = ctypes.windll.kernel32
    handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        created, ended, kernel, user = (ctypes.c_ulonglong() for _ in range(4))
        if not k32.GetProcessTimes(handle, *(ctypes.byref(t) for t in (created, ended, kernel, user))):
            return None
        return (created.value - 116444736000000000) / 1e7  # a FILETIME: 100 ns steps since 1601
    finally:
        k32.CloseHandle(handle)


def other_helper(quiet: bool = False) -> int | None:
    """The process of another helper that runs now, else None. Each outcome but "no record" is said in the log.

    The record (relay.pid) outlives a reboot, and Windows gives its number to another process soon after: a number
    that is alive is the helper's only when that process started before the record was written, so a helper started
    at logon never takes that stranger for a helper and stops. *quiet* (the scheduled task's start, every few minutes)
    leaves out "another helper runs", its usual outcome."""
    import deploy  # the lock's process check (alive), shared with the deploy

    try:
        text, written = PID.read_text(encoding="utf-8").strip(), PID.stat().st_mtime
    except FileNotFoundError:
        return None
    if not text.isdigit() or int(text) == os.getpid():
        return None
    pid = int(text)
    if not deploy.alive(pid):
        log(f"the last helper (process {pid}) no longer runs")
        return None
    began = started_at(pid)
    if began is not None and began > written + 1:  # a second's slack: the times come from two clocks' roundings
        log(f"process {pid} of the last helper's record runs, but started after the record: another program's")
        return None
    if not quiet:
        log(f"not started: another helper runs (process {pid})")
    return pid


class Helper:
    """The helper's rounds, and what it keeps between them: what it said last, when it last looked, which parts fail."""

    def __init__(self) -> None:
        self.down = False
        self.said: dict[int, dict] = {}
        self.said_drift: list[dict] | None = None
        self.looked = self.drifted = self.said_drift_at = 0.0
        self.failing: dict[str, str] = {}  # a part that fails now -> its error, said once until it works again

    def part(self, what: str, fn: Callable[[], None]) -> None:
        """One part of a round. An error nobody expected is logged with its traceback (once, until the part works again)
        and the helper goes on: it has no console, so an error not logged here is never seen, and one bad round must
        never stop it."""
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - logged with its traceback: see above
            error = f"{type(exc).__name__}: {exc}"
            if self.failing.get(what) != error:
                self.failing[what] = error
                log(f"{what} failed, tried again at the next round:\n{traceback.format_exc().rstrip()}")
            return
        if self.failing.pop(what, None) is not None:
            log(f"{what} works again")

    def once(self) -> None:
        if time.monotonic() - self.looked >= CHANGES_EVERY_S:
            self.looked = time.monotonic()
            self.part("changed repos", self.look_changes)
        if time.monotonic() - self.drifted >= DRIFT_EVERY_S:
            self.drifted = time.monotonic()
            self.part("copy lists", self.look_drift)
            self.part("daily usage", self.look_usage)
        self.part("CodeHiro's asks", self.take_asks)

    def look_changes(self) -> None:
        try:
            self.said = changes(self.said)
        except (OSError, hw.Stop, ValueError) as exc:  # a repo git can't read now: said, and tried next minute
            log(f"changed repos not read: {exc}")

    def look_drift(self) -> None:
        try:
            self.said_drift, self.said_drift_at = drift(self.said_drift, self.said_drift_at)
        # A list hiro-work can't read (ListError is one), a database locked for a moment: said, tried later
        except (OSError, ValueError, sqlite3.Error) as exc:
            log(f"copy lists not compared: {exc}")

    def look_usage(self) -> None:
        if usage.due():
            try:
                collect_usage()
            except OSError as exc:  # Python couldn't start: said, tried at the next look
                log(f"usage not collected: {exc}")

    def take_asks(self) -> None:
        try:
            key = ship.KEY_FILE.read_text(encoding="utf-8").strip()
            for ask in fetch(key):
                run(ask)
            if self.down:
                log("CodeHiro answers again")
                self.down = False
        except (OSError, urllib.error.URLError, ValueError) as exc:
            if not self.down:
                log(f"CodeHiro can't be asked now: {exc}")
                self.down = True


def serve(revive: bool = False) -> int:
    PID.parent.mkdir(parents=True, exist_ok=True)
    if other_helper(quiet=revive) is not None:
        return 0  # one helper at a time
    PID.write_text(str(os.getpid()), encoding="utf-8")
    log(f"started (process {os.getpid()}){' by the scheduled task' if revive else ''}, asking {URL}")
    helper = Helper()
    while True:
        helper.once()
        time.sleep(EVERY_S)


def run_logged(revive: bool = False) -> int:
    """serve(), its end logged with the reason, and a crash in native code with its stack: with no console, both would
    be lost."""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    crashes = open(LOG, "a", encoding="utf-8")  # noqa: SIM115 - kept open for faulthandler until the process ends
    faulthandler.enable(crashes)
    try:
        return serve(revive)
    except BaseException as exc:  # the helper's end: logged, then let go on as it was
        log(f"stopped ({type(exc).__name__}):\n{traceback.format_exc().rstrip()}")
        raise


def install() -> None:
    """A Startup shortcut for this Windows user (a logon task needs an administrator), the scheduled task that starts a
    helper that stopped (every few minutes, this user only: no administrator either), and the helper started now."""
    quiet = Path(sys.executable).with_name("pythonw.exe")
    python = quiet if quiet.exists() else Path(sys.executable)
    me = Path(__file__).resolve()
    q = lambda v: "'" + str(v).replace("'", "''") + "'"  # noqa: E731 - a PowerShell single-quoted string
    script = (f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut({q(SHORTCUT)}); $s.TargetPath = {q(python)}; "
              f"$s.Arguments = {q(f'"{me}"')}; $s.WorkingDirectory = {q(me.parent)}; "
              f"$s.Description = {q(NAME)}; $s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True, capture_output=True, text=True)
    subprocess.run(["schtasks", "/Create", "/F", "/TN", NAME, "/SC", "MINUTE", "/MO", str(REVIVE_EVERY_MIN),
                    "/TR", f'"{python}" "{me}" --revive'], check=True, capture_output=True, text=True)
    subprocess.Popen([str(python), str(me)], cwd=me.parent,
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0))
    print(f"'{NAME}': {SHORTCUT} starts it at logon, the scheduled task of the same name every {REVIVE_EVERY_MIN} minutes"
          f" when it stopped, and it runs now. Its log: {LOG}")


def uninstall() -> None:
    SHORTCUT.unlink(missing_ok=True)
    subprocess.run(["schtasks", "/Delete", "/F", "/TN", NAME], capture_output=True, check=False)  # none there: nothing to remove
    if PID.exists() and PID.read_text(encoding="utf-8").strip().isdigit():
        subprocess.run(["taskkill", "/PID", PID.read_text(encoding="utf-8").strip(), "/F"], capture_output=True)
        PID.unlink(missing_ok=True)
    print(f"'{NAME}' removed and stopped.")


def main(argv: list[str]) -> int:
    if argv[:1] == ["--install"]:
        install()
        return 0
    if argv[:1] == ["--uninstall"]:
        uninstall()
        return 0
    if argv not in ([], ["--revive"]):
        print(__doc__)
        return 2
    return run_logged(revive=argv == ["--revive"])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
