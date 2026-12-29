r"""hiro-work lab: the test lab (the plan "Test lab"): test areas on fresh throwaway machines, through its queue.

    hiro-work lab run <machine> [<machine> ...] [--areas A,B] [--env N] [--keep] [--fresh] [--wait MIN]
                      [--why "<reason>"] [--dry-run]
    hiro-work lab run --schedule <name> [--dry-run]   exactly the list a schedule holds
    hiro-work lab schedule add <name> <machine> ... [--areas A,B] [--env N] [--fresh] [--wait MIN]
    hiro-work lab schedule list | remove <name>
    hiro-work lab report [<run>] [--json]  a finished run's fixes, one group per fix (the latest run by default)
    hiro-work lab status                  who holds each machine, each host's free memory
    hiro-work lab sweep [--dry-run]       what runs left behind made fresh, old runs pruned
    hiro-work lab release <machine>       a machine kept after a run (--keep) made fresh and given back

``run`` runs ``build-kit/fresh-install/fresh.py`` in an environment's hiroleague checkout (env0 by default: what the
next deploy ships), so it tests that checkout's last commit; the machines, all on Simone, are ``windows-11``,
``windows-10``, ``ubuntu-24.04``, ``debian-13``, ``mac`` (Sequoia), ``mac-26`` (Tahoe), or ``all``, and the areas
``install`` (the default), ``tests`` (the core's own test suites), or ``all``. Each machine is held through the queue
(``fresh-install/machines.py``: a lease per machine on its host, its host's memory), so two runs never share one and a
machine that doesn't fit waits. The run ends in one report
(``report.md`` in its folder): systems by areas, each failed step a product failure or a machine fault. A run starts
only when Michel asks for it, or on a schedule he set.

**The run's list first:** ``--dry-run`` prints what the run would be, and starts nothing: the systems, the areas, the
commit, the expected time and the download size, read from the runs before it (``fresh-install/runs.py``). The lab's
skill (``.claude/skills/hiro-lab``) shows it to Michel and starts the run only on his OK.

**A schedule** is a list Michel set, kept by name in ``C:\hiro\run\lab-schedules.json``: its machines (``all``
written out as the machines it is that day, so a machine added later never joins it), its areas, its environment. The
time is the Claude app's scheduled task ``hiro-lab-<name>``, which runs ``lab run --schedule <name>``: the list as kept,
nothing added (machines named beside ``--schedule`` are refused). The list is the go.

**The report's fixes:** ``report`` groups a finished run's failures, one group per fix (runs.py, ``fixes``): a step
that failed on several systems is one fix, a test file's failed tests are one, and machine faults are the lab's fixes,
never the product's. ``--json`` is what the skill makes its cards from.

``status``, ``sweep`` and ``release`` run the queue's own code
(standard library only, as hiro-work).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import hiro_work as hw

FRESH = Path(__file__).resolve().parent.parent / "fresh-install"


def queue():
    """The queue's module (fresh-install/machines.py), beside this one."""
    if str(FRESH) not in sys.path:
        sys.path.insert(0, str(FRESH))
    import machines

    return machines


def history():
    """The module that reads past runs (fresh-install/runs.py), beside the queue's."""
    queue()
    import runs

    return runs


def schedules_file() -> Path:
    return queue().ROOT / "run" / "lab-schedules.json"


def read_schedules() -> dict[str, dict]:
    path = schedules_file()
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise hw.Stop(f"{path} isn't readable JSON ({e}): fix or remove it") from e


def write_schedules(data: dict[str, dict]) -> None:
    path = schedules_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


SCHEDULE_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


def the_list(a) -> tuple[list, list[str]]:
    """The run's machines (machines.py's rows) and areas: a schedule's as kept, or the ones named."""
    machines = queue()
    if getattr(a, "schedule", None):
        added = [*a.machines, *[flag for flag, given in (("--areas", a.areas), ("--env", a.env is not None),
                                                         ("--keep", a.keep), ("--fresh", a.fresh),
                                                         ("--wait", a.wait is not None)) if given]]
        if added:
            raise hw.Stop(f"A schedule runs its own list, nothing added: drop {' '.join(added)}")
        kept = read_schedules().get(a.schedule)
        if kept is None:
            raise hw.Stop(f"No schedule {a.schedule!r} (hiro-work lab schedule list)")
        a.machines, a.areas, a.env, a.fresh, a.wait, a.keep = (kept["machines"], ",".join(kept["areas"]), kept["env"],
                                                               kept["fresh"], kept.get("wait"), False)
    a.areas = a.areas or "install"
    a.env = 0 if a.env is None else a.env
    if not a.machines:
        raise hw.Stop("Name the machines to run, or a schedule (--schedule <name>)")
    picked = machines.pick(a.machines)  # an unknown machine or area stops here, before uv starts
    areas = machines.pick_areas([x.strip() for x in a.areas.split(",") if x.strip()])
    return picked, areas


