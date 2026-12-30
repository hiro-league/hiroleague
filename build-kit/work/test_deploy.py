"""The deploy's choices: what lacks what, what stops it, the order (the core first, the rest side by side)."""

import sys
from datetime import datetime

import pytest

import hiro_work as hw
import deploy as tr


def facts(repo, github=(), live=(), **kw):
    return tr.Facts(repo=repo, head="h", github_lacks=list(github), live_lacks=list(live), **kw)


def test_the_core_deploys_alone_first_and_the_apps_and_aicam_side_by_side_after_it():
    plan = tr.make_plan([facts("hiroleague", live=["a"]), facts("homehiro", live=["b"]), facts("aicam", live=["c"]),
                         facts("nethiro")])
    assert plan.first == ["hiroleague"]
    assert plan.then == ["homehiro", "aicam"]
    assert plan.deploys == ["hiroleague", "homehiro", "aicam"]


def test_without_a_core_change_the_apps_go_first_and_together():
    plan = tr.make_plan([facts("hiroleague"), facts("homehiro", live=["b"]), facts("nethiro", live=["c"])])
    assert plan.first == []
    assert plan.then == ["homehiro", "nethiro"]


def test_github_gets_every_repo_it_lacks_commits_of_and_hiro_docs_goes_to_simone_beside_the_apps():
    plan = tr.make_plan([facts("homehiro", github=["a"], live=["a"]), facts("hiro-docs", github=["d"], live=["d"]),
                         facts("nethiro", live=["n"])])
    assert plan.push == ["homehiro", "hiro-docs"]
    assert plan.deploys == ["homehiro", "hiro-docs", "nethiro"]


def test_hiro_docs_has_no_deploy_hook_so_the_push_itself_is_its_deploy():
    assert tr.DEPLOY["hiro-docs"] in tr.NO_HOOK and tr.DEPLOY["aicam"] in tr.NO_HOOK
    assert tr.DEPLOY["codehiro"] not in tr.NO_HOOK


def test_a_repo_live_already_has_but_github_lacks_is_pushed_not_deployed():
    plan = tr.make_plan([facts("trainhiro", github=["a"])])
    assert plan.push == ["trainhiro"] and plan.deploys == []


def test_nothing_new_anywhere_is_an_empty_plan():
    plan = tr.make_plan([facts(r) for r in hw.REPOS])
    assert plan.empty and not plan.stops


@pytest.mark.parametrize("kw, words", [
    ({"github_ahead": True}, "GitHub has commits"),
    ({"live_ahead": True}, "the server has commits"),
    ({"server_ahead": True}, "the server has commits"),
    ({"live_dirty": 2}, "uncommitted"),
    ({"error": "GitHub couldn't be read: x"}, "couldn't be read"),
])
def test_anything_but_a_fast_forward_stops_the_deploy(kw, words):
    plan = tr.make_plan([facts("aicam", live=["a"], **kw), facts("homehiro", live=["b"])])
    assert list(plan.stops) == ["aicam"]
    assert words in plan.stops["aicam"][0]


def test_a_deploy_covers_the_repos_named_in_the_standards_order_or_every_repo():
    assert tr.choose([]) == hw.REPOS
    assert tr.choose(["nethiro", "hiroleague"]) == ["hiroleague", "nethiro"]
    with pytest.raises(hw.Stop):
        tr.choose(["nope"])


def test_a_deploy_counts_only_when_its_hook_says_so():
    assert tr.deployed("homehiro", "remote: homehiro: copying the database\nremote: homehiro: deployed\n")
    assert not tr.deployed("homehiro", "remote: homehiro: not deployed: the build failed\n")
    assert not tr.deployed("homehiro", "remote: nethiro: deployed\n")
    assert tr.deployed("hiroleague", "remote: hiroleague: deployed 20261116T101500Z-9a01574: http://... answers.\n")
    assert not tr.deployed("hiroleague", "remote: hiroleague: deploying 9a01574 as release 2026...\n")


def test_error_lines_are_counted_and_camera_addresses_hidden():
    log = ("INFO started\nERROR frigate: rtsp://user:pw@192.168.1.21:554/stream1 timed out\n"
           "Traceback (most recent call last):\nWARNING slow\nCRITICAL gone\n")
    count, shown = tr.error_lines(log, limit=2)
    assert count == 3
    assert shown[0] == "ERROR frigate: rtsp://<redacted> timed out"
    assert "pw@" not in "".join(shown)


def test_aicam_says_what_may_need_a_restart_by_top_folder():
    hints = tr.restart_hints(["talker/app.py", "talker/Dockerfile", "docs/x.md", "host/etc/x.conf", "README.md"])
    assert hints == ["host: sudo ~/aicam/host/install.sh, then ~/aicam/host/check.sh",
                     "talker: docker compose up -d talker"]


def test_a_new_apps_empty_github_repo_lacks_every_commit(tmp_path, monkeypatch):
    repo, origin = tmp_path / "env0" / "evalhiro", tmp_path / "origin.git"
    repo.mkdir(parents=True)
    hw.git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    hw.git(repo, "init", "-q", "-b", "main")
    for m in ("skeleton", "pages"):
        hw.git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", m)
    hw.git(repo, "remote", "add", "origin", str(origin))
    monkeypatch.setattr(hw, "repo_dir", lambda env, r: tmp_path / f"env{env}" / r)
    f = tr.read_facts("evalhiro", {"evalhiro": "none"})
    assert (f.error, f.github, f.live) == ("", None, None)
    assert [c.split(" ", 1)[1] for c in f.github_lacks] == ["pages", "skeleton"]
    hw.git(repo, "remote", "set-url", "origin", str(tmp_path / "nowhere.git"))  # unreachable: still an error
    assert tr.read_facts("evalhiro", {"evalhiro": "none"}).error.startswith("GitHub couldn't be read")


def app_repo(tmp_path, monkeypatch, commits=("first", "second"), name="homehiro"):
    """env0's repo (homehiro unless named) with these commits, GitHub (origin) at its main; returns each commit, oldest
    first."""
    repo, origin = tmp_path / "env0" / name, tmp_path / "origin.git"
    repo.mkdir(parents=True)
    hw.git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    hw.git(repo, "init", "-q", "-b", "main")
    shas = []
    for m in commits:
        hw.git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", m)
        shas.append(hw.git(repo, "rev-parse", "HEAD"))
    hw.git(repo, "remote", "add", "origin", str(origin))
    hw.git(repo, "push", "-q", "origin", "main")
    monkeypatch.setattr(hw, "repo_dir", lambda env, r: tmp_path / f"env{env}" / r)
    return shas


def test_what_runs_is_read_from_the_core_release_and_the_app_label():
    assert tr.runs_commit(tr.CORE, "/opt/hiroleague/releases/20261120T001038Z-ffe948187f") == "ffe948187f"
    assert tr.runs_commit(tr.CORE, "none") is None
    assert tr.runs_commit(tr.APP, "0f519ae3c0ffee") == "0f519ae3c0ffee"
    assert tr.runs_commit(tr.APP, "<no value>") is None  # an image from before the label
    assert tr.runs_commit(tr.APP, "unknown") is None     # built without deploy.sh's commit
    assert tr.runs_commit(tr.APP, "none") is None        # no container


