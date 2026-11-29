"""Releases: the notes, the changelog, a release commit and its tag, a failed release, the same commit again, a fix."""

import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

import release as rl
import version_rule as vr

AT = datetime(2026, 11, 30, 16, 42, tzinfo=UTC)
TASKS = {
    "a": rl.TaskInfo("a", "Every app shows its version", "Versioning"),
    "b": rl.TaskInfo("b", "Each deploy releases what it ships", "Versioning"),
    "c": rl.TaskInfo("c", "WhatsApp starts on a Mac"),
    "land": rl.TaskInfo("land", "Land Versioning", "Versioning", landing=True),
}


def test_what_a_release_moved():
    assert rl.moved((0, 3, 13), (0, 3, 14)) == "patch"
    assert rl.moved((0, 3, 14), (0, 4, 0)) == "minor"
    assert rl.moved((0, 4, 2), (1, 0, 0)) == "major"
    assert rl.moved(None, (0, 3, 0)) == "minor" and rl.moved(None, (1, 0, 0)) == "major"


def test_a_commit_is_the_task_whose_merge_named_it_a_landing_last():
    events = [
        {"step": "commits", "repo": "r", "how": "land", "task": "land", "commits": ["1", "2"]},
        {"step": "commits", "repo": "r", "how": "plan", "task": "a", "commits": ["1"]},
        {"step": "commits", "repo": "r", "how": "merge", "task": "c", "commits": ["3"]},
        {"step": "commits", "repo": "r", "how": "deploy", "task": "deploy-x", "commits": ["1", "2", "3"]},
        {"step": "commits", "repo": "other", "how": "merge", "task": "b", "commits": ["2"]},
    ]
    assert rl.owners(events, "r") == {"1": "a", "2": "land", "3": "c"}


def test_the_notes_are_a_line_per_plan_then_per_task_and_count_what_no_task_brought():
    owner = {"1": "a", "2": "c", "3": "b", "4": "a", "5": "land", "6": "gone"}
    commits = [("1", False), ("2", False), ("3", False), ("4", False), ("5", True), ("6", False), ("7", False),
               ("8", True)]
    notes = rl.notes_of(commits, owner, TASKS)
    assert [(p.plan, [t.task for t in p.tasks]) for p in notes.plans] == [("Versioning", ["a", "b"])]
    assert [t.note for t in notes.tasks] == ["WhatsApp starts on a Mac"]
    assert notes.outside == 2  # 6 (a task hiro-work doesn't know) and 7; the merge commit 8 isn't counted
    assert notes.as_event() == [
        {"plan": "Versioning", "tasks": [{"task": "a", "note": "Every app shows its version"},
                                         {"task": "b", "note": "Each deploy releases what it ships"}]},
        {"task": "c", "note": "WhatsApp starts on a Mac"},
    ]


def test_the_core_repos_notes_sit_under_core_or_kits_by_the_files_each_task_changed():
    notes = rl.notes_of([("1", False), ("2", False), ("3", False)], {"1": "a", "2": "b", "3": "c"}, TASKS, {"a"})
    assert [(p.plan, p.part, [t.task for t in p.tasks]) for p in notes.plans] == [
        ("Versioning", "kits", ["a"]), ("Versioning", "core", ["b"])]
    rel = rl.Release("hiroleague", vr.CORE, "Hiro League", vr.Version((0, 3, 14), build=87), (0, 3, 13), notes=notes)
    assert rl.lines(rel) == ["Core:", "- Versioning:", "  - Each deploy releases what it ships",
                             "- WhatsApp starts on a Mac", "Kits:", "- Versioning:", "  - Every app shows its version"]


def release_of(version=(0, 3, 14), build=87, notes=None, piece=vr.CORE, name="Hiro League"):
    return rl.Release("hiroleague", piece, name, vr.Version(version, build=build), None,
                      notes=notes or rl.Notes(tasks=[rl.TaskNote("c", "WhatsApp starts on a Mac", "core")]))


def test_a_new_changelog_has_its_intro_then_the_release():
    text = rl.written(None, release_of(), AT)
    assert text.startswith("# Changelog\n\nEvery release of Hiro League")
    assert "## Hiro League 0.3.14 · build 87 - Mon, Nov 30, 2026, 4:42 PM\n\n### Core\n\n- WhatsApp starts on a Mac\n" \
        in text


