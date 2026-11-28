"""The core's test suites inside a lab machine: the tests area's one runner, the same on every system.

    <python> suites.py run <core folder> <system> <suite key>     one suite, as the PC's check runs it
    <python> suites.py lock <the bundle's uv.lock> <the machine's uv.lock> [--allow a,b]

Runs inside the throwaway machine (areas/tests/), with the Python of the core's own test environment (``uv sync`` in
the core's copy there): the standard library, and pytest started the way the PC's ``scripts/run-tests.sh`` starts it.

**A suite** is one line of ``areas/tests/suites.txt``: one part of the PC's check (``scripts/check.sh``), run the same
way, SIGINT ignored, on every core where the check does. pytest's JUnit file is read into ``<the step's
log>.tests.json`` (the step's log is ``STEP_LOG``: steps.sh, steps.ps1): its counts, every failed test with its last
lines, every test not run with why. fresh.py reads it into the machine's result and the run's report.

**A test that can't pass on a system** is in ``CANNOT_PASS`` with why: it isn't run there (pytest's ``--deselect``),
and the report names it. A test the code itself skips (pytest's skip marks) is named with its reason the same way:
nothing that didn't run is hidden.

**The lock:** the machine's uv reads the package cache, not PyPI, so ``uv sync`` locks again; the versions must stay
the lock's, the PC's. ``--allow`` names the packages a system takes other versions of on purpose (an Intel Mac's).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITES_FILE = HERE / "areas" / "tests" / "suites.txt"
SYSTEMS = ("windows", "linux", "mac")
LINES = 25  # a failed test's last lines kept for the report; its whole output is in the step's log

# The tests that can't pass on a system, and why, by the test's pytest id (relative to hiroserver/): not run there,
# and named in the report. A test that fails on one system only is a product failure until it is known why; it comes
# here only when the reason is the machine's, never the product's.
CANNOT_PASS: dict[str, dict[str, str]] = {
    "windows": {},
    "linux": {},
    "mac": {},
}

# pytest as the PC's run-tests.sh starts it: SIGINT ignored (onnxruntime's phantom console Ctrl-C on Windows; every
# xdist worker ignores it too, hirocli/conftest.py)
RUNNER = "import signal, sys, pytest; signal.signal(signal.SIGINT, signal.SIG_IGN); sys.exit(pytest.main(sys.argv[1:]))"


@dataclass(frozen=True)
class Suite:
    key: str
    step: str  # its step's name
    limit_s: int
    every_core: bool  # pytest -n auto, as the check runs it
    paths: tuple[str, ...]  # under hiroserver/


def suites() -> dict[str, Suite]:
    out: dict[str, Suite] = {}
    for line in SUITES_FILE.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        key, step, limit, every_core, paths = line.split("|")
        out[key] = Suite(key, step, int(limit), every_core == "yes", tuple(paths.split()))
    return out


# --- what pytest said ----------------------------------------------------------------------------------------------


def pytest_id(case: ET.Element) -> str:
    """A test's pytest id from its JUnit case (``junit_family=xunit1``: the file is given): the file, then the class
    path and the name, as ``pytest <id>`` takes it."""
    name = case.get("name", "?")
    file = (case.get("file") or "").replace("\\", "/")
    classname = case.get("classname", "")
    if not file:
        return f"{classname}::{name}" if classname else name
    module = file.removesuffix(".py").replace("/", ".")
    rest = classname[len(module) + 1:] if classname.startswith(module + ".") else ""
    return "::".join([file, *([rest.replace(".", "::")] if rest else []), name])


def last_lines(text: str, n: int = LINES) -> list[str]:
    lines = [x.rstrip() for x in text.splitlines() if x.strip()]
    return lines[-n:]


def read_junit(xml: Path) -> dict:
    """The counts, the failed tests with their lines and the tests skipped with why, from pytest's JUnit file."""
    failed: list[dict] = []
    skipped: list[dict] = []
    total = 0
    for case in ET.parse(xml).getroot().iter("testcase"):
        total += 1
        for kind in ("failure", "error"):
            bad = case.find(kind)
            if bad is not None:
                message = (bad.get("message") or "").strip()
                lines = last_lines(bad.text or "") or ([message] if message else [])
                failed.append({"id": pytest_id(case), "kind": "failed" if kind == "failure" else "error",
                               "message": message.splitlines()[0][:300] if message else "", "lines": lines})
                break
        else:
            skip = case.find("skipped")
            if skip is not None:
                why = (skip.get("message") or skip.text or "").strip().removeprefix("Skipped: ")
                skipped.append({"id": pytest_id(case), "why": why.splitlines()[0][:300] if why else "no reason given"})
    return {"total": total, "failed": failed, "skipped": skipped}


