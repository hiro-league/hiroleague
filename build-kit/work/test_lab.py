"""hiro-work lab: the command a run is, and the queue it reaches (fresh-install/machines.py)."""

import argparse

import lab
import pytest


@pytest.fixture(autouse=True)
def checkout(tmp_path, monkeypatch):
    """An environment's hiroleague checkout of the test's own: the lab refuses an env with none, and the PC's env0
    exists only on the PC (Simone's check ran these tests with no C:\\hiro and they failed there)."""
    folder = tmp_path / "hiroleague"
    folder.mkdir()
    monkeypatch.setattr(lab.hw, "repo_dir", lambda env, repo: folder)
    return folder


def parse(*argv: str) -> argparse.Namespace:
    p = argparse.ArgumentParser()
    lab.add_parser(p.add_subparsers(dest="cmd"))
    return p.parse_args(["lab", *argv])


def test_a_run_is_the_fresh_install_test_on_the_machines_named_with_its_flags() -> None:
    a = parse("run", "mac", "windows-10", "--keep", "--wait", "30")
    assert a.func is lab.cmd_run
    assert lab.run_command(a) == ["uv", "run", "--project", "hiroserver", "python", "build-kit/fresh-install/fresh.py",
                                  "mac", "windows-10", "--areas", "install", "--keep", "--wait", "30.0"]
    assert lab.run_command(parse("run", "all", "--fresh", "--env", "2"))[-4:] == ["all", "--areas", "install", "--fresh"]
    assert lab.run_command(parse("run", "mac", "--areas", "all"))[-2:] == ["--areas", "all"]
    assert lab.run_command(parse("run", "mac", "--why", "https on a Mac"))[-2:] == ["--why", "https on a Mac"]


def test_the_lab_reads_the_queue_beside_it() -> None:
    assert {"windows-11", "windows-10", "ubuntu-24.04", "debian-13", "mac"} <= set(lab.queue().MACHINES)


def test_a_schedule_keeps_its_list_with_all_written_out(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(lab, "schedules_file", lambda: tmp_path / "lab-schedules.json")
    a = parse("schedule", "add", "night", "all", "--areas", "all")
    assert a.func(a) == 0
    kept = lab.read_schedules()["night"]
    machines = lab.queue()
    assert kept["machines"] == [x.name for x in machines.MACHINES.values() if x.lab]  # never "all": no machine joins later
    assert kept["areas"] == list(machines.AREAS) and kept["env"] == 0 and kept["fresh"] is False


def test_a_scheduled_run_runs_its_list_and_nothing_added(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(lab, "schedules_file", lambda: tmp_path / "lab-schedules.json")
    lab.write_schedules({"night": {"machines": ["mac"], "areas": ["install"], "env": 2, "fresh": False, "wait": 60}})
    a = parse("run", "--schedule", "night")
    picked, areas = lab.the_list(a)
    assert [x.name for x in picked] == ["mac"] and areas == ["install"] and a.env == 2
    assert lab.run_command(a)[6:] == ["mac", "--areas", "install", "--wait", "60", "--schedule", "night"]
    for more in (["debian-13"], ["--areas", "tests"], ["--keep"], ["--env", "0"], ["--fresh"], ["--wait", "5"]):
        with pytest.raises(lab.hw.Stop, match="nothing added"):
            lab.the_list(parse("run", *more, "--schedule", "night"))
    with pytest.raises(lab.hw.Stop, match="No schedule"):
        lab.the_list(parse("run", "--schedule", "day"))
    with pytest.raises(lab.hw.Stop, match="Name the machines"):
        lab.the_list(parse("run"))


def test_a_schedule_with_a_name_taken_or_unfit_is_refused(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(lab, "schedules_file", lambda: tmp_path / "lab-schedules.json")
    lab.cmd_schedule_add(parse("schedule", "add", "night", "mac"))
    with pytest.raises(lab.hw.Stop, match="exists"):
        lab.cmd_schedule_add(parse("schedule", "add", "night", "debian-13"))
    with pytest.raises(lab.hw.Stop, match="lower-case"):
        lab.cmd_schedule_add(parse("schedule", "add", "Night Run", "mac"))
    lab.cmd_schedule_remove(parse("schedule", "remove", "night"))
    assert lab.read_schedules() == {}


def test_a_dry_run_prints_the_list_and_starts_nothing(monkeypatch, capsys) -> None:
    def no_run(*args, **kw):
        raise AssertionError("a dry run started something")

    monkeypatch.setattr(lab.subprocess, "run", no_run)
    monkeypatch.setattr(lab, "commit_words", lambda cwd: "abc1234 a subject")
    assert lab.cmd_run(parse("run", "mac", "--dry-run")) == 0
    out = capsys.readouterr().out
    assert "(mac)" in out and "Commit: env0's hiroleague at abc1234 a subject" in out
    assert "Time:" in out and "Download:" in out and "Nothing started" in out