def test_the_next_release_goes_on_top_and_a_failed_one_before_it_is_marked_once():
    first = rl.written(None, release_of(), AT)
    second = rl.written(first, release_of((0, 3, 15), 88), datetime(2026, 12, 1, 9, 5, tzinfo=UTC), failed=["0.3.14"])
    assert second.index("0.3.15 · build 88") < second.index("0.3.14 · build 87")
    assert "## Hiro League 0.3.14 · build 87 - Mon, Nov 30, 2026, 4:42 PM [FAILED]\n" in second
    third = rl.written(second, release_of((0, 3, 16), 89), AT, failed=["0.3.14"])
    assert third.count("[FAILED]\n") == 1  # (the intro names the mark once, inline)


def test_an_apps_notes_have_no_groups_and_say_commits_outside_a_task():
    rel = release_of((0, 1, 7), 12, rl.Notes(tasks=[rl.TaskNote("t", "Rooms show who is home")], outside=1),
                     piece=vr.APP, name="HomeHiro")
    text = rl.entry(rel, AT)
    assert text == ("## HomeHiro 0.1.7 · build 12 - Mon, Nov 30, 2026, 4:42 PM\n\n- Rooms show who is home\n"
                    "- 1 commit made outside any task\n")


def test_the_release_event_carries_what_codehiro_reads():
    rel = release_of()
    rel.commit, rel.kits = "abc", "0.3.12"
    fields = rl.event_fields(rel, failed=True)
    assert fields["version"] == "0.3.14" and fields["build"] == 87 and fields["failed"] is True
    assert (fields["piece"], fields["moved"], fields["kits"], fields["commit"]) == ("hiroleague", "patch", "0.3.12",
                                                                                     "abc")
    assert "built_with" not in fields and fields["notes"] == [{"task": "c", "note": "WhatsApp starts on a Mac",
                                                               "part": "core"}]


def test_a_later_good_release_event_takes_the_failed_mark_off():
    events = [{"step": "release", "repo": "r", "version": "0.1.1", "failed": True},
              {"step": "release", "repo": "r", "version": "0.1.2", "failed": True},
              {"step": "release", "repo": "r", "version": "0.1.1", "failed": False}]
    assert rl.failed_versions(events, "r") == {"0.1.2"}


def test_newer_reads_three_numbers_and_no_release_is_older_than_any():
    assert rl.newer("0.3.15.dev4+g1", "0.3.14") and not rl.newer("0.3.14", "0.3.14")
    assert rl.newer("0.3.0", None) and not rl.newer(None, "0.3.0")


# ---------------------------------------------------------------------------------------- on a real repo


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()


def commit(repo: Path, path: str, text: str, message: str | None = None) -> str:
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(text, encoding="utf-8")
    git(repo, "add", path)
    git(repo, "commit", "-q", "-m", message or path)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def app(tmp_path: Path, monkeypatch) -> Path:
    """An app's repo on main, its identity set for the release commit and tag."""
    repo = tmp_path / "homehiro"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "user.email", "t@t")
    commit(repo, "backend/pyproject.toml", '[project]\nname = "homehiro"\nversion = "0.1.0"\n')
    return repo


def merged(repo: Path, task: str, path: str) -> dict:
    """A task's merge: its commit, and the commits event its merge would write."""
    sha = commit(repo, path, task)
    return {"step": "commits", "repo": "homehiro", "how": "merge", "task": task, "commits": [sha]}


def test_a_release_is_committed_alone_and_tagged_and_the_checkout_follows(app: Path):
    events = [merged(app, "rooms", "a.py")]
    tasks = {"rooms": rl.TaskInfo("rooms", "Rooms show who is home")}
    (app / "a.py").write_text("an edit of Michel's", encoding="utf-8")  # his work in env0 stays as it is
    head = git(app, "rev-parse", "HEAD")
    rel = rl.prepare(app, "homehiro", vr.APP, "HomeHiro", head, None, events, tasks)
    assert (rel.version.carried, rel.again, rel.moved) == ("0.1.0+b1", False, "minor")
    made = rl.cut(app, "main", rel, head, at=AT)
    assert git(app, "rev-parse", "main") == made and git(app, "rev-parse", "v0.1.0^{commit}") == made
    assert git(app, "show", "--name-only", "--format=%s", made).splitlines() == [
        "Release HomeHiro 0.1.0, build 1", "", "CHANGELOG.md"]
    assert "- Rooms show who is home" in (app / "CHANGELOG.md").read_text(encoding="utf-8")
    assert git(app, "status", "--porcelain") == "M a.py"  # the changelog is clean, Michel's edit kept
    assert vr.of(app, vr.APP, made, edits=False).carried == "0.1.0+b1"  # the build reads it as the release


