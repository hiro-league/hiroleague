"""The version rule: a release, a new line, a dev build, edits, the same commit again, a first release, each piece."""

import subprocess
from pathlib import Path

import pytest

import version_rule as vr

TAGS = vr.release_tags(["v0.2.0", "v0.3.0", "v0.3.1", "device/v0.1.0", "phase-1", "v0.3.x"], "v")


def test_only_the_pieces_own_release_tags_count():
    assert TAGS == [(0, 2, 0), (0, 3, 0), (0, 3, 1)]
    assert vr.release_tags(["v0.3.0", "device/v0.1.0", "device/v0.1.1"], "device/v") == [(0, 1, 0), (0, 1, 1)]


def test_a_tagged_commit_is_that_release_and_its_build_counts_every_release_up_to_it():
    v = vr.work_out((0, 3), TAGS, (0, 3, 1), since=0, commit="1a2b3c4d5e6f", edited=False)
    assert v.carried == "0.3.1+b3" and v.release == "0.3.1" and v.build == 3


def test_the_same_commit_deployed_again_is_the_same_release():
    first = vr.work_out((0, 3), TAGS, (0, 3, 0), 0, "abc", False)
    assert vr.work_out((0, 3), TAGS, (0, 3, 0), 0, "abc", False) == first and first.carried == "0.3.0+b2"


def test_an_untagged_commit_is_a_dev_build_of_the_next_patch():
    v = vr.work_out((0, 3), TAGS, None, since=4, commit="1a2b3c4d5e6f", edited=False)
    assert v.carried == "0.3.2.dev4+g1a2b3c4d5" and v.build is None


def test_uncommitted_edits_mark_a_dev_build_even_on_a_tagged_commit():
    v = vr.work_out((0, 3), TAGS, (0, 3, 1), since=0, commit="1a2b3c4d5e6f", edited=True)
    assert v.carried == "0.3.2.dev0+g1a2b3c4d5.dirty"


def test_a_new_line_starts_at_its_patch_zero():
    assert vr.work_out((0, 4), TAGS, None, 7, "abc", False).release == "0.4.0"
    assert vr.next_release((0, 4), TAGS).carried == "0.4.0+b4"


def test_a_first_release_has_build_one():
    assert vr.next_release((0, 1), []).carried == "0.1.0+b1"
    assert vr.work_out((0, 1), [], None, 12, "abc", False).carried == "0.1.0.dev12+gabc"


def test_the_next_release_follows_the_highest_patch_on_its_line():
    assert vr.next_release((0, 3), TAGS).carried == "0.3.2+b4"


def test_the_line_is_read_from_a_pyproject_or_a_pubspec():
    assert vr.line_of('[project]\nname = "x"\nversion = "0.3.0"\n', vr.CORE) == (0, 3)
    assert vr.line_of("name: hiro\nversion: 0.1.0+1\n", vr.DEVICE) == (0, 1)
    with pytest.raises(vr.VersionError):
        vr.line_of('[project]\nversion = "next"\n', vr.APP)


def test_a_stamp_sets_the_version_and_pins_the_core_packages_on_each_other_only():
    text = ('[project]\nname = "hirocli"\nversion = "0.3.0"\ndependencies = [\n    "hiro-commons~=0.3.0",\n'
            '    "hirogate~=0.3.0",\n    "httpx>=0.28",\n]\n[tool.ruff]\ntarget-version = "py312"\n')
    out = vr.stamp(text, "0.3.2.dev4+g1a2b3c4d5")
    assert 'version = "0.3.2.dev4+g1a2b3c4d5"' in out and 'target-version = "py312"' in out
    assert '"hiro-commons==0.3.2.dev4+g1a2b3c4d5"' in out and '"hirogate==0.3.2.dev4+g1a2b3c4d5"' in out
    assert '"httpx>=0.28"' in out
    with pytest.raises(vr.VersionError):
        vr.stamp("[project]\nname = 'x'\n", "1.0.1")


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def commit(repo: Path, path: str, text: str) -> None:
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(text, encoding="utf-8")
    git(repo, "add", path)
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", path)


@pytest.fixture
def core(tmp_path: Path) -> Path:
    repo = tmp_path / "core"
    repo.mkdir()
    git(repo, "init", "-q")
    commit(repo, "hiroserver/hiroleague/pyproject.toml", '[project]\nname = "hiroleague"\nversion = "0.3.0"\n')
    commit(repo, "device_apps/pubspec.yaml", "name: hiro\nversion: 0.1.0+1\n")
    return repo


def test_a_repo_is_read_the_same_from_its_work_tree_and_its_bare_copy(core: Path, tmp_path: Path):
    git(core, "tag", "v0.2.0", "HEAD~1")
    commit(core, "a.txt", "a")
    head = git(core, "rev-parse", "HEAD")
    v = vr.of(core)
    assert v.carried == f"0.3.0.dev2+g{head[:9]}"
    bare = tmp_path / "core.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(core), str(bare)], check=True)
    assert vr.of(tmp_path, git_dir=bare, rev="HEAD") == v and vr.piece_of(tmp_path, bare) == vr.CORE


def test_a_tag_makes_it_a_release_and_edits_make_it_a_dev_build_again(core: Path):
    git(core, "tag", "v0.3.0")
    assert vr.of(core).carried == "0.3.0+b1"
    (core / "device_apps" / "pubspec.yaml").write_text("name: hiro\nversion: 0.1.0+2\n", encoding="utf-8")
    assert vr.of(core).carried.endswith(".dirty") and vr.of(core).release == "0.3.1"
    assert vr.of(core, edits=False).carried == "0.3.0+b1"  # a build from the commit alone


def test_the_device_app_counts_its_own_tags_and_its_own_commits(core: Path):
    git(core, "tag", "device/v0.1.0")
    commit(core, "hiroserver/x.py", "x")  # the core's, not the device app's
    commit(core, "device_apps/lib.dart", "y")
    v = vr.of(core, vr.DEVICE)
    assert v.release == "0.1.1" and v.dev == 1
    git(core, "tag", "device/v0.1.1")
    assert vr.of(core, vr.DEVICE).carried == "0.1.1+b2"
    assert vr.of(core).release == "0.3.0"  # the device app's tags are no core release


def test_an_app_repo_is_an_app(tmp_path: Path):
    repo = tmp_path / "app"
    repo.mkdir()
    git(repo, "init", "-q")
    commit(repo, "backend/pyproject.toml", '[project]\nname = "homehiro"\nversion = "0.1.0"\n')
    assert vr.piece_of(repo) == vr.APP and vr.of(repo).release == "0.1.0"
