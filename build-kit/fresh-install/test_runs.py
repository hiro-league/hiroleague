"""What the lab's past runs tell (runs.py): a run's list's time and download size, and a run's fixes in groups."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import runs


@dataclass(frozen=True)
class Box:
    """A machine's row, as runs.py reads it (machines.py's Machine)."""

    name: str
    shared: str | None = None
    areas: tuple[str, ...] = ("install", "tests")
    system: str = "a system"

    def lease(self, run: str) -> str:
        return self.shared or self.name


def step(area: str, name: str, seconds: float, outcome: str = runs.PASSED, **more) -> dict:
    return {"area": area, "step": name, "outcome": outcome, "seconds": seconds, "detail": more.pop("detail", ""),
            "log": more.pop("log", f"results/logs/{name}.log"), **more}


def write_run(root: Path, run: str, results: dict[str, dict], **info) -> Path:
    d = root / "runs" / run
    d.mkdir(parents=True)
    for name, r in results.items():
        (d / name).mkdir()
        (d / name / "result.json").write_text(json.dumps({"machine": name, "outcome": "ran", "tries": 1, **r}))
    (d / "run.json").write_text(json.dumps({"run": run, "machines": list(results), "ended": "2026-11-29T02:38:00+02:00",
                                            "commit": "abc1234", **info}))
    return d


def ran(machine_s: float, install_s: float) -> dict:
    return {"steps": [step("machine", "made", machine_s), step("install", "core installed", install_s)]}


def test_a_machines_time_is_the_median_of_its_latest_whole_runs(tmp_path: Path) -> None:
    write_run(tmp_path, "20261101-010000-a", {"mac": ran(60, 600)})
    write_run(tmp_path, "20261102-010000-a", {"mac": ran(120, 900)})
    write_run(tmp_path, "20261103-010000-a", {"mac": ran(60, 660)})
    # Cut short by a failure (a step skipped after it): shorter than the area takes, so not read
    write_run(tmp_path, "20261104-010000-a", {"mac": {"steps": [
        step("machine", "made", 60), step("install", "core installed", 5, runs.PRODUCT_FAILURE),
        step("install", "Hello installed", 0, runs.SKIPPED)]}})
    assert runs.history(tmp_path, "mac", "install") == [660, 900, 600]
    est = runs.estimate([Box("mac")], ["install"], tmp_path)
    assert est.machines[0].seconds == 60 + 660
    assert est.low_s == est.high_s == 720


def test_machines_on_one_lease_add_up_and_the_others_run_side_by_side(tmp_path: Path) -> None:
    write_run(tmp_path, "20261101-010000-a", {"ubuntu": ran(0, 600), "debian": ran(0, 300), "mac": ran(0, 700)})
    est = runs.estimate([Box("ubuntu", "linux"), Box("debian", "linux"), Box("mac")], ["install"], tmp_path)
    assert est.low_s == 900  # ubuntu then debian, beside the Mac's 700
    assert est.high_s == 1600  # all three one after another, when their host's memory makes them wait
    text = "\n".join(runs.list_lines(est, {"install": "Install"}, "abc1234 a subject"))
    assert "about 15 min side by side; up to 27 min" in text and "Commit: abc1234 a subject" in text


def test_a_machine_with_no_past_run_makes_the_time_unknown_and_says_why(tmp_path: Path) -> None:
    write_run(tmp_path, "20261101-010000-a", {"mac": ran(0, 600)})
    est = runs.estimate([Box("mac"), Box("windows-10")], ["install"], tmp_path)
    assert est.low_s is None and est.machines[1].unknown == ["machine", "install"]
    text = "\n".join(runs.list_lines(est, {"install": "Install"}, "abc"))
    assert "windows-10): time unknown (no past run of machine, install on it)" in text
    assert "Time: unknown" in text


def test_a_machine_that_runs_none_of_the_areas_is_listed_as_skipped(tmp_path: Path) -> None:
    est = runs.estimate([Box("mac", areas=("install",))], ["tests"], tmp_path)
    assert est.machines[0].areas == [] and est.low_s == 0
    assert "skipped, it runs none of the areas picked" in "\n".join(runs.list_lines(est, {"tests": "Tests"}, "abc"))


def test_the_download_size_is_what_the_cache_grew_by_in_the_latest_runs_through_it(tmp_path: Path) -> None:
    write_run(tmp_path, "20261101-010000-a", {}, cache=True, downloaded_mb=900.0)
    write_run(tmp_path, "20261102-010000-a", {}, cache=True, downloaded_mb=10.0)
    write_run(tmp_path, "20261103-010000-a", {}, cache=False)  # --fresh: not through the cache
    write_run(tmp_path, "20261104-010000-a", {}, cache=True, downloaded_mb=20.0)
    assert runs.downloads(tmp_path) == [20.0, 10.0, 900.0]
    text = "\n".join(runs.list_lines(runs.estimate([], [], tmp_path), {}, "abc"))
    assert "about 20 MB from the internet" in text and "at most 900 MB in the last 3 runs" in text
    fresh = "\n".join(runs.list_lines(runs.estimate([], [], tmp_path, cache=False), {}, "abc"))
    assert "everything from the internet, on every machine (--fresh)" in fresh
    none = "\n".join(runs.list_lines(runs.estimate([], [], tmp_path / "none"), {}, "abc"))
    assert "Download: unknown" in none


def test_the_bundles_time_comes_first(tmp_path: Path) -> None:
    write_run(tmp_path, "20261101-010000-a", {"mac": ran(0, 600)}, started_at="2026-11-01T01:00:00+02:00",
              machines_at="2026-11-01T01:03:00+02:00")
    est = runs.estimate([Box("mac")], ["install"], tmp_path)
    assert est.setup_s == 180
    assert "Time: 3 min for the bundle, then about 10 min" in "\n".join(runs.list_lines(est, {"install": "I"}, "abc"))


def test_a_step_that_failed_on_two_systems_is_one_fix(tmp_path: Path) -> None:
    fail = {"steps": [step("install", "problems in the logs", 3, runs.PRODUCT_FAILURE, detail="exit 1")]}
    d = write_run(tmp_path, "20261101-010000-a", {"ubuntu": fail, "mac": fail, "debian": ran(0, 1)})
    found = runs.fixes(d)
    assert len(found) == 1
    assert found[0].kind == "product" and found[0].systems == ["ubuntu", "mac"]
    assert found[0].title() == "install · problems in the logs: a product failure on ubuntu, mac"
    assert found[0].items[0]["log"] == str(d / "ubuntu" / "results/logs/problems in the logs.log")


def test_failed_tests_are_one_fix_per_test_file_and_machine_faults_are_the_labs(tmp_path: Path) -> None:
    tests = {"failed": [{"id": "hirocli/tests/test_a.py::test_one", "kind": "failed"},
                        {"id": "hirocli/tests/test_a.py::test_two", "kind": "error"},
                        {"id": "hirocli/tests/test_b.py::test_three", "kind": "failed"}]}
    mac = {"tries": 2, "steps": [step("tests", "hirocli tests", 60, runs.PRODUCT_FAILURE, tests=tests)],
           "first_try": {"why": "x", "steps": [step("machine", "answers SSH", 30, runs.MACHINE_FAULT, detail="exit 255"),
                                               step("tests", "an old failure", 1, runs.PRODUCT_FAILURE)]}}
    d = write_run(tmp_path, "20261101-010000-a", {"mac": mac})
    found = runs.fixes(d)
    assert [(f.kind, f.what, len(f.items)) for f in found] == [
        ("tests", "hirocli/tests/test_a.py", 2), ("tests", "hirocli/tests/test_b.py", 1), ("lab", "answers SSH", 1)]
    # A first try's product failure was tried again: only its last try's count
    assert "an old failure" not in "\n".join(runs.fixes_lines(d, found))
    assert found[2].title() == "the lab · answers SSH: a machine fault on mac"


def test_a_suites_step_that_failed_with_no_failed_test_is_a_product_fix(tmp_path: Path) -> None:
    s = step("tests", "the core's tree copied out", 2, runs.PRODUCT_FAILURE, detail="exit 1")
    d = write_run(tmp_path, "20261101-010000-a", {"mac": {"steps": [s]}})
    assert [(f.kind, f.what) for f in runs.fixes(d)] == [("product", "the core's tree copied out")]


def test_the_latest_finished_run_skips_one_still_running(tmp_path: Path) -> None:
    done = write_run(tmp_path, "20261101-010000-a", {})
    still = write_run(tmp_path, "20261102-010000-a", {})
    (still / "run.json").write_text(json.dumps({"run": still.name}))
    assert runs.latest_finished(tmp_path) == done
    assert runs.fixes_lines(done, [])[-1] == "No fix to make."