def test_a_failed_build_leaves_the_app_not_live_and_the_next_deploy_runs_its_hook_again(tmp_path, monkeypatch):
    old, new = app_repo(tmp_path, monkeypatch)
    # The push moved Simone's repo to the new commit, but the build failed: the container runs the old image
    f = tr.read_facts("homehiro", {"homehiro": new, "homehiro-runs": old[:10]})
    assert (f.server, f.live, f.live_unknown) == (new, old, "")
    assert [c.split(" ", 1)[1] for c in f.live_lacks] == ["second"]
    plan = tr.make_plan([f])
    assert plan.then == ["homehiro"] and plan.again == ["homehiro"] and not plan.stops


def test_a_new_commit_after_a_failed_build_is_pushed_and_carries_the_failed_one(tmp_path, monkeypatch):
    old, failed, new = app_repo(tmp_path, monkeypatch, ("first", "second", "third"))
    f = tr.read_facts("homehiro", {"homehiro": failed, "homehiro-runs": old})
    assert [c.split(" ", 1)[1] for c in f.live_lacks] == ["third", "second"]
    plan = tr.make_plan([f])
    assert plan.then == ["homehiro"] and plan.again == []  # the push runs the hook itself


def test_an_app_that_runs_its_latest_is_up_to_date(tmp_path, monkeypatch):
    _, new = app_repo(tmp_path, monkeypatch)
    f = tr.read_facts("homehiro", {"homehiro": new, "homehiro-runs": new})
    assert not f.live_lacks and tr.make_plan([f]).empty


@pytest.mark.parametrize("runs, words", [("<no value>", "doesn't say its commit"), ("none", "nothing runs it")])
def test_an_app_whose_container_doesnt_say_what_it_runs_is_deployed_again(tmp_path, monkeypatch, runs, words):
    _, new = app_repo(tmp_path, monkeypatch)
    f = tr.read_facts("homehiro", {"homehiro": new, "homehiro-runs": runs})
    assert f.live is None and words in f.live_unknown and not f.live_lacks
    plan = tr.make_plan([f])
    assert plan.again == ["homehiro"] and not plan.stops


def deploy_events(path, *ends):
    """events.jsonl with these (task, repo, step, ok) ends, in order, after a task's line that is no deploy's and
    before a line cut short."""
    import json

    lines = [json.dumps({"task": "install-x", "repo": "aicam", "step": "verify", "phase": "end", "ok": False})]
    lines += [json.dumps({"task": task, "repo": repo, "step": step, "phase": "end", "ok": ok})
              for task, repo, step, ok in ends]
    lines.append('{"task": "deploy-cut')  # a line cut short
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_a_repo_whose_last_deploy_failed_its_check_is_known_and_a_later_good_deploy_clears_it(tmp_path, monkeypatch):
    monkeypatch.setattr(hw, "EVENTS", tmp_path / "events.jsonl")
    deploy_events(hw.EVENTS, ("deploy-1", "aicam", "deploy", True), ("deploy-1", "aicam", "verify", False),
                  ("deploy-1", "homehiro", "deploy", True), ("deploy-1", "homehiro", "verify", True),
                  ("deploy-2", "nethiro", "deploy", False), ("deploy-3", "nethiro", "deploy", True),
                  ("deploy-3", "nethiro", "verify", True))
    assert tr.last_failed(["aicam", "homehiro", "nethiro"]) == {"aicam"}
    assert tr.last_failed(["homehiro"]) == set()
    hw.EVENTS.unlink()
    assert tr.last_failed(["aicam"]) == set()


def test_aicam_that_runs_its_latest_after_a_failed_check_is_deployed_again(tmp_path, monkeypatch):
    # The Nov 25 deploy: ~/aicam's pull went in, then its check found a file the pull left untracked
    _, new = app_repo(tmp_path, monkeypatch, name="aicam")
    simone = {"aicam": new, "aicam-live": new, "aicam-dirty": "0"}
    assert tr.make_plan([tr.read_facts("aicam", simone)]).empty
    f = tr.read_facts("aicam", simone, failed=True)
    assert f.last_failed and not f.live_lacks
    plan = tr.make_plan([f])
    assert plan.then == ["aicam"] and plan.again == [] and not plan.stops  # a push that carries nothing, then the pull
    said = []
    tr.show(said.append, [f], plan)
    assert any("its last deploy failed" in line and "deployed again" in line for line in said)
    assert not any("up to date" in line for line in said)


def test_an_app_that_runs_its_latest_after_a_failed_check_runs_its_hook_again(tmp_path, monkeypatch):
    _, new = app_repo(tmp_path, monkeypatch)
    f = tr.read_facts("homehiro", {"homehiro": new, "homehiro-runs": new}, failed=True)
    plan = tr.make_plan([f])
    assert plan.then == ["homehiro"] and plan.again == ["homehiro"]


def test_a_failed_deploy_that_left_the_old_commit_running_is_no_new_case(tmp_path, monkeypatch):
    old, new = app_repo(tmp_path, monkeypatch)
    f = tr.read_facts("homehiro", {"homehiro": new, "homehiro-runs": old}, failed=True)
    assert not f.last_failed and f.live_lacks  # what runs already says it isn't live


def test_running_a_commit_this_pc_lacks_stops_the_deploy(tmp_path, monkeypatch):
    _, new = app_repo(tmp_path, monkeypatch)
    f = tr.read_facts("homehiro", {"homehiro": new, "homehiro-runs": "abcdef1234"})
    assert f.live_ahead and list(tr.make_plan([f]).stops) == ["homehiro"]


def test_deploying_again_runs_the_hook_on_simone_and_a_failed_hook_is_a_failed_deploy(tmp_path, monkeypatch):
    monkeypatch.setattr(hw, "LOGS", tmp_path)
    monkeypatch.setattr(hw, "EVENTS", tmp_path / "events.jsonl")
    monkeypatch.setattr(tr, "bare_name", lambda repo: repo)
    monkeypatch.setattr(tr, "verify", lambda *a: None)
    ran = []

    def stream(out, args, cwd, repo, log, on_line=None):
        ran.append(args)
        return (1, "homehiro: not deployed: the build failed") if len(ran) == 1 else (0, "homehiro: deployed")

    monkeypatch.setattr(tr, "stream", stream)
    f = tr.Facts(repo="homehiro", head="b" * 40, server="b" * 40, live="a" * 40)
    r = tr.Result("homehiro")
    tr.deploy(tr.Out(None), "deploy-test", f, r, again=True)
    assert ran[0][:2] == ["ssh", "-o"] and ran[0][-1] == tr.again_script(f)
    assert 'cd "$HOME/homehiro.git"' in ran[0][-1] and "| hooks/post-receive" in ran[0][-1]
    assert r.deployed is False and "didn't finish" in r.failed  # not "git refused the push"
    r = tr.Result("homehiro")
    tr.deploy(tr.Out(None), "deploy-test", f, r, again=True)
    assert r.deployed is True and not r.failed


def test_a_deploys_task_is_named_by_its_time():
    assert tr.task_id(datetime(2026, 11, 16, 14, 5, 9)) == "deploy-20261116-140509"