def commit_words(cwd: Path) -> str:
    """The commit a run tests: the checkout's last commit, and a word when uncommitted work isn't in it."""
    head = hw.git(cwd, "log", "-1", "--format=%h %s")
    dirty = hw.git(cwd, "status", "--porcelain", "--untracked-files=no")
    return head + (" (its uncommitted changes aren't in the run)" if dirty else "")


def run_command(a) -> list[str]:
    """What ``lab run`` runs, in the environment's hiroleague checkout."""
    return ["uv", "run", "--project", "hiroserver", "python", "build-kit/fresh-install/fresh.py", *a.machines,
            "--areas", a.areas or "install", *(["--keep"] if a.keep else []), *(["--fresh"] if a.fresh else []),
            *(["--wait", str(a.wait)] if a.wait is not None else []),
            # Who started it, for the Lab page: a schedule by its name (a request names none)
            *(["--schedule", a.schedule] if getattr(a, "schedule", None) else []),
            *(["--why", a.why] if getattr(a, "why", None) else [])]


def cmd_run(a) -> int:
    picked, areas = the_list(a)
    cwd = hw.repo_dir(a.env, "hiroleague")
    if not cwd.is_dir():
        raise hw.Stop(f"env{a.env} has no hiroleague checkout ({cwd})")
    if a.dry_run:
        runs = history()
        est = runs.estimate(picked, areas, queue().DEFAULT_ROOT, cache=not a.fresh)
        commit = f"env{a.env}'s hiroleague at {commit_words(cwd)}"
        for line in runs.list_lines(est, {x: queue().AREAS[x] for x in areas}, commit):
            hw.say(line)
        hw.say("Nothing started (--dry-run).")
        return 0
    hw.say(f"The lab: {', '.join(a.machines)} × {', '.join(areas)}, the core at env{a.env}'s last commit ({cwd})")
    return subprocess.run(run_command(a), cwd=cwd, check=False).returncode


def cmd_schedule_add(a) -> int:
    if not SCHEDULE_NAME.match(a.name):
        raise hw.Stop(f"A schedule's name is lower-case letters, digits and dashes: {a.name!r}")
    a.schedule = None
    picked, areas = the_list(a)
    if not hw.repo_dir(a.env, "hiroleague").is_dir():
        raise hw.Stop(f"env{a.env} has no hiroleague checkout")
    data = read_schedules()
    if a.name in data:
        raise hw.Stop(f"A schedule {a.name!r} exists: remove it first (hiro-work lab schedule remove {a.name})")
    data[a.name] = {"machines": [x.name for x in picked], "areas": areas, "env": a.env, "fresh": a.fresh,
                    "wait": a.wait, "added": datetime.now().astimezone().isoformat(timespec="seconds")}
    write_schedules(data)
    hw.say(f"Schedule {a.name}: {', '.join(x.name for x in picked)} × {', '.join(areas)}, env{a.env}'s hiroleague. "
           f"Its time is the Claude app's scheduled task hiro-lab-{a.name}, which runs: hiro-work lab run "
           f"--schedule {a.name}")
    return 0


def cmd_schedule_list(a) -> int:
    data = read_schedules()
    if not data:
        hw.say("No schedule.")
    for name, s in data.items():
        hw.say(f"{name}: {', '.join(s['machines'])} × {', '.join(s['areas'])}, env{s['env']}'s hiroleague"
               f"{', from the internet (--fresh)' if s['fresh'] else ''} · the Claude app's task hiro-lab-{name}")
    return 0


def cmd_schedule_remove(a) -> int:
    data = read_schedules()
    if data.pop(a.name, None) is None:
        raise hw.Stop(f"No schedule {a.name!r}")
    write_schedules(data)
    hw.say(f"Schedule {a.name} removed. Its Claude app task hiro-lab-{a.name}, if there is one, now stops at its "
           "next run: remove it too.")
    return 0


