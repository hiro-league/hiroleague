"""Releases: the work, the notes, the changelog, a release commit and its tag, a failed release, the same commit again, a fix."""

import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

import release as rl
import version_rule as vr

AT = datetime(2026, 11, 30, 16, 42, tzinfo=UTC)
TASKS = {
    "a": rl.TaskInfo("a", "Every app shows its version", plan="Versioning"),
    "b": rl.TaskInfo("b", "Each deploy releases what it ships", "Its next patch, a changelog", "Versioning"),
    "c": rl.TaskInfo("c", "WhatsApp starts on a Mac"),
    "land": rl.TaskInfo("land", "Land Versioning", plan="Versioning", landing=True),
}
CORE_NOTES = """
### UI kit

#### Changed

- **Breaking:** `PageHeader` takes its actions in an `actions` snippet.
  Move each page's buttons into it.

### Core

#### Fixed

- WhatsApp reconnects by itself after the server restarts.

#### Added

- People can sign in with a passkey.
"""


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


def test_the_work_is_its_plans_then_its_tasks_with_what_each_touched_and_the_commits_no_task_brought():
    owner = {"1": "a", "2": "c", "3": "b", "4": "a", "5": "land", "6": "gone"}
    commits = [("1", False), ("2", False), ("3", False), ("4", False), ("5", True), ("6", False), ("7", False),
               ("8", True)]
    files = {"1": ["ui-kit/src/x.ts"], "3": ["hiroserver/hirocli/d.py", "build-kit/work/deploy.py"],
             "4": ["hiroserver/hiro-commons/v.py"], "2": ["hiroserver/channels/w.py"]}
    work = rl.work_of(commits, owner, TASKS, files, core=True)
    assert [(p.plan, [(t.task, t.commits, t.where) for t in p.tasks]) for p in work.plans] == [
        ("Versioning", [("a", ["1", "4"], ["Core", "Backend kit", "UI kit"]), ("b", ["3"], ["Core", "Internal"])])]
    assert [(t.task, t.title) for t in work.tasks] == [("c", "WhatsApp starts on a Mac")]
    assert work.outside == ["6", "7"]  # 6: a task hiro-work doesn't know; the merge commit 8 isn't counted
    assert work.as_event() == [
        {"plan": "Versioning", "tasks": [{"task": "a", "title": "Every app shows its version"},
                                         {"task": "b", "title": "Each deploy releases what it ships"}]},
        {"task": "c", "title": "WhatsApp starts on a Mac"},
    ]
    assert rl.summary(work) == "2 tasks in 1 plan, 1 more task, 2 commits outside any task"


def test_an_apps_work_names_the_folders_it_touched():
    assert rl.where_of(["frontend/src/lib/features/releases/A.svelte", "backend/src/codehiro/service/work.py",
                        "frontend/src/lib/features/releases/b.ts", "README.md"], core=False) == [
        "frontend/src/lib/features/releases", "backend/src/codehiro/service", "(top)"]


def test_a_file_belongs_to_its_component_tests_and_tooling_to_none():
    assert rl.component_of("device_apps/lib/main.dart") == ("Device app",)
    assert rl.component_of("hiroserver/hiro-commons/src/x.py") == ("Core", "Backend kit")
    assert rl.component_of("build-kit/Dockerfile") == ("Build kit",)
    assert rl.component_of("admin_frontend/src/x.svelte") == ("Core",)
    for internal in ("build-kit/work/deploy.py", "hiroserver/hirocli/tests/t.py", "docs/a.md", "README.md",
                     "ui-kit/src/x.test.ts"):
        assert rl.component_of(internal) == ("Internal",), internal


def test_the_core_repos_notes_are_read_per_component_and_kind_and_put_in_order():
    changes = rl.parse_notes(CORE_NOTES, core=True)
    assert [(c.component, c.kind) for c in changes] == [("Core", "Added"), ("Core", "Fixed"), ("UI kit", "Changed")]
    assert changes[2].items == ["**Breaking:** `PageHeader` takes its actions in an `actions` snippet. Move each "
                                "page's buttons into it."]
    assert rl.render(changes, core=True)[:6] == ["### Core", "", "#### Added", "", "- People can sign in with a "
                                                 "passkey.", ""]


def test_notes_the_deploy_cant_read_are_refused_with_their_line():
    with pytest.raises(rl.ReleaseError, match="line 1: 'Server' is no component"):
        rl.parse_notes("### Server\n#### Added\n- x\n", core=True)
    with pytest.raises(rl.ReleaseError, match="line 2: 'New' is no kind"):
        rl.parse_notes("### Core\n#### New\n- x\n", core=True)
    with pytest.raises(rl.ReleaseError, match="line 1: 'Added' is under no component"):
        rl.parse_notes("#### Added\n- x\n", core=True)
    with pytest.raises(rl.ReleaseError, match="line 2: text outside an item"):
        rl.parse_notes("### Fixed\nA paragraph.\n", core=False)
    with pytest.raises(rl.ReleaseError, match="no change written"):
        rl.parse_notes("### Fixed\n", core=False)
    assert rl.parse_notes("\nNo user-facing changes.\n", core=True) == []


