r"""hiro-work lab: the test lab (the plan "Test lab"): test areas on fresh throwaway machines, through its queue.

    hiro-work lab run <machine> [<machine> ...] [--areas A,B] [--env N] [--keep] [--fresh] [--wait MIN]
    hiro-work lab status                  who holds each machine, each host's free memory
    hiro-work lab sweep [--dry-run]       what runs left behind made fresh, old runs pruned
    hiro-work lab release <machine>       a machine kept after a run (--keep) made fresh and given back

``run`` runs ``build-kit/fresh-install/fresh.py`` in an environment's hiroleague checkout (env0 by default: what the
next deploy ships), so it tests that checkout's last commit; the machines are ``windows``, ``ubuntu-24.04``,
``debian-13``, ``mac``, ``linux`` (WSL), or ``all`` (every machine but WSL), and the areas ``install`` (the default),
``tests`` (the core's own test suites), or ``all``. Each machine is held through the queue
(``fresh-install/machines.py``: a lease per machine on its host, its host's memory), so two runs never share one and a
machine that doesn't fit waits. The run ends in one report
(``report.md`` in its folder): systems by areas, each failed step a product failure or a machine fault. A run starts
only when Michel asks for it, or on a schedule he set. ``status``, ``sweep`` and ``release`` run the queue's own code
(standard library only, as hiro-work).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import hiro_work as hw

FRESH = Path(__file__).resolve().parent.parent / "fresh-install"


def queue():
    """The queue's module (fresh-install/machines.py), beside this one."""
    if str(FRESH) not in sys.path:
        sys.path.insert(0, str(FRESH))
    import machines

    return machines


def run_command(a) -> list[str]:
    """What ``lab run`` runs, in the environment's hiroleague checkout."""
    return ["uv", "run", "--project", "hiroserver", "python", "build-kit/fresh-install/fresh.py", *a.machines,
            "--areas", a.areas, *(["--keep"] if a.keep else []), *(["--fresh"] if a.fresh else []),
            *(["--wait", str(a.wait)] if a.wait is not None else [])]


def cmd_run(a) -> int:
    machines = queue()
    machines.pick(a.machines)  # an unknown machine or area stops here, before uv starts
    areas = machines.pick_areas([x.strip() for x in a.areas.split(",") if x.strip()])
    cwd = hw.repo_dir(a.env, "hiroleague")
    if not cwd.is_dir():
        raise hw.Stop(f"env{a.env} has no hiroleague checkout ({cwd})")
    hw.say(f"The lab: {', '.join(a.machines)} × {', '.join(areas)}, the core at env{a.env}'s last commit ({cwd})")
    return subprocess.run(run_command(a), cwd=cwd, check=False).returncode


def cmd_status(a) -> int:
    return queue().main(["status"])


def cmd_sweep(a) -> int:
    return queue().main(["sweep", *(["--dry-run"] if a.dry_run else [])])


def cmd_release(a) -> int:
    return queue().main(["release", a.machine])


def add_parser(sub) -> None:
    p = sub.add_parser("lab", help="the test lab: the fresh-install test on throwaway machines, through its queue")
    lab = p.add_subparsers(dest="lab_cmd", required=True)
    r = lab.add_parser("run", help="run test areas on the machines named (windows, ubuntu-24.04, debian-13, mac, "
                                   "linux, or all)")
    r.add_argument("machines", nargs="+", metavar="machine")
    r.add_argument("--areas", default="install", help="the test areas, comma-separated (install, tests, or all; "
                                                      "default install)")
    r.add_argument("--env", type=int, default=0, help="the environment whose hiroleague checkout is tested (default 0)")
    r.add_argument("--keep", action="store_true", help="keep each machine after the run (hiro-work lab release)")
    r.add_argument("--fresh", action="store_true", help="everything from the internet, not through the cache on Simone")
    r.add_argument("--wait", type=float, help="minutes a machine waits for its turn before it is skipped")
    r.set_defaults(func=cmd_run)
    lab.add_parser("status", help="who holds each machine, each host's free memory").set_defaults(func=cmd_status)
    s = lab.add_parser("sweep", help="what runs left behind made fresh, old runs pruned")
    s.add_argument("--dry-run", action="store_true", help="say what it would do, change nothing")
    s.set_defaults(func=cmd_sweep)
    rl = lab.add_parser("release", help="a machine kept after a run made fresh and given back")
    rl.add_argument("machine")
    rl.set_defaults(func=cmd_release)