def test_the_same_commit_again_is_the_same_release_and_a_fix_takes_the_next_patch(app: Path):
    head = git(app, "rev-parse", "HEAD")
    first = rl.prepare(app, "homehiro", vr.APP, "HomeHiro", head, None, [], {})
    made = rl.cut(app, "main", first, head, at=AT)
    again = rl.prepare(app, "homehiro", vr.APP, "HomeHiro", made, None, [], {})
    assert again.again and again.version.carried == "0.1.0+b1" and again.commit == made
    fix = [merged(app, "fix", "b.py")]
    fixed = rl.prepare(app, "homehiro", vr.APP, "HomeHiro", git(app, "rev-parse", "HEAD"), None, fix,
                       {"fix": rl.TaskInfo("fix", "The fix")})
    assert fixed.version.carried == "0.1.1+b2" and fixed.moved == "patch"
    assert [t.note for t in fixed.notes.tasks] == ["The fix"] and not fixed.notes.outside  # since v0.1.0 only
    rl.cut(app, "main", fixed, git(app, "rev-parse", "HEAD"), failed=["0.1.0"], at=AT)
    log = (app / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## HomeHiro 0.1.1 · build 2" in log and "## HomeHiro 0.1.0 · build 1 - Mon, Nov 30, 2026, 4:42 PM [FAILED]" \
        in log


def test_a_release_refuses_a_branch_that_moved_or_a_changelog_with_edits(app: Path):
    head = git(app, "rev-parse", "HEAD")
    rel = rl.prepare(app, "homehiro", vr.APP, "HomeHiro", head, None, [], {})
    commit(app, "c.py", "c")
    with pytest.raises(rl.ReleaseError, match="moved since"):
        rl.cut(app, "main", rel, head)
    (app / "CHANGELOG.md").write_text("by hand", encoding="utf-8")
    git(app, "add", "CHANGELOG.md")
    with pytest.raises(rl.ReleaseError, match="has edits"):
        rl.cut(app, "main", rel, git(app, "rev-parse", "HEAD"))
    assert not git(app, "tag", "--list")


def test_a_first_releases_notes_run_from_what_runs_live(app: Path):
    live = git(app, "rev-parse", "HEAD")
    events = [merged(app, "rooms", "a.py")]
    rel = rl.prepare(app, "homehiro", vr.APP, "HomeHiro", git(app, "rev-parse", "HEAD"), live, events,
                     {"rooms": rl.TaskInfo("rooms", "Rooms")})
    assert [t.task for t in rel.notes.tasks] == ["rooms"] and rel.notes.outside == 0


def test_an_old_tag_behind_what_runs_doesnt_start_the_notes(app: Path):
    git(app, "tag", "v0.0.9")  # a publish's tag, before releases were deploys
    old = merged(app, "old", "o.py")
    live = git(app, "rev-parse", "HEAD")
    new = merged(app, "rooms", "a.py")
    tasks = {"old": rl.TaskInfo("old", "Old"), "rooms": rl.TaskInfo("rooms", "Rooms")}
    rel = rl.prepare(app, "homehiro", vr.APP, "HomeHiro", git(app, "rev-parse", "HEAD"), live, [old, new], tasks)
    assert [t.task for t in rel.notes.tasks] == ["rooms"] and rel.version.release == "0.1.0"


def test_a_release_and_its_tag_reach_a_remote_with_one_push(app: Path, tmp_path: Path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    head = git(app, "rev-parse", "HEAD")
    rel = rl.prepare(app, "homehiro", vr.APP, "HomeHiro", head, None, [], {})
    made = rl.cut(app, "main", rel, head, at=AT)
    git(app, "push", "-q", str(remote), "main:main", f"refs/tags/{rel.tag}")
    assert vr.of(tmp_path, vr.APP, "refs/heads/main", git_dir=remote).carried == "0.1.0+b1"
    assert subprocess.run(["git", "--git-dir", str(remote), "rev-parse", "v0.1.0^{commit}"], capture_output=True,
                          text=True, check=True).stdout.strip() == made