def release_of(version=(0, 3, 14), build=87, notes="### Core\n#### Fixed\n- WhatsApp starts on a Mac.\n",
               piece=vr.CORE, name="Hiro League"):
    return rl.Release("hiroleague", piece, name, vr.Version(version, build=build), None,
                      notes=rl.parse_notes(notes, piece == vr.CORE))


def test_a_new_changelog_has_its_intro_then_the_release():
    text = rl.written(None, release_of(), AT)
    assert text.startswith("# Changelog\n\nEvery release of Hiro League")
    assert ("## Hiro League 0.3.14 · build 87 - Mon, Nov 30, 2026, 4:42 PM\n\n### Core\n\n#### Fixed\n\n"
            "- WhatsApp starts on a Mac.\n") in text


def test_the_next_release_goes_on_top_and_a_failed_one_before_it_is_marked_once():
    first = rl.written(None, release_of(), AT)
    second = rl.written(first, release_of((0, 3, 15), 88), datetime(2026, 12, 1, 9, 5, tzinfo=UTC), failed=["0.3.14"])
    assert second.index("0.3.15 · build 88") < second.index("0.3.14 · build 87")
    assert "## Hiro League 0.3.14 · build 87 - Mon, Nov 30, 2026, 4:42 PM [FAILED]\n" in second
    third = rl.written(second, release_of((0, 3, 16), 89), AT, failed=["0.3.14"])
    assert third.count("[FAILED]\n") == 1  # (the intro names the mark once, inline)


def test_an_apps_entry_says_the_hiro_league_it_needs_then_its_kinds():
    rel = release_of((0, 1, 7), 12, "### Fixed\n- **Reviews:** Comments stay on their line.\n", vr.APP, "CodeHiro")
    rel.built_with = "0.3.12"
    assert rl.entry(rel, AT) == ("## CodeHiro 0.1.7 · build 12 - Mon, Nov 30, 2026, 4:42 PM\n\n"
                                 "Needs Hiro League 0.3.12 or newer.\n\n### Fixed\n\n"
                                 "- **Reviews:** Comments stay on their line.\n")


def test_a_release_with_nothing_for_its_readers_says_so():
    assert "\nNo user-facing changes.\n" in rl.entry(release_of(notes="No user-facing changes."), AT)


def test_a_release_whose_notes_arent_written_cant_be_entered():
    rel = release_of()
    rel.notes = None
    with pytest.raises(rl.ReleaseError, match="aren't written"):
        rl.entry(rel, AT)
    assert rl.lines(rel) == ["notes not written yet (from no work of its own)"]


def test_the_release_event_carries_the_notes_and_the_work_they_came_from():
    rel = release_of()
    rel.commit, rel.kits = "abc", "0.3.12"
    rel.work = rl.Work(tasks=[rl.TaskWork("c", "WhatsApp starts on a Mac", "")], outside=["x"])
    fields = rl.event_fields(rel, failed=True)
    assert fields["version"] == "0.3.14" and fields["build"] == 87 and fields["failed"] is True
    assert (fields["piece"], fields["moved"], fields["kits"], fields["commit"]) == ("hiroleague", "patch", "0.3.12",
                                                                                     "abc")
    assert fields["changes"] == [{"component": "Core", "kind": "Fixed", "items": ["WhatsApp starts on a Mac."]}]
    assert fields["work"] == [{"task": "c", "title": "WhatsApp starts on a Mac"}] and fields["outside"] == 1
    assert "built_with" not in fields
    again = rl.said_before([{"step": "release", "repo": "hiroleague", "version": "0.3.14", **fields}], "hiroleague",
                           "0.3.14")
    assert again == rel.notes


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


def noted(rel: rl.Release) -> rl.Release:
    """A release whose notes the session wrote."""
    rel.notes = rl.parse_notes("### Fixed\n- **Rooms:** Each room shows who is home.\n", core=False)
    return rel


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
    with pytest.raises(rl.ReleaseError, match="aren't written"):
        rl.cut(app, "main", rel, head, at=AT)
    rel.notes = rl.parse_notes("### Added\n- **Rooms:** Each room shows who is home.\n", core=False)
    made = rl.cut(app, "main", rel, head, at=AT)
    assert git(app, "rev-parse", "main") == made and git(app, "rev-parse", "v0.1.0^{commit}") == made
    assert git(app, "show", "--name-only", "--format=%s", made).splitlines() == [
        "Release HomeHiro 0.1.0, build 1", "", "CHANGELOG.md"]
    assert "- **Rooms:** Each room shows who is home." in (app / "CHANGELOG.md").read_text(encoding="utf-8")
    assert git(app, "status", "--porcelain") == "M a.py"  # the changelog is clean, Michel's edit kept
    assert vr.of(app, vr.APP, made, edits=False).carried == "0.1.0+b1"  # the build reads it as the release