@pytest.fixture
def deploy_files(tmp_path, monkeypatch):
    """The deploy's log, events and lock in the test's own folder; a plan with one app; a deploy that takes 30 s."""
    clock = {"now": 1000.0}
    monkeypatch.setattr(tr.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(hw, "LOGS", tmp_path)
    monkeypatch.setattr(hw, "EVENTS", tmp_path / "events.jsonl")
    monkeypatch.setattr(tr, "LOCK", tmp_path / "run" / "deploy.lock")
    monkeypatch.setattr(tr, "gather", lambda repos: ([], {}))
    monkeypatch.setattr(tr, "make_plan", lambda facts: tr.Plan(push=["codehiro"], first=[], then=["codehiro"], stops={}))
    monkeypatch.setattr(tr, "plan_releases", lambda facts, plan, server: tr.Releasing())
    monkeypatch.setattr(tr, "show", lambda out, facts, plan, rels=None: None)

    def deploy(out, task, facts, plan):
        clock["now"] += 30
        return []

    monkeypatch.setattr(tr, "run_deploy", deploy)
    monkeypatch.setattr(tr, "report", lambda out, task, results, started: True)
    return tmp_path


def run_here():
    tr.cmd_deploy(type("A", (), {"repos": ["codehiro"], "dry_run": False, "here": True, "id": None, "stop": False,
                                "force": False, "rebuild": False})())


def ends(task):
    return [e for e in tr.events_of(task) if e["step"] == "task" and e["phase"] == "end"]


def test_a_deploy_runs_without_asking_and_frees_its_lock(deploy_files, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _q: pytest.fail("the deploy asked a question"))
    monkeypatch.setattr(tr, "task_id", lambda now: "deploy-test")
    run_here()
    [end] = ends("deploy-test")
    assert (end["ok"], end["seconds"]) == (True, 30)
    assert not tr.LOCK.exists()


def test_a_lock_whose_deploy_is_gone_is_taken_over_and_that_deploy_closed(deploy_files, monkeypatch):
    monkeypatch.setattr(tr, "task_id", lambda now: "deploy-new")
    hw.event(task="deploy-old", env=0, step="task", phase="start", kind="deploy")
    hw.event(task="deploy-old", env=0, repo="codehiro", step="deploy", phase="start")
    tr.LOCK.parent.mkdir(parents=True)
    tr.LOCK.write_text("999999 deploy-old", encoding="utf-8")
    monkeypatch.setattr(tr, "alive", lambda pid: False)
    run_here()
    [old] = ends("deploy-old")
    assert old["ok"] is False and "gone" in old["error"]
    assert [e for e in tr.events_of("deploy-old") if e["step"] == "deploy" and e["phase"] == "end"]
    assert ends("deploy-new")[0]["ok"] is True


def test_a_running_deploy_refuses_the_next_and_its_log_says_why(deploy_files, monkeypatch):
    monkeypatch.setattr(tr, "task_id", lambda now: "deploy-next")
    tr.LOCK.parent.mkdir(parents=True)
    tr.LOCK.write_text("4242 deploy-busy", encoding="utf-8")
    monkeypatch.setattr(tr, "alive", lambda pid: True)
    with pytest.raises(hw.Stop, match="deploy-busy"):
        run_here()
    assert tr.REFUSED in (deploy_files / "deploy" / "deploy-next.log").read_text(encoding="utf-8")
    assert tr.LOCK.read_text(encoding="utf-8") == "4242 deploy-busy"  # not its lock to take


def test_stop_waits_out_a_push_unless_forced_and_closes_the_deploy(deploy_files, monkeypatch):
    killed = []
    monkeypatch.setattr(tr.subprocess, "run", lambda cmd, **kw: killed.append(cmd))
    monkeypatch.setattr(tr, "alive", lambda pid: True)
    hw.event(task="deploy-run", env=0, step="task", phase="start", kind="deploy")
    hw.event(task="deploy-run", env=0, repo="codehiro", step="push github", phase="start")
    tr.LOCK.parent.mkdir(parents=True)
    tr.LOCK.write_text("4242 deploy-run", encoding="utf-8")
    with pytest.raises(hw.Stop, match="push github"):
        tr.cmd_stop(force=False)
    assert not killed and not ends("deploy-run")
    tr.cmd_stop(force=True)
    assert killed and ends("deploy-run")[0]["ok"] is False and not tr.LOCK.exists()


def test_a_deploy_with_nothing_to_ship_says_so_and_ends_well(deploy_files, monkeypatch):
    monkeypatch.setattr(tr, "task_id", lambda now: "deploy-empty")
    monkeypatch.setattr(tr, "make_plan", lambda facts: tr.Plan(push=[], first=[], then=[], stops={}))
    run_here()
    assert ends("deploy-empty")[0]["ok"] is True
    assert "Nothing to ship" in (deploy_files / "deploy" / "deploy-empty.log").read_text(encoding="utf-8")
    # No step of any repo: CodeHiro's Deployments reads that as "Nothing to ship"
    assert not [e for e in tr.events_of("deploy-empty") if e.get("repo")]


def test_a_repo_runs_what_the_deploy_read_only_when_its_part_went_well():
    plan = tr.Plan(push=["hiroleague", "codehiro", "nethiro", "hiro-docs"], first=["hiroleague"],
                   then=["codehiro", "nethiro", "studyhiro"], stops={})
    results = [tr.Result("hiroleague", deployed=True, answers=True), tr.Result("codehiro", deployed=True, errors=2),
               tr.Result("nethiro"),  # its turn never came: no deployed
               tr.Result("studyhiro", deployed=False, failed="build failed"), tr.Result("hiro-docs", pushed=1)]
    names = ["hiroleague", "codehiro", "nethiro", "studyhiro", "hiro-docs", "trainhiro"]
    assert tr.runs_head([facts(n) for n in names], plan, results) == {"hiroleague", "hiro-docs", "trainhiro"}


def test_the_deploy_moves_plan_phases_live_with_what_it_read_and_what_runs_it(deploy_files, monkeypatch):
    import plan

    calls = []
    monkeypatch.setattr(plan, "went_live", lambda heads, live: calls.append((heads, live)) or ["Plan X: moved"])
    monkeypatch.setattr(tr, "task_id", lambda now: "deploy-live")
    monkeypatch.setattr(tr, "gather", lambda repos: ([facts("codehiro")], {}))
    monkeypatch.setattr(tr, "run_deploy", lambda out, task, facts, plan: [tr.Result("codehiro", deployed=True)])
    run_here()
    assert calls == [({"codehiro": "h"}, {"codehiro"})]
    assert "Plan X: moved" in (deploy_files / "deploy" / "deploy-live.log").read_text(encoding="utf-8")
    monkeypatch.setattr(tr, "task_id", lambda now: "deploy-empty")
    monkeypatch.setattr(tr, "make_plan", lambda facts: tr.Plan(push=[], first=[], then=[], stops={}))
    run_here()  # nothing to ship: what ran already counts, so a phase merged earlier catches up
    assert calls[-1] == ({"codehiro": "h"}, {"codehiro"})


# ------------------------------------------------------------------- a packaged app (CodeHiro: Installing apps, phase 6)


def test_a_packaged_app_has_no_hook_and_says_what_runs_in_its_version():
    assert tr.DEPLOY["codehiro"] == tr.PACKAGE and tr.DEPLOY["homehiro"] == tr.APP
    assert tr.runs_commit(tr.PACKAGE, "0.1.523+g1a2b3c4d5") == "1a2b3c4d5"
    assert tr.runs_commit(tr.PACKAGE, "0.2.0+b1") == "v0.2.0"  # a release: its tag names the commit
    assert tr.runs_commit(tr.PACKAGE, "0.1.0") is None  # installed by hand from a build that names no commit
    assert tr.runs_commit(tr.PACKAGE, "none") is None


def test_each_deploy_of_a_packaged_app_takes_the_version_rules_version_of_its_commit(tmp_path):
    import subprocess

    def git(*args):
        return subprocess.run(["git", "-C", str(tmp_path), *args], capture_output=True, text=True,
                               check=True).stdout.strip()

    git("init", "-q")
    (tmp_path / "backend").mkdir()
    pyproject = '[project]\nname = "codehiro"\nversion = "0.2.0"\n'
    (tmp_path / "backend" / "pyproject.toml").write_text(pyproject, encoding="utf-8")
    git("add", ".")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "one")
    head = git("rev-parse", "HEAD")
    (tmp_path / "backend" / "pyproject.toml").write_text("edited, never built", encoding="utf-8")
    # The commit alone, its uncommitted edits left out: a dev build that names it, which runs_commit reads back
    version = tr.release_of(tmp_path, "app", head)
    assert version == f"0.2.0.dev1+g{head[:9]}" and tr.runs_commit(tr.PACKAGE, version) == head[:9]
    git("tag", "v0.2.0")
    assert tr.release_of(tmp_path, "app", head) == "0.2.0+b1"  # a release: phase 3's tag
    # ...which runs_commit reads back as the tag, and the deploy's rev-parse as the commit
    assert git("rev-parse", f"{tr.runs_commit(tr.PACKAGE, '0.2.0+b1')}^{{commit}}") == head