def cmd_report(a) -> int:
    runs = history()
    root = queue().DEFAULT_ROOT
    run_dir = root / "runs" / a.run if a.run else runs.latest_finished(root)
    if run_dir is None or not (run_dir / "run.json").is_file():
        raise hw.Stop(f"No finished run{' ' + a.run if a.run else ''} in {root / 'runs'}")
    found = runs.fixes(run_dir)
    if a.json:
        info = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        hw.say(json.dumps({"run": run_dir.name, "dir": str(run_dir), "report": str(run_dir / "report.md"),
                           "commit": info.get("commit"), "ended": info.get("ended"), "outcomes": info.get("outcomes"),
                           "stopped": info.get("stopped"),
                           "fixes": [{"kind": f.kind, "title": f.title(), "area": f.area, "what": f.what,
                                      "systems": f.systems, "items": f.items} for f in found]}, indent=2))
    else:
        for line in runs.fixes_lines(run_dir, found):
            hw.say(line)
    return 0


def cmd_status(a) -> int:
    return queue().main(["status"])


def cmd_sweep(a) -> int:
    return queue().main(["sweep", *(["--dry-run"] if a.dry_run else [])])


def cmd_release(a) -> int:
    code = queue().main(["release", a.machine])
    if code == 0:  # the Lab page shows the machine free again (fresh-install/lab_events.py)
        hw.event(step="lab-release", phase="end", machine=a.machine)
    return code


def add_parser(sub) -> None:
    p = sub.add_parser("lab", help="the test lab: the fresh-install test on throwaway machines, through its queue")
    lab = p.add_subparsers(dest="lab_cmd", required=True)
    r = lab.add_parser("run", help="run test areas on the machines named (windows-11, windows-10, ubuntu-24.04, "
                                   "debian-13, mac, mac-26, or all)")
    r.add_argument("machines", nargs="*", metavar="machine")
    r.add_argument("--schedule", help="run exactly the list this schedule holds (hiro-work lab schedule list)")
    r.add_argument("--dry-run", action="store_true", help="print the run's list (systems, areas, commit, time, "
                                                         "download size) and start nothing")
    r.add_argument("--areas", help="the test areas, comma-separated (install, tests, or all; "
                                                      "default install)")
    r.add_argument("--env", type=int, help="the environment whose hiroleague checkout is tested (default 0)")
    r.add_argument("--keep", action="store_true", help="keep each machine after the run (hiro-work lab release)")
    r.add_argument("--fresh", action="store_true", help="everything from the internet, not through the cache on Simone")
    r.add_argument("--wait", type=float, help="minutes a machine waits for its turn before it is skipped")
    r.add_argument("--why", help="why it is run, in a few words: the run's name on CodeHiro's Test lab")
    r.set_defaults(func=cmd_run)
    sc = lab.add_parser("schedule", help="the lists Michel set to run at a time (the Claude app's scheduled tasks)")
    scs = sc.add_subparsers(dest="schedule_cmd", required=True)
    sa = scs.add_parser("add", help="keep a list by name: its machines, areas and environment")
    sa.add_argument("name")
    sa.add_argument("machines", nargs="+", metavar="machine")
    sa.add_argument("--areas", default="install", help="the test areas, comma-separated (default install)")
    sa.add_argument("--env", type=int, default=0, help="the environment whose hiroleague checkout is tested (default 0)")
    sa.add_argument("--fresh", action="store_true", help="everything from the internet, not through the cache")
    sa.add_argument("--wait", type=float, help="minutes a machine waits for its turn before it is skipped")
    sa.set_defaults(func=cmd_schedule_add, schedule=None)
    scs.add_parser("list", help="the schedules kept").set_defaults(func=cmd_schedule_list)
    sr = scs.add_parser("remove", help="forget a schedule")
    sr.add_argument("name")
    sr.set_defaults(func=cmd_schedule_remove)
    rp = lab.add_parser("report", help="a finished run's fixes, one group per fix")
    rp.add_argument("run", nargs="?", help="the run's id (its folder's name); the latest finished run by default")
    rp.add_argument("--json", action="store_true", help="the groups as JSON (what the lab's skill reads)")
    rp.set_defaults(func=cmd_report)
    lab.add_parser("status", help="who holds each machine, each host's free memory").set_defaults(func=cmd_status)
    s = lab.add_parser("sweep", help="what runs left behind made fresh, old runs pruned")
    s.add_argument("--dry-run", action="store_true", help="say what it would do, change nothing")
    s.set_defaults(func=cmd_sweep)
    rl = lab.add_parser("release", help="a machine kept after a run made fresh and given back")
    rl.add_argument("machine")
    rl.set_defaults(func=cmd_release)
