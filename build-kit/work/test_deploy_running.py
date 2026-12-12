"""The deploy says what the live core runs now before it restarts it (Ground B, phase 12): who, what, its name, since
when; a list it can't read is a note, never the deploy's outcome."""

import json
import subprocess
from datetime import UTC, datetime

import deploy as tr


def _plan(*deploys: str) -> tr.Plan:
    return tr.Plan(push=[], first=list(deploys), then=[], stops={})


def _said(monkeypatch, answer=None, fails: Exception | None = None, deploys=("hiroleague",)) -> list[str]:
    def run(cmd, **_kw):
        if fails:
            raise fails
        return subprocess.CompletedProcess(cmd, 0, json.dumps(answer), "")

    monkeypatch.setattr(tr.subprocess, "run", run)
    lines: list[str] = []
    tr.show_running(lines.append, _plan(*deploys))
    return lines


def test_the_running_work_is_named_with_who_what_and_since():
    since = datetime(2026, 12, 11, 15, 42, tzinfo=UTC)
    words = tr.running_words({"who": "CodeHiro", "what": "AI ask for review", "name": "commit 3f2a1c",
                              "since": since.isoformat().replace("+00:00", "Z")})
    local = since.astimezone()
    assert words == (f'CodeHiro: AI ask for review "commit 3f2a1c", since {local.strftime("%a")} '
                     f'{local.strftime("%I:%M %p").lstrip("0")}')
    assert tr.running_words({"who": "core", "what": "Hiro's answer", "name": None, "since": ""}) == (
        "the core: Hiro's answer")


def test_the_list_says_what_the_core_runs_and_leaves_the_jobs_out(monkeypatch):
    lines = _said(monkeypatch, {"running_now": [
        {"who": "core", "kind": "chat turn", "what": "Hiro's answer", "name": "Michel", "since": ""},
        {"who": "core", "kind": "job", "what": "Memory save", "name": None, "since": ""}]})
    assert lines == ['\nRunning now on the live core: the core: Hiro\'s answer "Michel". Its stop lets this finish '
                     "(35 s at most), then cuts it."]
    assert _said(monkeypatch, {"running_now": []}) == ["\nRunning now on the live core: nothing."]


def test_only_a_deploy_that_restarts_the_core_asks(monkeypatch):
    assert _said(monkeypatch, fails=AssertionError("asked"), deploys=("homehiro",)) == []


def test_a_core_that_doesnt_answer_is_a_note(monkeypatch):
    lines = _said(monkeypatch, fails=subprocess.TimeoutExpired("ssh", 30))
    assert len(lines) == 1 and lines[0].startswith("\nWhat the live core runs now wasn't read:")