def test_a_packaged_deploy_counts_only_when_the_core_says_the_new_version_runs():
    assert tr.handed_over("Upgrading: its data copied...\nCodeHiro runs 0.1.7+gabc.\n", "0.1.7+gabc")
    assert not tr.handed_over("CodeHiro runs 0.1.6+gdef.\n", "0.1.7+gabc")  # it went back
    assert not tr.handed_over("Can't upgrade: CodeHiro is 0.1.7+gabc already\n", "0.1.7+gabc")


def test_a_packaged_app_runs_what_its_version_names_and_lacks_what_came_after(tmp_path, monkeypatch):
    old, new = app_repo(tmp_path, monkeypatch, name="codehiro")
    f = tr.read_facts("codehiro", {"codehiro-runs": f"0.1.1+g{old[:9]}"})
    assert (f.live, f.server, f.uninstalled) == (old, None, False)
    assert [c.split(" ", 1)[1] for c in f.live_lacks] == ["second"]
    plan = tr.make_plan([f])
    assert plan.then == ["codehiro"] and plan.again == []  # never a hook run again: each deploy builds and hands over


def test_a_packaged_app_simones_core_hasnt_installed_is_left_out_of_the_deploy(tmp_path, monkeypatch):
    app_repo(tmp_path, monkeypatch, name="codehiro")
    f = tr.read_facts("codehiro", {"codehiro-runs": "none"})
    assert f.uninstalled and not f.live_lacks
    assert tr.make_plan([f]).deploys == []


def test_an_app_with_no_place_on_simone_yet_goes_to_github_only(tmp_path, monkeypatch):
    app_repo(tmp_path, monkeypatch)
    repo = tmp_path / "env0" / "homehiro"
    hw.git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "third")
    f = tr.read_facts("homehiro", {})  # no `server` remote: Simone was asked nothing about it
    plan = tr.make_plan([f])
    assert f.uninstalled and not f.live_lacks
    assert plan.deploys == [] and plan.push == ["homehiro"] and not plan.stops
    # Set up there, with nothing pushed yet: its first deploy goes
    assert tr.make_plan([tr.read_facts("homehiro", {"homehiro": "none"})]).then == ["homehiro"]


# ------------------------------------------------------------------------------------------- the releases


def _git(d, *a):
    import subprocess

    return subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@t", *a], capture_output=True,
                          text=True, encoding="utf-8", check=True).stdout.strip()


def _repo(d, path, text):
    d.mkdir(parents=True)
    _git(d, "init", "-q", "-b", "main")
    (d / path).parent.mkdir(parents=True, exist_ok=True)
    (d / path).write_text(text, encoding="utf-8")
    _git(d, "add", "-A")
    _git(d, "commit", "-q", "-m", "first")
    return _git(d, "rev-parse", "HEAD")


@pytest.fixture
def two_repos(tmp_path, monkeypatch):
    """env0's hiroleague released as 0.3.0 (and running it), a newer untagged commit, and homehiro with one commit."""
    monkeypatch.setattr(hw, "ROOT", tmp_path)
    monkeypatch.setattr(hw, "EVENTS", tmp_path / "logs" / "events.jsonl")
    monkeypatch.setattr(hw, "TASKS", tmp_path / "tasks")
    monkeypatch.setattr(tr, "NOTES", tmp_path / "releases")
    core = tmp_path / "env0" / "hiroleague"
    live = _repo(core, "hiroserver/hiroleague/pyproject.toml", '[project]\nname = "hiroleague"\nversion = "0.3.0"\n')
    _git(core, "tag", "v0.3.0")
    (core / "ui-kit").mkdir()
    (core / "ui-kit" / "a.ts").write_text("a", encoding="utf-8")
    _git(core, "add", "-A")
    _git(core, "commit", "-q", "-m", "a kit change")
    app = _repo(tmp_path / "env0" / "homehiro", "backend/pyproject.toml", '[project]\nname = "h"\nversion = "0.1.0"\n')
    return {"live": live, "newer": _git(core, "rev-parse", "HEAD"), "app": app}


def written(repo: str, version: str, head: str, text: str = "No user-facing changes.") -> None:
    """The notes the deploy's session wrote for a release."""
    tr.NOTES.mkdir(parents=True, exist_ok=True)
    (tr.NOTES / f"{repo}-{version}-{head[:9]}.md").write_text(text, encoding="utf-8")


def test_a_release_whose_notes_arent_written_or_dont_read_stops_the_deploy_and_its_material_is_there(two_repos):
    f = tr.Facts(repo="homehiro", head=two_repos["app"], live_lacks=["x"])
    server = {"hiroleague-runs": f"/opt/hiroleague/releases/t-0.3.0-{two_repos['live']}",
              "hiroleague-checkout": two_repos["live"]}
    rels = tr.plan_releases([f], tr.make_plan([f]), server)
    assert "its release notes aren't written" in rels.stops["homehiro"][0]
    assert tr.release.STANDARD in rels.stops["homehiro"][0]  # the stop names the standard's page on releases
    assert (tr.NOTES / f"homehiro-0.1.0-{two_repos['app'][:9]}.material.md").exists()
    written("homehiro", "0.1.0", two_repos["app"], "### New\n- x\n")
    rels = tr.plan_releases([f], tr.make_plan([f]), server)
    assert "line 1: 'New' is no kind of change" in rels.stops["homehiro"][0]
    written("homehiro", "0.1.0", two_repos["app"], "### Added\n- **Rooms:** Each room shows who is home.\n")
    rels = tr.plan_releases([f], tr.make_plan([f]), server)
    assert not rels.stops and rels.releases["homehiro"].notes[0].kind == "Added"


