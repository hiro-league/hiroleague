r"""What the lab's past runs tell: what a run's list costs before it starts, and a finished run's fixes in groups.

``hiro-work lab run --dry-run`` prints the list (``estimate``, ``list_lines``); ``hiro-work lab report`` prints a run's
fixes (``fixes``, ``fixes_lines``), one group for each fix, which the lab's skill turns into one card each. Standard
library only: hiro-work reads this on the system Python.

**The time** of a machine is its own steps (made fresh, started, reached: the area ``machine``) plus each area's
steps, each the median of the machine's latest runs where those steps ran whole (a run cut short by a failure is
shorter than the area takes). Machines that hold one lease take turns and add up; the others run side by side, so the
run takes the longest of those, and at most all of them one after another, when their host's memory makes them wait.
The bundle is made first, once.

**The download size** is what the package cache on Simone grew by in the latest runs through it (``downloaded_mb`` in
their run.json): what came from the internet. A run downloads little when no dependency changed, and a whole system's
packages the first time that system runs. A run with ``--fresh`` downloads everything on every machine, and no run
measures that.
"""

from __future__ import annotations

import json
import os
import statistics
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

MACHINE_AREA = "machine"  # fresh.py's: the machine's own steps
PASSED = "passed"
PRODUCT_FAILURE = "product failure"
MACHINE_FAULT = "machine fault"
SKIPPED = "skipped"
RECENT = 5  # the latest runs an estimate reads: a step that grew slower shows within a few runs


def when(iso: str) -> str:
    """A time people read: the day and 12-hour time."""
    t = datetime.fromisoformat(iso)
    return t.strftime("%a, %b %#d, %#I:%M %p" if os.name == "nt" else "%a, %b %-d, %-I:%M %p")


def minutes(seconds: float) -> str:
    return f"{max(1, round(seconds / 60))} min"


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None  # a run still writing it, or one that stopped before it: no history from it


