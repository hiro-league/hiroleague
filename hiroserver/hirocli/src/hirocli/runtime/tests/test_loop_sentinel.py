"""The loop-stall sentinel names where a held loop spent its time."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import traceback
from pathlib import Path

import pytest

from hirocli.runtime import loop_sentinel
from hirocli.runtime.loop_sentinel import place, places, said


def _frame(filename: str, lineno: int, name: str) -> traceback.FrameSummary:
    return traceback.FrameSummary(filename, lineno, name, lookup_line=False)


def test_a_place_names_the_cores_frames_then_what_they_are_inside_of(tmp_path: Path) -> None:
    core = tmp_path / "hirocli"
    stack = traceback.StackSummary.from_list([
        _frame(str(tmp_path / "asyncio" / "events.py"), 88, "_run"),
        _frame(str(core / "runtime" / "site_names.py"), 188, "_apply"),
        _frame(str(core / "runtime" / "site_names.py"), 111, "_publisher_for_ip"),
        _frame(str(core / "runtime" / "name_publisher.py"), 121, "__init__"),
        _frame("<frozen importlib._bootstrap>", 1360, "_find_and_load"),
        _frame(str(tmp_path / "zeroconf" / "__init__.py"), 25, "<module>"),
        _frame("<frozen importlib._bootstrap>", 1360, "_find_and_load"),
        _frame(str(tmp_path / "zeroconf" / "_core.py"), 40, "<module>"),
    ])
    assert place(stack, [core]) == (
        "runtime/name_publisher.py:121 __init__ ← runtime/site_names.py:111 _publisher_for_ip ← "
        "runtime/site_names.py:188 _apply · in zeroconf/__init__.py:25 <module> → zeroconf/_core.py:40 <module>"
    )


def test_a_place_deep_in_a_library_names_the_first_frame_and_the_innermost_few(tmp_path: Path) -> None:
    core = tmp_path / "hirocli"
    lib = [_frame(str(tmp_path / "lib" / f"m{i}.py"), i, f"f{i}") for i in range(8)]
    stack = traceback.StackSummary.from_list([_frame(str(core / "admin" / "auth.py"), 167, "__call__"), *lib])
    assert place(stack, [core]) == (
        "admin/auth.py:167 __call__ · in lib/m0.py:0 f0 … lib/m4.py:4 f4 → lib/m5.py:5 f5 → lib/m6.py:6 f6 → "
        "lib/m7.py:7 f7"
    )


def test_a_place_with_none_of_the_cores_frames_is_where_the_stack_ends(tmp_path: Path) -> None:
    stack = traceback.StackSummary.from_list([_frame(str(tmp_path / "asyncio" / "events.py"), 88, "_run")])
    assert place(stack, [tmp_path / "hirocli"]) == "asyncio/events.py:88 _run"


def test_samples_at_one_place_one_after_the_other_are_one() -> None:
    found = places(["a", "a", "a", "b", "a"], 0.5)
    assert found == [("a", 1.5), ("b", 0.5), ("a", 0.5)]
    assert said(found) == "a (1.5 s), then b (0.5 s), then a (0.5 s)"


def _hold_the_loop(seconds: float) -> None:
    time.sleep(seconds)  # the blocking call the sentinel must name


@pytest.mark.asyncio
async def test_a_held_loop_is_one_warning_naming_the_call_that_held_it(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="RUNTIME.LOOP")
    sentinel = asyncio.create_task(loop_sentinel.run_loop_stall_sentinel(warn_s=0.2, every_s=0.05, sample_s=0.1))
    await asyncio.sleep(0.2)
    _hold_the_loop(0.8)
    for _ in range(40):  # the line is written once the loop answers again
        await asyncio.sleep(0.05)
        stalls = [r for r in caplog.records if r.name == "RUNTIME.LOOP" and r.levelno == logging.WARNING]
        if stalls:
            break
    sentinel.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await sentinel
    assert len(stalls) == 1
    assert "event loop stalled" in stalls[0].getMessage()
    assert "_hold_the_loop" in stalls[0].getMessage()


@pytest.mark.asyncio
async def test_a_loop_that_answers_is_never_reported(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="RUNTIME.LOOP")
    sentinel = asyncio.create_task(loop_sentinel.run_loop_stall_sentinel(warn_s=0.3, every_s=0.05, sample_s=0.1))
    await asyncio.sleep(0.5)
    sentinel.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await sentinel
    assert not [r for r in caplog.records if r.name == "RUNTIME.LOOP" and r.levelno == logging.WARNING]


def test_a_stuck_loop_is_judged_only_once_the_core_is_ready_and_once_per_stall() -> None:
    """Ground B, phase 12: a slow start is never a stuck core; once ready, a loop held past its limit is, once; the
    heartbeat goes on meanwhile."""
    stuck: list[float] = []
    beats: list[str] = []

    async def scenario() -> None:
        watcher = loop_sentinel.LoopWatcher(stuck_after_s=lambda: 0.3, on_stuck=lambda held, at: stuck.append(held),
                                            warn_s=0.1, every_s=0.02, sample_s=0.05, heartbeat_s=0.05,
                                            notify=lambda m: beats.append(m) or True)
        watcher.watch(asyncio.get_running_loop())
        watcher.start()
        await asyncio.sleep(0.1)
        _hold_the_loop(0.6)  # starting: held past the limit, not judged
        await asyncio.sleep(0.1)
        assert stuck == []
        watcher.ready()
        _hold_the_loop(0.7)
        await asyncio.sleep(0.1)
        watcher.stop()

    asyncio.run(scenario())
    assert len(stuck) == 1 and stuck[0] >= 0.3
    assert len(beats) >= 3 and set(beats) == {"WATCHDOG=1"}