def test_an_app_built_with_a_newer_core_than_will_run_stops_the_deploy(two_repos):
    written("homehiro", "0.1.0", two_repos["app"])
    f = tr.Facts(repo="homehiro", head=two_repos["app"], live_lacks=["x"])
    server = {"hiroleague-runs": f"/opt/hiroleague/releases/t-0.3.0-{two_repos['live']}",
              "hiroleague-checkout": two_repos["newer"]}  # Simone's checkout is past the core that runs
    rels = tr.plan_releases([f], tr.make_plan([f]), server)
    assert rels.releases["homehiro"].version.carried == "0.1.0+b1"
    assert rels.releases["homehiro"].built_with == "0.3.1" and rels.core == "0.3.0"
    assert "newer than the core that will run (0.3.0)" in rels.stops["homehiro"][0]
    server["hiroleague-checkout"] = two_repos["live"]
    rels = tr.plan_releases([f], tr.make_plan([f]), server)
    assert not rels.stops and rels.releases["homehiro"].built_with == "0.3.0"


def test_a_core_released_with_the_apps_is_what_they_are_built_with_and_the_others_are_behind(two_repos):
    written("hiroleague", "0.3.1", two_repos["newer"])
    written("homehiro", "0.1.0", two_repos["app"])
    core = tr.Facts(repo="hiroleague", head=two_repos["newer"], live=two_repos["live"], live_lacks=["a kit change"])
    app = tr.Facts(repo="homehiro", head=two_repos["app"], live_lacks=["x"])
    rels = tr.plan_releases([core, app], tr.make_plan([core, app]), {})
    assert (rels.core, rels.kits) == ("0.3.1", "0.3.1") and not rels.stops
    assert rels.releases["homehiro"].built_with == "0.3.1"
    assert ("nethiro", None) in rels.behind and all(a != "homehiro" for a, _ in rels.behind)


def test_a_release_not_newer_than_what_runs_stops_the_deploy(two_repos):
    core = tr.hw.repo_dir(0, "hiroleague")
    _git(core, "tag", "v0.4.0", two_repos["live"])  # what runs is 0.4.0, the line says 0.3: a wrong line
    f = tr.Facts(repo="hiroleague", head=two_repos["newer"], live=two_repos["live"], live_lacks=["a kit change"])
    rels = tr.plan_releases([f], tr.make_plan([f]), {})
    assert "release 0.3.1 isn't newer than the 0.4.0 that runs" in " ".join(rels.stops["hiroleague"])


def _codehiro(tmp_path):
    return _repo(tmp_path / "env0" / "codehiro", "backend/pyproject.toml",
                 '[project]\nname = "codehiro"\nversion = "0.2.0"\n')


def _commit(d, path, text, message):
    (d / path).parent.mkdir(parents=True, exist_ok=True)
    (d / path).write_text(text, encoding="utf-8")
    _git(d, "add", "-A")
    _git(d, "commit", "-q", "-m", message)
    return _git(d, "rev-parse", "HEAD")


def test_a_package_is_built_with_the_core_that_runs_however_far_env0s_checkout_has_moved(two_repos, tmp_path):
    # The fix: env0's core moved past the release that runs (another task's merge, during deploy-20261213-203323),
    # and CodeHiro's package became a build of the next patch, asking for a core newer than the one live
    core = tr.hw.repo_dir(0, "hiroleague")
    _git(core, "tag", "v0.3.1", two_repos["newer"])  # the core runs 0.3.1
    _commit(core, "hiroserver/hirocli/x.py", "x", "not a kit change")
    head = _codehiro(tmp_path)
    written("codehiro", "0.2.0", head)
    f = tr.Facts(repo="codehiro", head=head, live_lacks=["x"])
    server = {"hiroleague-runs": f"/opt/hiroleague/releases/t-0.3.1-{two_repos['newer']}"}
    rels = tr.plan_releases([f], tr.make_plan([f]), server)
    assert not rels.stops and rels.releases["codehiro"].built_with == "0.3.1"
    assert rels.core_commit == two_repos["newer"]
    # A kit change env0 has and the core that runs lacks waits for the core's own deploy
    _commit(core, "ui-kit/b.ts", "b", "a kit change")
    rels = tr.plan_releases([f], tr.make_plan([f]), server)
    assert "kit changes the core that runs (0.3.1) lacks" in rels.stops["codehiro"][0]


@pytest.mark.parametrize("released", [False, True])
def test_a_package_builds_beside_a_checkout_of_the_core_that_runs_not_env0s(two_repos, tmp_path, monkeypatch,
                                                                            released):
    monkeypatch.setattr(hw, "LOGS", tmp_path / "logs")
    core = tr.hw.repo_dir(0, "hiroleague")
    f = tr.Facts(repo="codehiro", head=_codehiro(tmp_path))
    pinned = two_repos["newer"] if released else two_repos["live"]
    rels = tr.Releasing(core_commit=two_repos["live"])
    facts = [f]
    if released:  # the core's release goes with it (deployed again here: make_releases makes no commit for it)
        facts.append(tr.Facts(repo="hiroleague", head=pinned))
        rels.releases["hiroleague"] = tr.release.Release(
            repo="hiroleague", piece=tr.version_rule.CORE, name="Hiro League",
            version=tr.version_rule.Version((0, 3, 1), build=2), previous=(0, 3, 0), again=True)
    tr.make_releases(tr.Out(None), "deploy-test", facts, rels)
    assert f.core == pinned
    moved = _commit(core, "hiroserver/hirocli/y.py", "y", "another task's merge, while the deploy runs")
    seen = {}

    def stream(out, args, cwd, repo, log, on_line=None, env=None):
        if args[1].endswith("package.py"):
            beside = tr.Path(args[2]).parent / "hiroleague"
            seen.update(script=tr.Path(args[1]).parent.parent, core=_git(beside, "rev-parse", "HEAD"),
                        path=env["PYTHONPATH"].split(tr.os.pathsep))
        return 0, ""

    monkeypatch.setattr(tr, "stream", stream)
    tr.build_package(tr.Out(None), f, hw.LOGS / "deploy" / "t.log")
    assert seen["core"] == pinned and _git(core, "rev-parse", "HEAD") == moved
    assert seen["script"] == hw.env_dir(0) / ".deploy-codehiro" / "hiroleague"  # the pinned core's package.py
    assert seen["path"][0] == str(seen["script"] / "hiroserver" / "hiro-channel-sdk" / "src")  # and its SDK
    assert seen["script"].as_posix() not in _git(core, "worktree", "list")  # its checkout is gone once built