def test_the_same_commit_again_is_the_same_release_and_a_fix_takes_the_next_patch(app: Path):
    head = git(app, "rev-parse", "HEAD")
    first = noted(rl.prepare(app, "homehiro", vr.APP, "HomeHiro", head, None, [], {}))
    made = rl.cut(app, "main", first, head, at=AT)
    again = rl.prepare(app, "homehiro", vr.APP, "HomeHiro", made, None, [], {})
    assert again.again and again.version.carried == "0.1.0+b1" and again.commit == made
    fix = [merged(app, "fix", "b.py")]
    fixed = rl.prepare(app, "homehiro", vr.APP, "HomeHiro", git(app, "rev-parse", "HEAD"), None, fix,
                       {"fix": rl.TaskInfo("fix", "The fix")})
    assert fixed.version.carried == "0.1.1+b2" and fixed.moved == "patch"
    assert [t.title for t in fixed.work.tasks] == ["The fix"] and not fixed.work.outside  # since v0.1.0 only
    rl.cut(app, "main", noted(fixed), git(app, "rev-parse", "HEAD"), failed=["0.1.0"], at=AT)
    log = (app / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## HomeHiro 0.1.1 · build 2" in log and "## HomeHiro 0.1.0 · build 1 - Mon, Nov 30, 2026, 4:42 PM [FAILED]" \
        in log


def test_a_release_refuses_a_branch_that_moved_or_a_changelog_with_edits(app: Path):
    head = git(app, "rev-parse", "HEAD")
    rel = noted(rl.prepare(app, "homehiro", vr.APP, "HomeHiro", head, None, [], {}))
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
    assert [t.task for t in rel.work.tasks] == ["rooms"] and not rel.work.outside


def test_an_old_tag_behind_what_runs_doesnt_start_the_notes(app: Path):
    git(app, "tag", "v0.0.9")  # a publish's tag, before releases were deploys
    old = merged(app, "old", "o.py")
    live = git(app, "rev-parse", "HEAD")
    new = merged(app, "rooms", "a.py")
    tasks = {"old": rl.TaskInfo("old", "Old"), "rooms": rl.TaskInfo("rooms", "Rooms")}
    rel = rl.prepare(app, "homehiro", vr.APP, "HomeHiro", git(app, "rev-parse", "HEAD"), live, [old, new], tasks)
    assert [t.task for t in rel.work.tasks] == ["rooms"] and rel.version.release == "0.1.0"


def test_a_release_and_its_tag_reach_a_remote_with_one_push(app: Path, tmp_path: Path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    head = git(app, "rev-parse", "HEAD")
    rel = noted(rl.prepare(app, "homehiro", vr.APP, "HomeHiro", head, None, [], {}))
    made = rl.cut(app, "main", rel, head, at=AT)
    git(app, "push", "-q", str(remote), "main:main", f"refs/tags/{rel.tag}")
    assert vr.of(tmp_path, vr.APP, "refs/heads/main", git_dir=remote).carried == "0.1.0+b1"
    assert subprocess.run(["git", "--git-dir", str(remote), "rev-parse", "v0.1.0^{commit}"], capture_output=True,
                          text=True, check=True).stdout.strip() == made


def test_the_material_lists_the_work_and_the_notes_are_read_from_their_own_file(app: Path, tmp_path: Path):
    events = [merged(app, "rooms", "frontend/src/lib/features/rooms/Rooms.svelte")]
    head = git(app, "rev-parse", "HEAD")
    rel = rl.prepare(app, "homehiro", vr.APP, "HomeHiro", head, None, events,
                     {"rooms": rl.TaskInfo("rooms", "Rooms show who is home", "Each room's card", "Presence")})
    folder = tmp_path / "releases"
    text = rl.write_material(rel, app, folder).read_text(encoding="utf-8")
    assert f"Write this release's notes to: {folder / f'homehiro-0.1.0-{head[:9]}.md'}" in text
    assert f"The release, its stops and its notes: {rl.STANDARD}" in text
    assert "## Plan: Presence" in text and "### Task rooms: Rooms show who is home" in text
    assert "Touches: frontend/src/lib/features/rooms" in text and "About: Each room's card" in text
    assert "## Commits outside any task" in text  # the first commit (the pyproject), no task's
    assert rl.read_notes(rel, folder) is None
    rel.notes_file(folder).write_text("### Added\n- **Rooms:** Each room shows who is home.\n", encoding="utf-8")
    assert [c.kind for c in rl.read_notes(rel, folder)] == ["Added"]
    rel.notes_file(folder).write_text("Rooms are better.\n", encoding="utf-8")
    with pytest.raises(rl.ReleaseError, match="homehiro-0.1.0-.*line 1: text outside an item"):
        rl.read_notes(rel, folder)