def run_dirs(root: Path) -> list[Path]:
    """Every run's folder, the newest first (a run's id starts with its time)."""
    runs = root / "runs"
    return sorted((p for p in runs.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True) if runs.is_dir() else []


# --- what a run's list costs ---------------------------------------------------------------------------------------


def area_seconds(result: dict, area: str) -> float | None:
    """How long one area took on one machine's run, or None when its steps didn't run whole."""
    if result.get("outcome") != "ran" or result.get("tries", 1) != 1:
        return None
    steps = [s for s in result.get("steps", []) if s.get("area") == area]
    if not steps or any(s.get("outcome") == SKIPPED for s in steps):
        return None
    return float(sum(s.get("seconds", 0) for s in steps))


def history(root: Path, machine: str, area: str, *, recent: int = RECENT) -> list[float]:
    """The seconds an area took on a machine in its latest runs, the newest first."""
    found: list[float] = []
    for run in run_dirs(root):
        result = read_json(run / machine / "result.json")
        took = area_seconds(result, area) if result else None
        if took is not None:
            found.append(took)
            if len(found) == recent:
                break
    return found


@dataclass
class MachineCost:
    name: str
    system: str
    areas: list[str]  # the areas picked that it runs
    seconds: float | None  # None: some area has no past run on it
    unknown: list[str] = field(default_factory=list)  # the areas (or its own steps) with no past run


@dataclass
class Estimate:
    machines: list[MachineCost]
    setup_s: float | None  # the bundle and the cache, before any machine
    low_s: float | None  # side by side, as the leases allow
    high_s: float | None  # one after another
    downloaded_mb: list[float]  # what the cache grew by in the latest runs through it
    cache: bool


def setup_seconds(root: Path, *, recent: int = RECENT) -> float | None:
    """The median time from a run's start to its machines' start (``machines_at``), over the latest runs."""
    found: list[float] = []
    for run in run_dirs(root):
        info = read_json(run / "run.json") or {}
        if info.get("machines_at") and info.get("started_at"):
            found.append((datetime.fromisoformat(info["machines_at"]) -
                          datetime.fromisoformat(info["started_at"])).total_seconds())
            if len(found) == recent:
                break
    return statistics.median(found) if found else None


def downloads(root: Path, *, recent: int = RECENT) -> list[float]:
    """What the package cache grew by in the latest runs through it, the newest first."""
    found: list[float] = []
    for run in run_dirs(root):
        info = read_json(run / "run.json") or {}
        if info.get("cache") and isinstance(info.get("downloaded_mb"), (int, float)):
            found.append(float(info["downloaded_mb"]))
            if len(found) == recent:
                break
    return found


def estimate(picked: list, areas: list[str], root: Path, *, cache: bool = True) -> Estimate:
    """What a run of these machines (machines.py's rows) and areas would take, from the runs before it."""
    costs: list[MachineCost] = []
    groups: dict[str, list[MachineCost]] = {}
    for x in picked:
        mine = [a for a in areas if a in x.areas]
        cost = MachineCost(x.name, x.system, mine, None)
        if mine:
            total = 0.0
            for area in [MACHINE_AREA, *mine]:
                past = history(root, x.name, area)
                if past:
                    total += statistics.median(past)
                else:
                    cost.unknown.append(area)
            cost.seconds = None if cost.unknown else total
            groups.setdefault(x.lease("estimate"), []).append(cost)
        costs.append(cost)
    ran = [c for c in costs if c.areas]
    known = all(c.seconds is not None for c in ran)
    setup = setup_seconds(root)
    low = max((sum(c.seconds for c in g) for g in groups.values()), default=0.0) if known else None  # type: ignore[misc]
    high = sum(c.seconds for c in ran) if known else None  # type: ignore[misc]
    return Estimate(costs, setup, low, high, downloads(root) if cache else [], cache)


def list_lines(est: Estimate, areas: dict[str, str], commit: str) -> list[str]:
    """The run's list, as shown before it starts: the systems, the areas, the commit, the time, the download size."""
    lines = ["The run's list:"]
    for c in est.machines:
        took = (f"about {minutes(c.seconds)}" if c.seconds is not None
                else f"time unknown (no past run of {', '.join(c.unknown)} on it)")
        lines.append(f"  - {c.system} ({c.name}): {took}" if c.areas
                     else f"  - {c.system} ({c.name}): skipped, it runs none of the areas picked")
    lines.append("  Areas: " + "; ".join(f"{a} ({areas[a]})" for a in areas))
    lines.append(f"  Commit: {commit}")
    setup = f"{minutes(est.setup_s)} for the bundle, then " if est.setup_s is not None else ""
    if est.low_s is None:
        bundle = f"; the bundle takes about {minutes(est.setup_s)}" if est.setup_s is not None else ""
        lines.append(f"  Time: unknown, a machine above has no past run{bundle}")
    elif est.high_s is not None and est.high_s - est.low_s >= 60:
        lines.append(f"  Time: {setup}about {minutes(est.low_s)} side by side; up to {minutes(est.high_s)} if "
                     "their host's memory makes them take turns")
    else:
        lines.append(f"  Time: {setup}about {minutes(est.low_s)}")
    if not est.cache:
        lines.append("  Download: everything from the internet, on every machine (--fresh): no run measures it")
    elif est.downloaded_mb:
        typical = statistics.median(est.downloaded_mb)
        lines.append(f"  Download: about {round(typical)} MB from the internet into the cache on Simone (at most "
                     f"{round(max(est.downloaded_mb))} MB in the last {len(est.downloaded_mb)} runs); more when a "
                     "dependency changed, a whole system's packages the first time it runs")
    else:
        lines.append("  Download: unknown (no run has measured the cache yet); little when no dependency changed")
    return lines


# --- a finished run's fixes ----------------------------------------------------------------------------------------


@dataclass
class Fix:
    """One fix: what failed, alike on every system it failed on."""

    kind: str  # "product" (a step of an area), "tests" (a test file's failed tests), "lab" (a machine fault)
    area: str
    what: str  # the step, or the test file
    systems: list[str]  # the machines it failed on
    items: list[dict]  # each: machine, detail, log (a path)

    def title(self) -> str:
        on = ", ".join(self.systems)
        if self.kind == "tests":
            return f"tests · {self.what}: {len(self.items)} failed on {on}"
        if self.kind == "lab":
            return f"the lab · {self.what}: a machine fault on {on}"
        return f"{self.area} · {self.what}: a product failure on {on}"


def test_file(test_id: str) -> str:
    return test_id.split("::", 1)[0]


def fixes(run_dir: Path) -> list[Fix]:
    """A run's failures, one group per fix: product failures by area and step, failed tests by file, machine faults
    by step (the lab's own fixes, never the product's), each across the systems it failed on."""
    info = read_json(run_dir / "run.json") or {}
    groups: dict[tuple[str, str, str], Fix] = {}

    def add(kind: str, area: str, what: str, machine: str, detail: str, log: str) -> None:
        fix = groups.setdefault((kind, area, what), Fix(kind, area, what, [], []))
        if machine not in fix.systems:
            fix.systems.append(machine)
        fix.items.append({"machine": machine, "detail": detail, "log": log})

    for name in info.get("machines", []):
        result = read_json(run_dir / name / "result.json")
        if not result:
            continue
        # A first try's machine faults are the lab's to fix too; its product failures were tried again
        tries = [(False, result["first_try"]["steps"])] if "first_try" in result else []
        for last, steps in [*tries, (True, result.get("steps", []))]:
            for s in steps:
                log = str(run_dir / name / s.get("log", "output.log"))
                if s["outcome"] == MACHINE_FAULT:
                    add("lab", MACHINE_AREA, s["step"], name, s.get("detail", ""), log)
                elif s["outcome"] == PRODUCT_FAILURE and last:
                    failed = (s.get("tests") or {}).get("failed") or []
                    if failed:  # a suite's failed tests: each test file is one fix
                        for f in failed:
                            add("tests", s["area"], test_file(f["id"]), name, f"{f['id']} ({f.get('kind', 'failed')})",
                                log)
                    else:
                        add("product", s["area"], s["step"], name, s.get("detail", ""), log)
    order = {"product": 0, "tests": 1, "lab": 2}
    return sorted(groups.values(), key=lambda f: order[f.kind])


def latest_finished(root: Path) -> Path | None:
    """The newest run that ended."""
    for run in run_dirs(root):
        if (read_json(run / "run.json") or {}).get("ended"):
            return run
    return None


def fixes_lines(run_dir: Path, found: list[Fix]) -> list[str]:
    info = read_json(run_dir / "run.json") or {}
    ended = f", ended {when(info['ended'])}" if info.get("ended") else ""
    lines = [f"Run {run_dir.name}: the core at {info.get('commit', '?')}{ended}", f"Report: {run_dir / 'report.md'}"]
    for name, words in (info.get("outcomes") or {}).items():
        lines.append(f"  {name}: {words}")
    if info.get("stopped"):
        lines.append(f"  stopped {info['stopped']}")
    if not found:
        return [*lines, "No fix to make."]
    product = [f for f in found if f.kind != "lab"]
    lines.append(f"{len(product)} product fix(es), {len(found) - len(product)} lab fix(es):")
    for i, fix in enumerate(found, 1):
        lines.append(f"{i}. {fix.title()}")
        lines += [f"   - {it['machine']}: {it['detail']} ({it['log']})" for it in fix.items]
    return lines