@pytest.mark.parametrize(("answer", "code", "ran"), [
    ("passed\tbackend\tbackend: ruff and pytest\npassed\tfrontend\tfrontend: check\n", 0, []),
    ("passed\tbackend\tbackend: ruff and pytest\nnot passed\tfrontend\tfrontend: check\n", 0, ["check"]),
    ("passed\tbackend\tbackend: ruff\nnot passed\tbackend\tbackend: pytest\npassed\tfrontend\tf: x\n", 0,
     ["ruff", "pytest"]),
    ("", 0, ["ruff", "pytest", "check"]),
    ("passed\tbackend\tbackend: ruff and pytest\n", 2, ["ruff", "pytest", "check"]),  # an engine that can't say
])
def test_a_deploy_skips_only_the_checks_that_passed_on_what_it_ships(two_repos, tmp_path, monkeypatch, answer, code,
                                                                    ran):
    monkeypatch.setattr(hw, "LOGS", tmp_path / "logs")
    f = tr.Facts(repo="codehiro", head=_codehiro(tmp_path), core=two_repos["live"])
    script = tr.hw.repo_dir(0, "codehiro") / "scripts" / "check.sh"
    script.parent.mkdir(exist_ok=True)
    script.write_text("")
    real, asked, did = tr.subprocess.run, [], []

    def answers(args, **kw):
        if args[0] != hw.bash():
            return real(args, **kw)
        asked.append(args[2])
        return tr.subprocess.CompletedProcess(args, code, stdout=answer, stderr="")

    def stream(out, args, cwd, repo, log, on_line=None, env=None):
        did.append(next((w for w in ("package.py", "ruff", "pytest", "check") if any(str(a).endswith(w) for a in args)),
                        args[0]))
        return 0, ""

    monkeypatch.setattr(tr.subprocess, "run", answers)
    monkeypatch.setattr(tr, "stream", stream)
    tr.build_package(tr.Out(None), f, hw.LOGS / "deploy" / "t.log")
    assert asked == [f"./scripts/check.sh --passed={f.head}:{f.core}"]
    assert sorted(did) == sorted([*ran, "package.py"])


def test_a_package_whose_core_isnt_pinned_is_never_built(two_repos, tmp_path):
    with pytest.raises(hw.Stop, match="the core its package is built with isn't known"):
        tr.build_package(tr.Out(None), tr.Facts(repo="codehiro", head=_codehiro(tmp_path)), tmp_path / "t.log")


# ---------------------------------------------------------------------------------------- a rebuild on request


@pytest.fixture
def behind(two_repos, monkeypatch, tmp_path):
    """The core runs 0.3.1 (its kits changed in it) and Simone's ~/hiroleague holds it; homehiro runs its release
    0.1.0, built with 0.3.0: behind the kits."""
    monkeypatch.setattr(hw, "LOGS", tmp_path / "logs")
    core, app = tr.hw.repo_dir(0, "hiroleague"), tr.hw.repo_dir(0, "homehiro")
    _git(core, "tag", "v0.3.1", two_repos["newer"])
    _git(app, "tag", "v0.1.0", two_repos["app"])
    hw.event(task="deploy-before", env=0, repo="homehiro", step="release", phase="end", ok=True, piece="homehiro",
             version="0.1.0", build=1, failed=False, built_with="0.3.0",
             changes=[{"kind": "Added", "items": ["**Rooms:** Each room shows who is home."]}])
    server = {"hiroleague-runs": f"/opt/hiroleague/releases/t-0.3.1-{two_repos['newer']}",
              "hiroleague-checkout": two_repos["newer"]}
    return {**two_repos, "server": server}


def app_facts(behind, **kw):
    return tr.Facts(repo="homehiro", head=behind["app"], live=behind["app"], server=behind["app"], **kw)


def test_a_kit_change_alone_rebuilds_no_app_it_lists_it_as_behind(behind):
    f = app_facts(behind)
    plan = tr.make_plan([f])
    rels = tr.plan_releases([f], plan, behind["server"])
    assert plan.empty and ("homehiro", "0.3.0") in rels.behind


def test_a_rebuild_runs_the_apps_hook_again_as_the_same_release_and_it_is_no_longer_behind(behind):
    # The fix: an app behind the kits could only take them with a new commit; --rebuild deploys the same release
    # again, its image built with the kits the core runs, and its release event says what it is built with now
    f = app_facts(behind)
    tr.ask_rebuild([f], ["homehiro"])
    plan = tr.make_plan([f])
    assert plan.then == ["homehiro"] and plan.again == ["homehiro"] and not plan.stops
    rels = tr.plan_releases([f], plan, behind["server"])
    rel = rels.releases["homehiro"]
    assert not rels.stops and rel.again and rel.version.release == "0.1.0"  # no new number
    assert rel.notes[0].kind == "Added"  # the notes its first deploy recorded, none written anew
    assert rel.built_with == "0.3.1" and all(a != "homehiro" for a, _ in rels.behind)
    hw.event(task="deploy-rebuild", env=0, repo="homehiro", step="release", phase="end", ok=True,
             **tr.release.event_fields(rel, failed=False))
    again = app_facts(behind)
    assert all(a != "homehiro" for a, _ in tr.plan_releases([again], tr.make_plan([again]), behind["server"]).behind)


def test_a_rebuild_is_refused_while_the_core_doesnt_run_simones_kits(behind):
    behind["server"]["hiroleague-runs"] = f"/opt/hiroleague/releases/t-0.3.0-{behind['live']}"
    f = app_facts(behind)
    tr.ask_rebuild([f], ["homehiro"])
    rels = tr.plan_releases([f], tr.make_plan([f]), behind["server"])
    assert any("deploy the core first" in why for why in rels.stops["homehiro"])
    # Named beside it, the core deploys first and brings ~/hiroleague to it
    core = tr.Facts(repo="hiroleague", head=behind["newer"], live=behind["live"], live_lacks=["a kit change"])
    tr.ask_rebuild([core, f], ["hiroleague", "homehiro"])
    plan = tr.make_plan([core, f])
    assert plan.first == ["hiroleague"] and plan.then == ["homehiro"]
    assert not any("deploy the core first" in why for why in tr.plan_releases([core, f], plan, {}).stops.get(
        "homehiro", []))


def test_a_rebuild_of_a_commit_that_is_no_release_is_refused(behind):
    _git(tr.hw.repo_dir(0, "homehiro"), "tag", "-d", "v0.1.0")
    f = app_facts(behind)
    tr.ask_rebuild([f], ["homehiro"])
    rels = tr.plan_releases([f], tr.make_plan([f]), behind["server"])
    assert any("carries no release tag" in why for why in rels.stops["homehiro"])


@pytest.mark.parametrize("named, words", [([], "names the apps"), (["aicam"], "no image to rebuild"),
                                          (["codehiro"], "no image to rebuild"), (["hiroleague"], "names no app")])
def test_a_rebuild_names_the_apps_simone_builds(named, words):
    with pytest.raises(hw.Stop, match=words):
        tr.ask_rebuild([], named)


def test_a_rebuild_naming_no_app_is_refused_before_the_deploys_window_opens(monkeypatch):
    # A fix: the names were checked only inside the deploy's window, after its STARTED line was logged
    monkeypatch.setattr(tr, "open_window", lambda a: pytest.fail("the deploy's window opened"))
    with pytest.raises(hw.Stop, match="no image to rebuild"):
        tr.cmd_deploy(type("A", (), {"repos": ["aicam"], "dry_run": False, "here": False, "id": None, "stop": False,
                                    "force": False, "rebuild": True})())


def test_the_cores_health_check_reads_the_token_from_its_data_folder_first() -> None:
    """Ground B, phase 13: the core's data is in <home>/data, read through its group; until Simone's move, in Michel's
    own folder."""
    curl = tr.CORE_HEALTH_CURL
    assert curl.index("/opt/hiroleague/data/workspaces/default/run/control.token") < curl.index(
        "~/.local/share/hiro/workspaces/default/run/control.token")


