"""hiro-work lab: the command a run is, and the queue it reaches (fresh-install/machines.py)."""

import argparse

import lab


def parse(*argv: str) -> argparse.Namespace:
    p = argparse.ArgumentParser()
    lab.add_parser(p.add_subparsers(dest="cmd"))
    return p.parse_args(["lab", *argv])


def test_a_run_is_the_fresh_install_test_on_the_machines_named_with_its_flags() -> None:
    a = parse("run", "mac", "windows-10", "--keep", "--wait", "30")
    assert a.env == 0 and a.func is lab.cmd_run
    assert lab.run_command(a) == ["uv", "run", "--project", "hiroserver", "python", "build-kit/fresh-install/fresh.py",
                                  "mac", "windows-10", "--areas", "install", "--keep", "--wait", "30.0"]
    assert lab.run_command(parse("run", "all", "--fresh", "--env", "2"))[-4:] == ["all", "--areas", "install", "--fresh"]
    assert lab.run_command(parse("run", "mac", "--areas", "all"))[-2:] == ["--areas", "all"]


def test_the_lab_reads_the_queue_beside_it() -> None:
    assert {"windows-11", "windows-10", "ubuntu-24.04", "debian-13", "mac"} <= set(lab.queue().MACHINES)