def summary(result: dict) -> str:
    """The suite in a few words: the step's detail in the report."""
    if result.get("no_results") or (not result["total"] and result["exit"] != 0):
        return f"no test ran (exit {result['exit']}): see its log"
    passed = result["total"] - len(result["failed"]) - len(result["skipped"])
    words = [f"{passed} passed"]
    errors = sum(1 for f in result["failed"] if f["kind"] == "error")
    if len(result["failed"]) - errors:
        words.append(f"{len(result['failed']) - errors} failed")
    if errors:
        words.append(f"{errors} errors")
    if result["skipped"]:
        words.append(f"{len(result['skipped'])} skipped")
    if result["not_run"]:
        words.append(f"{len(result['not_run'])} not run here")
    return ", ".join(words)


# --- one suite -----------------------------------------------------------------------------------------------------


def results_stem() -> Path:
    """Where the suite's files go: beside the step's log (``STEP_LOG``, set by the step contract), its name without
    ``.log``."""
    log = os.environ.get("STEP_LOG")
    if not log:
        raise SystemExit("STEP_LOG isn't set: run a suite as a step of the tests area (steps.sh, steps.ps1)")
    return Path(log[:-4] if log.endswith(".log") else log)


def write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def run_suite(core: Path, system: str, key: str) -> int:
    """One suite in the core's copy (``core``): pytest's own output to the step's log, then its results file; its
    exit code is pytest's."""
    known = suites()
    if key not in known:
        raise SystemExit(f"No suite {key!r}: {', '.join(known)}")
    if system not in SYSTEMS:
        raise SystemExit(f"No system {system!r}: {', '.join(SYSTEMS)}")
    suite = known[key]
    stem = results_stem()
    xml = stem.with_name(stem.name + ".junit.xml")
    not_run = [{"id": test, "why": f"can't pass on {system}: {why}"} for test, why in CANNOT_PASS[system].items()]
    cmd = [sys.executable, "-c", RUNNER, *suite.paths, "-q", "-p", "no:cacheprovider", "-rfEs", f"--junitxml={xml}",
           "-o", "junit_family=xunit1", *(f"--deselect={x['id']}" for x in not_run),
           *(["-n", "auto"] if suite.every_core else [])]
    print("$ " + " ".join(cmd), flush=True)
    code = subprocess.call(cmd, cwd=core / "hiroserver")
    result: dict = {"suite": suite.step, "system": system, "exit": code, "not_run": not_run}
    try:
        result.update(read_junit(xml))
    except (OSError, ET.ParseError) as e:  # pytest stopped before it wrote its file: the log says why
        print(f"pytest's results unreadable: {type(e).__name__}: {e}")
        result.update(total=0, failed=[], skipped=[], no_results=True)
    result["summary"] = summary(result)
    write_json(stem.with_name(stem.name + ".tests.json"), result)
    print(f"\n{suite.step}: {result['summary']}")
    for f in result["failed"]:
        print(f"  {f['kind'].upper()} {f['id']}: {f['message']}")
    for s in result["skipped"] + not_run:
        print(f"  NOT RUN {s['id']}: {s['why']}")
    return code


# --- the lock ------------------------------------------------------------------------------------------------------


def lock_versions(path: Path) -> dict[str, str]:
    with path.open("rb") as f:
        return {p["name"]: p.get("version", "") for p in tomllib.load(f).get("package", [])}


def compare_locks(before: Path, after: Path, allow: set[str]) -> int:
    """The machine's lock against the bundle's: each package's version the same, but those allowed."""
    was, now = lock_versions(before), lock_versions(after)
    differ = sorted(n for n in was.keys() | now.keys() if was.get(n) != now.get(n))
    bad = [n for n in differ if n not in allow]
    for n in differ:
        print(f"{'as asked' if n in allow else 'DIFFERS'}: {n} {was.get(n, '(none)')} → {now.get(n, '(none)')}")
    print(f"{len(now)} packages; {len(differ)} differ from the PC's lock ({len(bad)} not asked for)")
    return 1 if bad else 0


def main(argv: list[str]) -> int:
    for out in (sys.stdout, sys.stderr):  # a step's log is UTF-8 (the arrow, a test's own words)
        if hasattr(out, "reconfigure"):
            out.reconfigure(encoding="utf-8", errors="replace")
    if len(argv) == 4 and argv[0] == "run":
        return run_suite(Path(argv[1]), argv[2], argv[3])
    if len(argv) in (3, 5) and argv[0] == "lock":
        allow = set(argv[4].split(",")) if len(argv) == 5 and argv[3] == "--allow" else set()
        if len(argv) == 5 and argv[3] != "--allow":
            raise SystemExit(__doc__)
        return compare_locks(Path(argv[1]), Path(argv[2]), allow)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