def test_the_copy_lists_compare_the_cores_live_workspace_where_its_token_is_read(monkeypatch) -> None:
    """A fix: the comparison after each deploy listed ~/.local/share/hiro/workspaces/default, gone from Simone since the
    core's data moved to <home>/data, and said only "Copy lists not compared with live"."""
    from pathlib import Path

    import copylist

    asked = []
    monkeypatch.setattr(hw.data, "ssh", lambda args, **_: asked.append(args) or "")
    core = copylist.parse((Path(__file__).resolve().parents[2] / copylist.FILE).read_text(encoding="utf-8"),
                          copylist.CORE)
    hw.data.live_listing(core, copylist.CORE)
    folder = asked[0][-1]
    assert asked[0][:2] == ["ls", "-1A"]
    assert tr.CORE_HEALTH_CURL.index(f"cat {folder}/run/control.token") < tr.CORE_HEALTH_CURL.index("||")


OLD_RUN, NEW_RUN = "a" * 32, "b" * 32


def _journal(*entries: dict) -> list[str]:
    import json
    return [json.dumps(e) for e in entries]


def test_the_old_release_stopping_is_not_the_new_releases_error():
    """0.3.23 was marked failed for 0.3.22's uvicorn lifespan CancelledError traceback as the deploy stopped it."""
    journal = _journal(
        {"MESSAGE": "Stopping hiro.service - Hiro League...", "INVOCATION_ID": OLD_RUN},
        {"MESSAGE": "ERROR uvicorn.error: Traceback (most recent call last): ... CancelledError",
         "_SYSTEMD_INVOCATION_ID": OLD_RUN},
        {"MESSAGE": "Started hiro.service - Hiro League.", "INVOCATION_ID": NEW_RUN},
        {"MESSAGE": "INFO server started", "_SYSTEMD_INVOCATION_ID": NEW_RUN},
    )
    assert tr.error_lines(tr.new_run_lines(journal, OLD_RUN))[0] == 0


def test_the_new_releases_own_errors_still_count_a_restarted_run_included():
    journal = _journal(
        {"MESSAGE": "ERROR old release stopping", "_SYSTEMD_INVOCATION_ID": OLD_RUN},
        {"MESSAGE": "ERROR new release: the database is locked", "_SYSTEMD_INVOCATION_ID": NEW_RUN},
        {"MESSAGE": "CRITICAL crashed, systemd starts it again", "_SYSTEMD_INVOCATION_ID": "c" * 32},
        {"MESSAGE": list(b"ERROR not utf-8 \xff"), "_SYSTEMD_INVOCATION_ID": NEW_RUN},
        {"MESSAGE": "hiro.service: Failed with result 'exit-code'.", "INVOCATION_ID": "c" * 32},
    )
    count, shown = tr.error_lines(tr.new_run_lines(journal, OLD_RUN))
    assert count == 3
    assert shown[0] == "ERROR new release: the database is locked"


def test_with_no_old_run_known_every_line_counts():
    journal = [*_journal({"MESSAGE": "ERROR old release stopping", "_SYSTEMD_INVOCATION_ID": OLD_RUN}),
               "Traceback (most recent call last): not json"]
    assert tr.error_lines(tr.new_run_lines(journal, ""))[0] == 2


def test_the_core_and_a_packaged_app_are_services_whose_runs_are_told_apart():
    assert tr.service_of("hiroleague") == "hiro"
    packaged = next(repo for repo, kind in tr.DEPLOY.items() if kind == tr.PACKAGE)
    assert tr.service_of(packaged) == f"hiro-{tr.APP_KEY[packaged].replace('.', '-')}"
    assert tr.service_of("homehiro") is None and tr.service_of("aicam") is None
    assert "_SYSTEMD_INVOCATION_ID" in tr.journal_since("hiro", 1)


def test_verify_counts_only_the_new_releases_lines(tmp_path, monkeypatch):
    monkeypatch.setattr(hw, "EVENTS", tmp_path / "events.jsonl")
    lines = ["ANSWERS", *_journal(
        {"MESSAGE": "ERROR lifespan CancelledError", "_SYSTEMD_INVOCATION_ID": OLD_RUN},
        {"MESSAGE": "INFO up", "_SYSTEMD_INVOCATION_ID": NEW_RUN})]
    ran = []

    def run(cmd, **kw):
        ran.append(cmd[-1])
        return type("R", (), {"stdout": "\n".join(lines), "returncode": 0})()

    monkeypatch.setattr(tr.subprocess, "run", run)
    f = tr.Facts("hiroleague", "1" * 40)
    r = tr.Result("hiroleague")
    tr.verify(tr.Out(None), "deploy-x", f, r, 1, OLD_RUN)
    assert r.answers and r.errors == 0
    lines.append(_journal({"MESSAGE": "ERROR new release broke", "_SYSTEMD_INVOCATION_ID": NEW_RUN})[0])
    with pytest.raises(hw.Stop, match="1 error line"):
        tr.verify(tr.Out(None), "deploy-x", f, tr.Result("hiroleague"), 1, OLD_RUN)
    assert "-o json" in ran[0]


# A tab still open on the version before, and what the browsers say of a file it couldn't get
ORIGIN = "https://money.hiro.local/_app/immutable/"
CHROME = "Failed to fetch dynamically imported module: " + ORIGIN
OLD_TAB = (f"ERROR:     moneyhiro.page: Page / stopped working: TypeError: {CHROME}nodes/3.I8M5BqOx.js \u00b7 page=/ "
           "\u00b7 problem=page \u00b7 count=3")


def page_line(words: str) -> str:
    return f"ERROR:     moneyhiro.page: Page /cds had an error: {words}"


def test_a_page_says_which_built_file_it_could_not_get():
    assert tr.page_file(OLD_TAB) == "nodes/3.I8M5BqOx.js"
    assert tr.page_file(page_line(f"TypeError: error loading dynamically imported module: {ORIGIN}chunks/-g_9.js")) \
        == "chunks/-g_9.js"
    assert tr.page_file(page_line("Error: Unable to preload CSS for /_app/immutable/assets/12.Dwfe.css")) \
        == "assets/12.Dwfe.css"


@pytest.mark.parametrize("line", [
    page_line("TypeError: x is undefined"),
    page_line("TypeError: Importing a module script failed."),  # Safari names no file: it can't be told, so it counts
    f"ERROR:     moneyhiro.book: TypeError: {CHROME}nodes/3.a.js",  # not a page's report
    page_line(f"TypeError: {CHROME}nodes/../../3.a.js"),
    page_line(f"TypeError: {CHROME}nodes/$(reboot).js"),  # a page's words reach Simone's shell only as a plain name
])
def test_any_other_line_names_no_built_file(line):
    assert tr.page_file(line) is None


@pytest.fixture
def live_ui(tmp_path, monkeypatch):
    """Simone, played by this computer's own shell on a small built UI: the release that runs has nodes/3.new.js, and
    names nodes/4.lost.js without having it."""
    monkeypatch.setattr(hw, "EVENTS", tmp_path / "events.jsonl")
    ui = tmp_path / "money/current/tools/moneyhiro/lib/python3.12/site-packages/moneyhiro/static/_app/immutable"
    (ui / "nodes").mkdir(parents=True)
    (ui / "entry").mkdir()
    (ui / "nodes/3.new.js").write_text("page", encoding="utf-8")
    (ui / "entry/app.x.js").write_text('import("../nodes/3.new.js");import("../nodes/4.lost.js")', encoding="utf-8")
    monkeypatch.setattr(tr, "APPS_HOME", tmp_path.as_posix())
    log: list[str] = []
    real = tr.subprocess.run

    def run(cmd, **kw):
        if "journalctl" in cmd[-1]:
            said = ["ANSWERS", *_journal(*({"MESSAGE": m, "_SYSTEMD_INVOCATION_ID": NEW_RUN} for m in log))]
            return type("R", (), {"stdout": "\n".join(said), "returncode": 0})()
        return real([hw.bash() if sys.platform == "win32" else "bash", "-c", cmd[-1]], **kw)

    monkeypatch.setattr(tr.subprocess, "run", run)
    return log


def test_an_old_tabs_missing_file_is_not_the_new_releases_error(live_ui):
    """MoneyHiro 0.1.4 was marked failed for a tab still open on 0.1.3, which asked for 0.1.3's file."""
    live_ui.append(OLD_TAB)
    r = tr.Result("moneyhiro")
    tr.verify(tr.Out(None), "deploy-x", tr.Facts("moneyhiro", "1" * 40), r, 1, OLD_RUN)
    assert r.answers and r.errors == 0
    assert "nodes/3.I8M5BqOx.js" in r.notes[0]  # said in the report, never dropped in silence


@pytest.mark.parametrize("name", [
    "nodes/4.lost.js",  # the release names it and lacks it: a broken build
    "nodes/3.new.js",   # the release has it, and it still failed to load
])
def test_a_missing_file_of_the_new_release_still_fails_it(live_ui, name):
    live_ui += [OLD_TAB, OLD_TAB.replace("nodes/3.I8M5BqOx.js", name)]
    r = tr.Result("moneyhiro")
    with pytest.raises(hw.Stop, match="1 error line"):
        tr.verify(tr.Out(None), "deploy-x", tr.Facts("moneyhiro", "1" * 40), r, 1, OLD_RUN)
    assert name in r.error_samples[0]


def test_when_simone_cannot_say_every_page_line_counts(live_ui, monkeypatch, tmp_path):
    monkeypatch.setattr(tr, "APPS_HOME", (tmp_path / "nowhere").as_posix())
    live_ui.append(OLD_TAB)
    with pytest.raises(hw.Stop, match="1 error line"):
        tr.verify(tr.Out(None), "deploy-x", tr.Facts("moneyhiro", "1" * 40), tr.Result("moneyhiro"), 1, OLD_RUN)


def test_an_app_in_a_container_is_asked_inside_it(monkeypatch):
    asked = []
    monkeypatch.setattr(tr.subprocess, "run", lambda cmd, **kw: asked.append(cmd[-1]) or type(
        "R", (), {"stdout": "nodes/3.old.js\n", "returncode": 0})())
    assert tr.others_files("homehiro", ["nodes/3.old.js", "nodes/3.new.js"]) == {"nodes/3.old.js"}
    assert asked[0].startswith("docker exec homehiro sh -c 'ui=/app/static; ")
    assert tr.others_files("homehiro", []) == frozenset() and len(asked) == 1


# --------------------------------------------------------------- a packaged app whose check failed: only checked again


def ran_already(head: str = "1" * 40, **kw) -> tr.Facts:
    return tr.Facts("moneyhiro", head, live=head, last_failed=True, **kw)


def test_a_packaged_app_that_runs_its_latest_after_a_failed_check_is_only_checked_again(live_ui, monkeypatch):
    """Simone's core refuses a version it runs already, so MoneyHiro 0.1.4, marked failed by mistake, stayed failed."""
    monkeypatch.setattr(tr, "hand_over", lambda *a: pytest.fail("nothing is built or installed"))
    monkeypatch.setattr(tr, "started_at", lambda service: {"hiro-money": 1798642302}[service])
    live_ui.append(OLD_TAB)
    f = ran_already()
    plan = tr.make_plan([f])
    assert plan.then == ["moneyhiro"] and plan.again == []
    said = []
    tr.show(said.append, [f], plan)
    assert any("checked again, nothing is installed" in line for line in said)
    assert any("moneyhiro (its check only)" in line for line in said)
    r = tr.Result("moneyhiro")
    tr.deploy(tr.Out(None), "deploy-x", f, r)
    assert tr.runs_head([f], plan, [r]) == {"moneyhiro"}  # so its release event says it went live
    assert tr.last_failed(["moneyhiro"]) == set()


def test_the_check_run_again_still_fails_for_a_real_error(live_ui, monkeypatch):
    monkeypatch.setattr(tr, "started_at", lambda service: 1)
    live_ui += [OLD_TAB, "ERROR:     moneyhiro.book: no such table: entry"]
    f, r = ran_already(), tr.Result("moneyhiro")
    tr.deploy(tr.Out(None), "deploy-x", f, r)
    assert r.errors == 1 and tr.runs_head([f], tr.make_plan([f]), [r]) == set()
    assert tr.last_failed(["moneyhiro"]) == {"moneyhiro"}


def test_with_no_start_to_read_from_the_check_run_again_fails(live_ui, monkeypatch):
    monkeypatch.setattr(tr.subprocess, "run", lambda *a, **kw: type(
        "R", (), {"stdout": "", "stderr": "date: invalid date", "returncode": 1})())
    f, r = ran_already(), tr.Result("moneyhiro")
    tr.deploy(tr.Out(None), "deploy-x", f, r)
    assert "can't be read: date: invalid date" in r.failed
    assert tr.runs_head([f], tr.make_plan([f]), [r]) == set()


def test_only_a_packaged_app_that_runs_the_commit_is_checked_without_a_deploy():
    assert ran_already().check_only
    assert not ran_already(live_lacks=["a"]).check_only  # a new release: installed as ever
    assert not tr.Facts("moneyhiro", "h", live="h").check_only
    assert not tr.Facts("homehiro", "h", live="h", last_failed=True).check_only  # its hook runs again


def test_a_long_span_reads_only_the_lines_that_can_hold_an_error():
    """The cut at 2000 lines would drop an error behind hours of pages' requests."""
    assert "| grep -E 'ERROR|CRITICAL|Traceback|" in tr.journal_since("hiro-money", 1, errors_only=True)
    assert "grep" not in tr.journal_since("hiro-money", 1)


def test_an_app_only_checked_again_keeps_the_core_it_was_built_with(two_repos):
    """A core deployed since is not the one its package was built with, and no kit change waits for it."""
    d = hw.ROOT / "env0" / "moneyhiro"
    head = _repo(d, "backend/pyproject.toml", '[project]\nname = "m"\nversion = "0.1.0"\n')
    _git(d, "tag", "v0.1.0")
    hw.event(task="deploy-before", env=0, repo="moneyhiro", step="release", phase="end", ok=False, piece="moneyhiro",
             version="0.1.0", build=1, failed=True, built_with="0.2.9",
             changes=[{"kind": "Added", "items": ["**CDs:** Every column sorts."]}])
    f = ran_already(head)
    rels = tr.plan_releases([f], tr.make_plan([f]), {
        "hiroleague-runs": f"/opt/hiroleague/releases/t-0.3.0-{two_repos['live']}"})
    assert not rels.stops and rels.releases["moneyhiro"].again
    assert rels.releases["moneyhiro"].built_with == "0.2.9"
