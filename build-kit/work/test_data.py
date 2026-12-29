"""data.py and copylist.py: each repo's copy list says what a copy holds; env1..env9 read the real systems but write to
none and call no AI unless asked; a live copy is scrubbed before it leaves Simone; env0 keeps its own settings when a
live copy takes its place."""

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager
from datetime import timedelta
from pathlib import Path

import pytest

import copylist
import data

HERE = Path(__file__).resolve().parent


def db(path, sql):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as con, con:
        con.executescript(sql)
    return path


def rows(path, sql):
    with closing(sqlite3.connect(path)) as con:
        return con.execute(sql).fetchall()


SETTING = "create table setting(key text primary key, value text);"

# Small lists in the real ones' shape: the core's, HomeHiro's, NetHiro's, TrainHiro's, StudyHiro's
CORE_LIST = '''
live = "LIVE/core"
[every_app]
place_key_pattern = "token|password|secret|login|_key$|_url$"
place_keys = ["hiroleague_url", "core_ai_profiles"]
place_tables = ["websession"]
secret_columns = "(^|_)(token|password)(_|$)"
[[item]]
path = "db/workspace.db"
kind = "database"
live = "copy"
envs = "copy"
place_tables = ["extensions", "channel_plugins"]
copied_columns = { "people.password_hash" = "the same passwords" }
why = "the family"
[[item]]
path = "db/data.db"
kind = "database"
live = "copy"
envs = "copy"
why = "chats"
[[item]]
path = "db/graphiti_kuzu.db"
kind = "file"
live = "own"
envs = "copy"
optional = true
why = "the graph, locked while a core runs"
[[item]]
path = "providers.json"
kind = "file"
live = "own"
envs = "copy"
why = "providers"
[[item]]
path = "characters"
kind = "folder"
live = "own"
envs = "copy"
why = "characters"
[[item]]
path = "channels"
kind = "folder"
live = "own"
envs = "none"
why = "the WhatsApp session"
[[switch]]
path = "providers.json"
key = "providers"
value = []
unless = "ai"
why = "no AI call"
[[switch]]
path = "db/workspace.db"
table = "channel_plugins"
column = "enabled"
value = 0
why = "WhatsApp off"
[[env]]
match = "(API_KEY|API_TOKEN)$"
value = ""
unless = "ai"
why = "provider keys"
'''

APP_LISTS = {
    "homehiro": '''
live = "LIVE/homehiro"
[[item]]
path = "homehiro.db"
kind = "database"
live = "copy"
envs = "copy"
place_tables = ["websession"]
why = "everything"
[[item]]
path = "people"
kind = "folder"
live = "copy"
envs = "link"
why = "avatars"
[[item]]
path = "hiroleague"
kind = "folder"
live = "own"
envs = "copy"
why = "its key"
[[item]]
path = "streams"
kind = "folder"
live = "own"
envs = "none"
why = "camera history"
[[item]]
path = "*.before-*"
kind = "file"
live = "own"
envs = "none"
why = "snapshots"
[[setting]]
key = "ha_token"
needs = "reads"
why = "HA"
[[setting]]
key = "mqtt_host"
needs = "reads"
why = "MQTT"
[[setting]]
key = "tv_cast"
why = "the place's TV"
[[env]]
name = "TALKER_KEY"
drop = true
why = "Talker"
[[env]]
name = "AUTOMATION_BUDGET_USD"
value = "0"
unless = "ai"
why = "nothing to spend"
''',
    "nethiro": '''
live = "LIVE/nethiro"
[[item]]
path = "nethiro.db"
kind = "database"
live = "copy"
envs = "copy"
why = "health"
[[setting]]
key = "ha_url"
needs = "reads"
why = "HA"
[[setting]]
key = "adguard_login"
needs = "writes"
why = "AdGuard"
[[switch]]
path = "nethiro.db"
table = "statusitem"
column = "enabled"
value = 0
unless = "reads"
why = "health checks"
''',
    "trainhiro": '''
live = "LIVE/trainhiro"
[[item]]
path = "trainhiro.db"
kind = "database"
live = "copy"
envs = "copy"
why = "recognition"
[[setting]]
key = "frigate_url"
needs = "writes"
why = "Frigate"
[[env]]
name = "FRIGATE_URL"
drop = true
unless = "writes"
why = "Frigate"
''',
    "studyhiro": '''
live = "LIVE/studyhiro"
[[item]]
path = "studyhiro.db"
kind = "database"
live = "copy"
envs = "copy"
why = "studies"
[[item]]
path = "files"
kind = "folder"
live = "copy"
envs = "link"
why = "stored files"
''',
}


@pytest.fixture
def lists(tmp_path, monkeypatch):
    """The fixture lists, as hiro-work reads them from an environment's repos."""
    root = tmp_path / "repos"
    (root / "hiroleague").mkdir(parents=True)
    (root / "hiroleague" / "data.toml").write_text(CORE_LIST.replace("LIVE", (tmp_path / "live").as_posix()), "utf-8")
    for app, text in APP_LISTS.items():
        (root / app).mkdir()
        (root / app / "data.toml").write_text(text.replace("LIVE", (tmp_path / "live").as_posix()), "utf-8")
    monkeypatch.setattr(data, "APPS", list(APP_LISTS))
    return data.load(root)


# ----------------------------------------------------------------------------------------- the lists themselves


def test_the_cores_own_copy_list_reads_and_says_why_for_every_item():
    lst = copylist.parse((HERE.parent.parent / "data.toml").read_text("utf-8"), copylist.CORE)
    assert lst.every_app and "_url$" in lst.every_app.place_key_pattern
    assert {"db/workspace.db", "db/data.db", "db/knowledge.db"} == {i.path for i in lst.databases("live")}
    assert all(i.why for i in lst.items)
    assert lst.item("channels").envs == "none" and lst.item("plans").envs == "none"
    assert lst.every_app.place_tables == ("websession",)
    with closing(sqlite3.connect(":memory:")) as con:  # what the pattern takes for a secret, and what it doesn't
        con.executescript("create table t(core_token text, api_key text, token_hash text, tokens_in integer, "
                          "token_count integer, tokenizer text, setting_key text)")
        assert data.secret_columns(con, lst.every_app.secret_columns, []) == [
            "t.core_token", "t.api_key", "t.token_hash"]


@pytest.mark.parametrize("bad, says", [
    ('[[item]]\npath = "a.db"\nkind = "database"\nlive = "copy"\nenvs = "copy"\n', "missing why"),
    ('[[item]]\npath = "a.db"\nkind = "database"\nlive = "fetch"\nenvs = "copy"\nwhy = "w"\n', "live"),
    ('[[item]]\npath = "a.db"\nkind = "db"\nlive = "copy"\nenvs = "copy"\nwhy = "w"\n', "kind"),
    ('[[item]]\npath = "*.db"\nkind = "database"\nlive = "own"\nenvs = "none"\nwhy = "w"\n', "not a pattern"),
    ('[[item]]\npath = "a.json"\nkind = "file"\nlive = "own"\nenvs = "link"\nwhy = "w"\n', "only a folder"),
    ('[[item]]\npath = "a.db"\nkind = "database"\nlive = "copy"\nenvs = "copy"\nwhy = "w"\ncolour = "red"\n',
     "unknown field colour"),
    ('[[item]]\npath = "a"\nkind = "folder"\nlive = "own"\nenvs = "none"\nwhy = "w"\n'
     '[[switch]]\npath = "b.db"\ntable = "t"\ncolumn = "c"\nvalue = 0\nwhy = "w"\n', "no database or file item"),
    ('[[item]]\npath = "a"\nkind = "folder"\nlive = "own"\nenvs = "none"\nwhy = "w"\n'
     '[[env]]\nname = "X"\nwhy = "w"\n', "value or drop"),
    ('[[item]]\npath = "a"\nkind = "folder"\nlive = "own"\nenvs = "none"\nwhy = "w"\n'
     '[[setting]]\nkey = "k"\nneeds = "ai"\nwhy = "w"\n', "needs"),
    ('[[item]]\npath = "a"\nkind = "folder"\nlive = "own"\nenvs = "none"\nwhy = "w"\n'
     '[[item]]\npath = "a"\nkind = "folder"\nlive = "own"\nenvs = "none"\nwhy = "again"\n', "listed twice"),
    ('[[item]]\npath = "a"\nkind = "folder"\nlive = "own"\nenvs = "none"\nwhy = "w"\n'
     '[[setting]]\nkey = "k"\nwhy = "w"\n[[setting]]\nkey = "k"\nwhy = "again"\n', "listed twice"),
    ('[[item]]\npath = "a"\nkind = "folder"\nlive = "own"\nenvs = "none"\nwhy = "w"\n'
     '[[env]]\nname = "X"\ndrop = true\nwhy = "w"\n[[env]]\nname = "X"\nvalue = "1"\nwhy = "again"\n', "listed twice"),
    ('[[item]]\npath = "a.db"\nkind = "database"\nlive = "copy"\nenvs = "copy"\nwhy = "w"\n'
     'copied_columns = { "t.token" = "" }\n', "with why it is copied"),
    ('[[item]]\npath = "a.db"\nkind = "database"\nlive = "copy"\nenvs = "copy"\nwhy = "w"\nplace_tables = ["t"]\n'
     'copied_columns = { "t.token" = "w" }\n', "never copied"),
])
def test_a_wrong_copy_list_stops_with_the_file_and_the_reason(bad, says):
    with pytest.raises(copylist.ListError, match=says):
        copylist.parse('live = "~/x/data"\n' + bad, "homehiro", "homehiro/data.toml")


def test_an_app_without_a_copy_list_is_named(tmp_path):
    (tmp_path / "hiroleague").mkdir()
    (tmp_path / "hiroleague" / "data.toml").write_text(CORE_LIST, "utf-8")
    with pytest.raises(copylist.ListError, match="evalhiro has no copy list"):
        copylist.load_all(tmp_path, ["evalhiro"])


def test_a_new_apps_copy_list_is_read_from_its_tasks_environment_until_its_first_merge(tmp_path):
    main, making = tmp_path / "env0", tmp_path / "env3"
    for root, repo, text in ((main, "hiroleague", CORE_LIST), (making, "evalhiro", APP_LISTS["studyhiro"])):
        (root / repo).mkdir(parents=True)
        (root / repo / "data.toml").write_text(text, "utf-8")
    assert copylist.load_all(main, ["evalhiro"], {"evalhiro": making})["evalhiro"].group == "evalhiro"


def test_what_a_folder_holds_that_its_list_doesnt_name_is_found(lists):
    names = ["homehiro.db", "homehiro.db-wal", "people", "streams", "streams.db.before-rebuild", "tts-cache"]
    assert copylist.unlisted(lists["homehiro"], names) == ["tts-cache"]


# ----------------------------------------------------------------------------------------- env1..env9: safe


def env_copy(tmp_path):
    d = tmp_path / "env3"
    db(d / "homehiro" / "homehiro.db", SETTING + "insert into setting values ('ha_url','http://homeassistant.local'),"
       "('ha_token','t'),('mqtt_host','192.168.1.10'),('tv_cast','[]'),('status_home_tz','Africa/Cairo');")
    db(d / "nethiro" / "nethiro.db", SETTING + "insert into setting values ('ha_url','x'),('adguard_login','{}'),"
       "('dns_blocking','{}'); create table statusitem(id integer, enabled boolean);"
       "insert into statusitem values (1, 1), (2, 1), (3, 0);")
    db(d / "trainhiro" / "trainhiro.db", SETTING + "insert into setting values ('frigate_url','http://f:5000');")
    db(d / "core" / "default" / "db" / "workspace.db",
       "create table channel_plugins(name text, enabled boolean); insert into channel_plugins values ('whatsapp', 1);")
    (d / "core" / "default" / "providers.json").write_text(
        json.dumps({"version": 1, "providers": [{"provider_id": "google"}, {"provider_id": "codex"}]}),
        encoding="utf-8")
    return d


def test_by_default_an_environment_copy_reads_the_real_systems_but_keeps_no_login_that_writes_and_no_ai(
        tmp_path, lists):
    d = env_copy(tmp_path)
    did = data.make_safe(d, [data.READS], lists)
    assert len(rows(d / "homehiro" / "homehiro.db", "select key from setting")) == 5  # HA and MQTT kept
    assert rows(d / "nethiro" / "nethiro.db", "select key from setting order by key") == [("dns_blocking",), ("ha_url",)]
    assert rows(d / "nethiro" / "nethiro.db", "select count(*) from statusitem where enabled") == [(2,)]
    assert rows(d / "trainhiro" / "trainhiro.db", "select count(*) from setting") == [(0,)]  # Frigate writes
    assert json.loads((d / "core" / "default" / "providers.json").read_text())["providers"] == []
    assert rows(d / "core" / "default" / "db" / "workspace.db", "select enabled from channel_plugins") == [(0,)]
    assert "core: providers.json's 2 providers left out (no AI call)" in did


def test_a_task_that_reads_nothing_has_no_address_of_a_real_system(tmp_path, lists):
    d = env_copy(tmp_path)
    did = data.make_safe(d, [], lists)
    assert rows(d / "homehiro" / "homehiro.db", "select key from setting order by key") == [
        ("ha_url",), ("status_home_tz",), ("tv_cast",)]  # ha_url isn't in this small list
    assert rows(d / "nethiro" / "nethiro.db", "select key from setting") == [("dns_blocking",)]
    assert rows(d / "nethiro" / "nethiro.db", "select count(*) from statusitem where enabled") == [(0,)]
    assert "nethiro: 2 statusitem row(s) off (health checks)" in did
    assert data.make_safe(d, [], lists) == []  # again: nothing left to do


def test_a_task_that_asks_keeps_the_writes_and_the_ai_but_never_whatsapp(tmp_path, lists):
    d = env_copy(tmp_path)
    assert data.make_safe(d, [data.READS, data.WRITES, data.AI], lists) == [
        "core: 1 channel_plugins row(s) off (WhatsApp off)"]
    assert len(rows(d / "homehiro" / "homehiro.db", "select key from setting")) == 5
    assert rows(d / "trainhiro" / "trainhiro.db", "select count(*) from setting") == [(1,)]
    assert rows(d / "nethiro" / "nethiro.db", "select count(*) from statusitem where enabled") == [(2,)]
    assert len(json.loads((d / "core" / "default" / "providers.json").read_text())["providers"]) == 2


def test_app_settings_and_the_core_environment_follow_what_the_task_asked(lists):
    assert data.env_overrides("homehiro", [], lists) == {"TALKER_KEY": None, "AUTOMATION_BUDGET_USD": "0"}
    assert data.env_overrides("homehiro", [data.AI], lists) == {"TALKER_KEY": None}
    assert data.env_overrides("trainhiro", [], lists) == {"FRIGATE_URL": None}
    assert data.env_overrides("trainhiro", [data.READS], lists) == {"FRIGATE_URL": None}  # it writes to Frigate
    assert data.env_overrides("trainhiro", [data.WRITES], lists) == {}
    assert data.env_overrides("studyhiro", [], lists) == {}
    environ = {"GEMINI_API_KEY": "x", "CLOUDFLARE_API_TOKEN": "y", "PATH": "p"}
    assert data.core_env(environ, [], lists) == {"GEMINI_API_KEY": "", "CLOUDFLARE_API_TOKEN": ""}
    assert data.core_env(environ, [data.AI], lists) == {}


def test_an_environment_gets_env0s_pictures_as_hard_links_and_its_own_changes_stay_there(tmp_path, lists):
    env0, env = tmp_path / "env0" / "studyhiro", tmp_path / "env1" / "studyhiro"
    (env0 / "files" / "sub").mkdir(parents=True)
    (env0 / "files" / "a.jpg").write_bytes(b"a")
    (env0 / "files" / "sub" / "b.jpg").write_bytes(b"b")
    (env0 / "streams").mkdir()  # not a picture folder: never linked
    (env0 / "streams" / "clip.mp4").write_bytes(b"c")
    assert data.link_pictures(env0, env, "studyhiro", lists) == ["studyhiro/files: 2 file(s) linked"]
    assert (env / "files" / "a.jpg").samefile(env0 / "files" / "a.jpg")  # the same file, no copy
    assert (env / "files" / "sub" / "b.jpg").read_bytes() == b"b"
    assert not (env / "streams").exists()
    (env / "files" / "new.jpg").write_bytes(b"n")  # a task's new picture stays in its environment
    (env / "files" / "a.jpg").unlink()  # removing one there removes only its link
    assert not (env0 / "files" / "new.jpg").exists() and (env0 / "files" / "a.jpg").read_bytes() == b"a"
    assert data.link_pictures(env0, env, "nethiro", lists) == []  # an app with no picture folders


def test_an_environments_copy_takes_what_the_list_copies_and_names_what_it_doesnt_know(tmp_path, lists):
    src, dst = tmp_path / "env0" / "homehiro", tmp_path / "env2" / "homehiro"
    db(src / "homehiro.db", "pragma journal_mode=wal;" + SETTING + "insert into setting values ('a','1');")
    (src / "hiroleague").mkdir()
    (src / "hiroleague" / "extension_key.pem").write_text("k")
    (src / "people").mkdir()
    (src / "people" / "p.jpg").write_bytes(b"p")
    (src / "streams").mkdir()
    (src / "streams" / "big.mp4").write_bytes(b"s")
    (src / "tts-cache").mkdir()
    dst.mkdir(parents=True)
    lines = data.copy_group(src, dst, "homehiro", lists)
    assert rows(dst / "homehiro.db", "select value from setting") == [("1",)]  # with what was still in the WAL
    assert (dst / "hiroleague" / "extension_key.pem").read_text() == "k"
    assert (dst / "people" / "p.jpg").samefile(src / "people" / "p.jpg")
    assert not (dst / "streams").exists() and not (dst / "tts-cache").exists()
    assert lines == ["homehiro/people: 1 file(s) linked",
                     "! homehiro: not in its copy list, so not copied: tts-cache"]


def test_the_cores_copy_skips_an_optional_file_it_cant_read_and_never_takes_the_whatsapp_session(
        tmp_path, lists, monkeypatch):
    src, dst = tmp_path / "env0" / "core", tmp_path / "env2" / "core"
    db(src / "db" / "workspace.db", "create table people(id text);")
    (src / "db" / "graphiti_kuzu.db").write_bytes(b"graph")
    (src / "providers.json").write_text("{}")
    (src / "characters" / "hiro").mkdir(parents=True)
    (src / "channels").mkdir()
    (src / "channels" / "session.db").write_bytes(b"wa")
    dst.mkdir(parents=True)
    real_copy = data.shutil.copy2

    def locked(s, d, *a, **k):  # Kuzu's file, locked while env0's core runs
        if Path(s).name == "graphiti_kuzu.db":
            raise PermissionError(13, "locked")
        return real_copy(s, d, *a, **k)

    monkeypatch.setattr(data.shutil, "copy2", locked)
    lines = data.copy_group(src, dst, data.CORE, lists)
    assert (dst / "db" / "workspace.db").exists() and (dst / "providers.json").exists()
    assert (dst / "characters" / "hiro").is_dir() and not (dst / "channels").exists()
    assert lines == ["core/db/graphiti_kuzu.db: not copied (locked); the graph, locked while a core runs"]


# ----------------------------------------------------------------------------------------- live -> env0


def test_per_place_settings_are_the_kits_the_apps_own_and_addresses_logins_and_tokens(lists):
    for key in ("ha_url", "ha_token", "mqtt_host", "adguard_login", "tv_cast", "hiroleague_url", "nethiro_url",
                "core_ai_profiles", "some_new_secret"):
        assert data.is_place_key(key, "homehiro", lists), key
    for key in ("status_home_tz", "dns_blocking", "points_rules", "home_devices", "traffic_settings"):
        assert not data.is_place_key(key, "homehiro", lists), key
    assert not data.is_place_key("mqtt_host", "studyhiro", lists)  # HomeHiro's own key, not StudyHiro's


def live_home(tmp_path):
    """A fake Simone: the live databases in tmp folders, where the fixture lists name them."""
    live = tmp_path / "live"
    db(live / "homehiro" / "homehiro.db", "pragma journal_mode=wal;" + SETTING +
       "insert into setting values ('ha_token','live-secret-token'),('ha_url','http://ha'),('tv_cast','[1]'),"
       "('status_home_tz','tz');"
       "create table websession(id text primary key, user_id text);"
       "insert into websession values ('live-session-cookie','p1');"
       "create table person(id integer, name text); insert into person values (1,'A'),(2,'B'),(3,'C');")
    db(live / "core" / "db" / "workspace.db", "create table people(person_id text, name text, password_hash text);"
       "insert into people values ('p1','A','h');"
       "create table extensions(extension_id text, public_key text); insert into extensions values ('e1','live-key');")
    return live


def test_a_live_copy_is_scrubbed_before_it_leaves_simone(tmp_path, lists):
    live_home(tmp_path)
    out = tmp_path / "copy"
    run = subprocess.run([sys.executable, "-"], input=data.scrub_script(str(out), lists), capture_output=True,
                         text=True)
    assert run.returncode == 0, run.stderr
    meta = json.loads(run.stdout)
    hh = meta["homehiro/homehiro.db"]
    assert hh["live"]["websession"] == 1 and hh["copy"]["websession"] == 0
    assert hh["scrubbed"]["setting"] == ["ha_token", "ha_url", "tv_cast"]
    assert hh["copy"]["person"] == hh["live"]["person"] == 3 and hh["check"] == "ok"
    assert meta["core/db/data.db"] == {"missing": True}
    assert meta["core/db/workspace.db"]["scrubbed"] == {"extensions": 1}
    assert meta["nethiro/nethiro.db"] == {"missing": True}
    raw = (out / "homehiro" / "homehiro.db").read_bytes()
    assert b"live-secret-token" not in raw and b"live-session-cookie" not in raw  # overwritten, not only unlinked
    assert not (out / "homehiro" / "homehiro.db-wal").exists()
    assert rows(out / "homehiro" / "homehiro.db", "select key from setting") == [("status_home_tz",)]


def closed_script(tmp_path, lists, monkeypatch, helper):
    """The script for a Simone whose HomeHiro folder this login may not open, as an app the core installs keeps its
    own; `helper`: what stands in for hiro-app-data. (Refused in the script itself: Windows has no such folder.)"""
    monkeypatch.setattr(data, "APP_DATA", [sys.executable, "-c", helper])
    refuse = (
        "import os\nreal_stat = os.stat\n"
        "def stat(p, *a, **k):\n"
        "    if str(p).endswith('homehiro.db') and 'live' in str(p):\n        raise PermissionError(13, 'closed', p)\n"
        "    return real_stat(p, *a, **k)\nos.stat = stat\n")
    return refuse + data.scrub_script(str(tmp_path / "copy"), lists)


def run_script(script):
    return subprocess.run([sys.executable, "-"], input=script, capture_output=True, text=True)


def test_an_installed_apps_closed_data_comes_through_the_helper_scrubbed(tmp_path, lists, monkeypatch):
    src = live_home(tmp_path) / "homehiro" / "homehiro.db"
    app = Path(lists["homehiro"].live).parent.name  # the helper names an app by its folder: apps/<app>/data
    helper = (f"import sys, tarfile\nwith tarfile.open(fileobj=sys.stdout.buffer, mode='w|') as t:\n"
              f"    t.add({str(src)!r}, {app + '/homehiro.db'!r})")
    run = run_script(closed_script(tmp_path, lists, monkeypatch, helper))
    assert run.returncode == 0, run.stderr
    hh = json.loads(run.stdout)["homehiro/homehiro.db"]
    assert hh["copy"]["person"] == 3 and hh["scrubbed"]["setting"] == ["ha_token", "ha_url", "tv_cast"]
    assert b"live-secret-token" not in (tmp_path / "copy" / "homehiro" / "homehiro.db").read_bytes()


@pytest.mark.parametrize("helper", ["import sys; sys.exit('sudo: a password is required')", "pass"])
def test_a_closed_database_nobody_hands_over_stops_the_copy(tmp_path, lists, monkeypatch, helper):
    """A fix: it read as "not on Simone", and env0 kept its old data while its card said it was live's."""
    live_home(tmp_path)
    run = run_script(closed_script(tmp_path, lists, monkeypatch, helper))
    assert run.returncode != 0 and "homehiro.db" in run.stderr and "closed to this login" in run.stderr


def test_every_apps_own_database_leaves_the_kits_sessions_behind_whatever_its_list_names(tmp_path, lists):
    """A fix: CodeHiro took the kit's sign-in, its list named only its older table, and live's sessions, each with a
    person's proof for the core, would have been copied. NetHiro's list here names none."""
    assert lists["nethiro"].item("nethiro.db").place_tables == ("websession",)
    db(tmp_path / "live" / "nethiro" / "nethiro.db", "create table websession(id text, core_token text);"
       "insert into websession values ('s', 'live-proof');")
    run = run_script(data.scrub_script(str(tmp_path / "copy"), lists))
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout)["nethiro/nethiro.db"]["copy"]["websession"] == 0
    assert b"live-proof" not in (tmp_path / "copy" / "nethiro" / "nethiro.db").read_bytes()


def test_a_column_named_like_a_secret_that_no_list_decides_stops_the_copy_before_it_starts(tmp_path, lists, monkeypatch):
    live = live_home(tmp_path)  # its people.password_hash is decided: copied, with why
    db(live / "studyhiro" / "studyhiro.db", "create table shared(id integer, access_token text, tokens_in integer);")
    script = data.scrub_script(str(tmp_path / "copy"), lists)
    run = run_script(script)
    assert json.loads(run.stdout) == {"undecided": {"studyhiro/studyhiro.db": ["shared.access_token"]}}
    assert not (tmp_path / "copy").exists()

    hw, asked = FakeHw(tmp_path), []
    hw.step = lambda *a, **_: contextmanager(lambda: (yield))()
    monkeypatch.setattr(data, "ssh", lambda args, **_: asked.append(args[0]) or run.stdout)
    with pytest.raises(FakeHw.Stop, match=r"(?s)Nothing was copied.*shared.access_token \(in studyhiro/data.toml\)"):
        data.fetch(hw, lists)
    assert asked == ["python3", "rm"]  # nothing brought here


def test_env0s_databases_say_what_would_stop_the_next_copy(tmp_path, lists):
    hw = FakeHw(tmp_path)
    db(hw.data_dir(0) / "homehiro" / "homehiro.db", "create table websession(core_token text); create table a(token text);")
    db(hw.data_dir(0) / "core" / "default" / "db" / "workspace.db", "create table people(password_hash text);")
    s = data.survey(hw, lists, "env0")
    assert s["undecided"] == {"homehiro/homehiro.db": ["a.token"]}
    assert data.said_limits({"undecided": s["undecided"]})[1] == "  homehiro/homehiro.db: a.token (in homehiro/data.toml)"


@contextmanager
def only_readable(src):
    """SQLite can't make its own files beside `src`, as in a folder the login may not write to. Windows has no such
    folder for its owner, so a folder stands where the -shm file goes; Linux reads past that one (a fix: the test
    failed on Simone)."""
    if os.name == "nt":
        shm = Path(f"{src}-shm")
        shm.mkdir()
        try:
            yield
        finally:
            shm.rmdir()
    else:
        src.parent.chmod(0o555)
        try:
            yield
        finally:
            src.parent.chmod(0o755)


def test_a_live_database_nothing_has_open_is_copied_by_a_login_that_can_only_read(tmp_path, lists):
    src = live_home(tmp_path) / "homehiro" / "homehiro.db"
    out = tmp_path / "copy"
    script = data.scrub_script(str(out), lists)
    with only_readable(src):
        run = subprocess.run([sys.executable, "-"], input=script, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout)["homehiro/homehiro.db"]["copy"]["person"] == 3
    # Rows not yet in the file itself: never read as it stands, which would leave them out
    Path(f"{src}-wal").write_bytes(b"rows still to come")
    with only_readable(src):
        run = subprocess.run([sys.executable, "-"], input=script, capture_output=True, text=True)
    assert run.returncode != 0


def test_env0_keeps_its_own_settings_sessions_and_pairings_when_a_live_copy_takes_its_place(tmp_path, lists):
    live = db(tmp_path / "copy" / "homehiro.db", SETTING + "insert into setting values ('status_home_tz','live-tz');"
              "create table websession(id text, user_id text, device text);"
              "create table person(id integer, name text); insert into person values (1,'A'),(2,'B');")
    old = db(tmp_path / "env0" / "homehiro.db", SETTING + "insert into setting values ('ha_url','http://dev'),"
             "('ha_token','dev-token'),('status_home_tz','old-tz');"
             "create table websession(id text, user_id text); insert into websession values ('s','u');"
             "create table person(id integer, name text); insert into person values (9,'old');")
    new = tmp_path / "env0" / "homehiro.db.refresh"
    counts, back = data.build(live, old, new, "homehiro/homehiro.db", lists)
    assert dict(rows(new, "select key, value from setting")) == {
        "status_home_tz": "live-tz", "ha_url": "http://dev", "ha_token": "dev-token"}
    assert rows(new, "select id, user_id, device from websession") == [("s", "u", None)]
    assert rows(new, "select name from person order by id") == [("A",), ("B",)]
    assert counts == {"person": 2, "setting": 3, "websession": 1} and back == {"setting": 2, "websession": 1}


def test_a_new_database_with_no_env0_copy_is_taken_as_it_is(tmp_path, lists):
    live = db(tmp_path / "copy" / "data.db", "create table messages(id integer); insert into messages values (1);")
    counts, back = data.build(live, tmp_path / "env0" / "data.db", tmp_path / "data.db.refresh", "core/db/data.db",
                              lists)
    assert counts == {"messages": 1} and back == {}


def test_the_report_shows_live_copy_and_env0_with_what_was_left_out(lists):
    meta = {"homehiro/homehiro.db": {"live": {"setting": 5, "websession": 2, "person": 3},
                                     "copy": {"setting": 3, "websession": 0, "person": 3},
                                     "scrubbed": {"setting": ["ha_token", "ha_url"], "websession": 2},
                                     "check": "ok", "alembic": "abc", "bytes": 2**20},
            "core/db/data.db": {"missing": True}}
    text = data.report(meta, {}, {"homehiro/homehiro.db": {"setting": 4, "websession": 1, "person": 3}},
                       {"homehiro/homehiro.db": {"setting": 1, "websession": 1}})
    assert "not copied: ha_token, ha_url; env0's 1 kept" in text
    assert "2 row(s) not copied; env0's 1 kept" in text
    assert "core/db/data.db: not on Simone" in text
    assert "homehiro: hiroleague, streams, *.before-*" in data.left_out(lists)


def test_a_live_copy_from_before_the_lists_is_refused_before_anything_changes(tmp_path, lists):
    src = tmp_path / "old-copy"
    src.mkdir()
    (src / "counts.json").write_text(json.dumps({"core/workspace.db": {"missing": True}}))

    class Hw:
        class Stop(Exception):
            pass

    with pytest.raises(Hw.Stop, match="fetch a new copy"):
        data.apply(Hw, src, lists)


def test_a_folder_simone_doesnt_have_yet_is_skipped_and_env0s_stays(tmp_path, lists, monkeypatch):
    asked = []

    def ssh(args, **_):
        asked.append(args)
        return "no\n"  # nothing uploaded on live yet

    monkeypatch.setattr(data, "ssh", ssh)

    class Hw:
        @staticmethod
        def data_dir(env):
            return tmp_path / "env0"

        @staticmethod
        def app_data(env, a):
            return tmp_path / "env0" / a.repo

    (tmp_path / "env0" / "studyhiro" / "files").mkdir(parents=True)
    (tmp_path / "env0" / "studyhiro" / "files" / "mine.jpg").write_bytes(b"m")
    lines = data.copy_files(Hw, tmp_path / "archive", lists)
    assert "studyhiro/files: not on Simone, env0's left as it is" in lines
    assert (tmp_path / "env0" / "studyhiro" / "files" / "mine.jpg").read_bytes() == b"m"
    assert not (tmp_path / "archive").exists() and all(a[0] == "test" for a in asked)


def test_a_change_in_an_environment_replaces_its_link_and_leaves_env0s_file(tmp_path, lists):
    env0, env = tmp_path / "env0" / "studyhiro", tmp_path / "env1" / "studyhiro"
    (env0 / "files").mkdir(parents=True)
    (env0 / "files" / "a.jpg").write_bytes(b"env0")
    data.link_pictures(env0, env, "studyhiro", lists)
    # As the backend kit's files.write_bytes does: a new file renamed over the old one
    tmp = env / "files" / ".a.jpg.tmp"
    tmp.write_bytes(b"task")
    tmp.replace(env / "files" / "a.jpg")
    assert (env / "files" / "a.jpg").read_bytes() == b"task" and (env0 / "files" / "a.jpg").read_bytes() == b"env0"


def test_what_no_list_covers_is_found_in_env0_and_live_and_told_to_codehiro(tmp_path, lists, monkeypatch):
    (tmp_path / "env0" / "homehiro" / "tts-cache").mkdir(parents=True)
    (tmp_path / "env0" / "homehiro" / "people").mkdir()
    sent = []

    class Hw:
        @staticmethod
        def data_dir(env):
            return tmp_path / "env0"

        @staticmethod
        def app_data(env, a):
            return tmp_path / "env0" / a.repo

        @staticmethod
        def event(**e):
            sent.append(e)

    monkeypatch.setattr(data, "live_listing", lambda lst, group: ["new-uploads", "studyhiro.db"] if group == "studyhiro" else [])
    monkeypatch.setattr(data, "live_bytes", lambda lst, names: ({n: 7 for n in names}, []))
    (tmp_path / "env0" / "homehiro" / "people" / "a.jpg").write_bytes(b"12345")
    found = data.report_drift(Hw, lists)
    assert found == [{"group": "homehiro", "place": "env0", "names": ["tts-cache"]},
                     {"group": "studyhiro", "place": "live", "names": ["new-uploads"]}]
    assert sent[0]["sizes"]["homehiro"] == {"people": 5} and sent[1]["sizes"]["studyhiro"] == {"studyhiro.db": 7}
    assert [(e["step"], e["place"], e["unlisted"]) for e in sent] == [
        ("copy-lists", "env0", [{"group": "homehiro", "names": ["tts-cache"]}]),
        ("copy-lists", "live", [{"group": "studyhiro", "names": ["new-uploads"]}])]
    assert data.said_drift([]) == ["  nothing: every file in the data folders looked at is listed."]


def test_live_sizes_count_what_du_can_read_and_name_what_it_read_only_in_part(lists, monkeypatch):
    """A fix: du on a folder private to the core's account (its Claude Code sessions) exited 1, and the comparison after
    each deploy said only "Copy lists not compared with live"."""
    asked = []
    said = ("12\tdb/data.db\n"
            "du: cannot read directory 'plans/claude_code/sessions': Permission denied\n"
            "du: cannot access 'plans/codex/tmp/x': Permission denied\n"
            "40\tplans\n")
    monkeypatch.setattr(data, "ssh", lambda args, **_: asked.append(args) or said)
    sizes, partial = data.live_bytes(lists["core"], ["db/data.db", "plans", "plansx"])
    assert sizes == {"db/data.db": 12, "plans": 40} and partial == ["plans"]
    assert asked[0][0].startswith(f"cd {lists['core'].live} && {{ du")  # a folder that is gone still fails the call
    assert data.said_limits({"partial": [{"group": "core", "names": partial}]})[0].endswith("core: plans")

    monkeypatch.setattr(data, "ssh", lambda args, **_: "du: cannot access 'db/data.db-shm': No such file or directory\n")
    with pytest.raises(RuntimeError, match="No such file"):
        data.live_bytes(lists["core"], ["db/data.db-shm"])


def test_a_live_folder_michels_account_cant_open_is_skipped_named_and_the_rest_compared(tmp_path, lists, monkeypatch):
    """A fix: CodeHiro's data is its own account's and the core's, and the deploy's comparison said "not compared" for
    every group. Now that group alone is skipped, and named."""
    sent = []

    class Hw:
        @staticmethod
        def data_dir(env):
            return tmp_path / "env0"

        @staticmethod
        def app_data(env, a):
            return tmp_path / "env0" / a.repo

        @staticmethod
        def event(**e):
            sent.append(e)

    allowed = []  # what aicam's helper lists, once Simone's sudo lets it

    def ssh(args, **_):
        if args == data.APP_LIST:
            if allowed:
                return json.dumps(allowed[0])
            raise RuntimeError("ssh simone sudo -n -u hiro failed: sudo: a password is required")
        if args[-1] == lists["studyhiro"].live:
            raise RuntimeError(f"ssh simone ls -1A {args[-1]} failed: ls: cannot open directory '{args[-1]}': "
                               "Permission denied")
        return "new-uploads\n" if args[-1] == lists["homehiro"].live else ""

    monkeypatch.setattr(data, "ssh", ssh)
    monkeypatch.setattr(data, "live_bytes", lambda lst, names: ({}, []))
    limits: dict = {}
    found = data.report_drift(Hw, lists, ("live",), limits=limits)
    assert found == [{"group": "homehiro", "place": "live", "names": ["new-uploads"]}]
    assert limits["unread"] == ["studyhiro"] and sent[0]["unread"] == ["studyhiro"]
    assert data.said_limits(limits) == ["Not compared, as Michel's account can't open their live folder: studyhiro. "
                                        "On Simone: sudo ~/aicam/host/install.sh"]

    # The helper lists it: compared and measured as the rest
    app = Path(lists["studyhiro"].live).parent.name
    allowed.append({app: {"sizes": {"studyhiro.db": 5, "files": 9, "new-cache": 2}, "partial": ["files"]}})
    s = data.survey(Hw, lists, "live")
    assert "unread" not in s and {"group": "studyhiro", "names": ["new-cache"]} in s["unlisted"]
    assert s["sizes"]["studyhiro"] == {"studyhiro.db": 5, "files": 9}
    assert s["partial"] == [{"group": "studyhiro", "names": ["files"]}]

    # ssh itself refused is no folder closed to Michel: the whole comparison still fails
    monkeypatch.setattr(data, "ssh", lambda args, **_: (_ for _ in ()).throw(
        RuntimeError("ssh simone ls -1A x failed: michelhabib@simone: Permission denied (publickey).")))
    with pytest.raises(RuntimeError, match="publickey"):
        data.report_drift(Hw, lists, ("live",))


def test_an_apps_setting_the_cores_list_already_covers_is_refused(tmp_path):
    (tmp_path / "hiroleague").mkdir()
    (tmp_path / "hiroleague" / "data.toml").write_text(CORE_LIST, "utf-8")
    (tmp_path / "homehiro").mkdir()
    item = '[[item]]\npath = "a.db"\nkind = "database"\nlive = "copy"\nenvs = "copy"\nwhy = "w"\n'
    for key, extra, says in (("hiroleague_url", "", "already makes it per-place"),  # the kit's key
                             ("tv_key", "", "already makes it per-place"),  # the pattern's (_key$)
                             ("ha_url", 'needs = "reads"\n', None)):  # the pattern's, but needs says more
        (tmp_path / "homehiro" / "data.toml").write_text(
            f'live = "~/h"\n{item}[[setting]]\nkey = "{key}"\n{extra}why = "w"\n', "utf-8")
        if says:
            with pytest.raises(copylist.ListError, match=says):
                copylist.load_all(tmp_path, ["homehiro"])
            assert copylist.main([str(tmp_path / "homehiro")]) == 1  # the commit's check says so too
        else:
            assert copylist.load_all(tmp_path, ["homehiro"])["homehiro"].settings[0].needs == "reads"


def test_a_lists_changes_are_said_and_what_widens_what_live_gives_is_marked():
    head = 'live = "~/h"\n[every_app]\nplace_key_pattern = "_url$"\nplace_keys = []\n'
    old = copylist.parse(head + '[[item]]\npath = "a.db"\nkind = "database"\nlive = "copy"\nenvs = "copy"\n'
                         'place_tables = ["websession"]\nwhy = "w"\n[[item]]\npath = "sounds"\nkind = "folder"\n'
                         'live = "own"\nenvs = "none"\nwhy = "w"\n[[item]]\npath = "old"\nkind = "folder"\nlive = "own"\n'
                         'envs = "none"\nwhy = "w"\n[[setting]]\nkey = "tv_cast"\nwhy = "w"\n', copylist.CORE)
    new = copylist.parse(head + '[[item]]\npath = "a.db"\nkind = "database"\nlive = "copy"\nenvs = "copy"\nwhy = "w"\n'
                         '[[item]]\npath = "sounds"\nkind = "folder"\nlive = "copy"\nenvs = "link"\nwhy = "w"\n'
                         '[[item]]\npath = "memos"\nkind = "folder"\nlive = "copy"\nenvs = "link"\nwhy = "w"\n'
                         '[[setting]]\nkey = "memo_state"\nwhy = "w"\n', copylist.CORE)
    assert copylist.changes(old, new) == [
        ("~ a.db: per-place tables websession -> none", True),  # sessions would now come from live
        ("~ sounds: from live own -> copy; to env1-env9 none -> link", True),
        ("+ memos: from live copy, to env1-env9 link", True),
        ("- old", False),
        ("+ setting memo_state: per place", False),
        ("- setting tv_cast: no longer per place", True),
    ]
    copies = copylist.parse(head + '[[item]]\npath = "a.db"\nkind = "database"\nlive = "copy"\nenvs = "copy"\n'
                            'place_tables = ["websession"]\ncopied_columns = { "t.token" = "w" }\nwhy = "w"\n',
                            copylist.CORE)
    assert ("~ a.db: copies t.token, named like a secret", True) in copylist.changes(old, copies)
    assert all(w for _, w in copylist.changes(None, new) if _.startswith("+ ") and "from live copy" in _)


# ----------------------------------------------------------------------------- each environment's data source


class FakeHw:
    """What data.py reads of hiro_work, rooted in a tmp folder."""

    class Stop(Exception):
        pass

    def __init__(self, root):
        self.ROOT = root

    def data_dir(self, env):
        return self.ROOT / "data" / f"env{env}"

    def app_data(self, env, a):
        return self.data_dir(env) / a.repo


def test_a_data_source_is_env0_vanilla_live_or_a_live_copy_by_its_stamp():
    assert data.parse_source("env0") == ("env0", None)
    assert data.parse_source("vanilla") == ("vanilla", None)
    assert data.parse_source("live:2026-11-16_0015") == ("live", "2026-11-16_0015")
    for bad in ("prod", "vanilla:2026-11-16_0015", "live:yesterday"):
        with pytest.raises(ValueError):
            data.parse_source(bad)


def test_an_environments_source_is_recorded_and_env0s_is_found_in_its_last_refresh(tmp_path):
    hw = FakeHw(tmp_path)
    assert data.read_source(hw, 2) is None
    report = tmp_path / "archive" / "env0-before-refresh-2026-11-16_0030" / "report.txt"
    report.parent.mkdir(parents=True)
    report.write_text("Live copy 2026-11-16_0015 into env0\n...", encoding="utf-8")
    env0 = data.read_source(hw, 0)
    assert (env0["source"], env0["stamp"]) == ("live", "2026-11-16_0015")
    assert env0["live_at"].startswith("2026-11-16T00:15") and env0["made_at"].startswith("2026-11-16T00:30")
    rec = data.write_source(hw, 2, "env0", env0["stamp"], env0["live_at"])
    assert data.read_source(hw, 2) == rec
    assert data.describe_source(rec).startswith("data: env0's copy, which left live 2026-11-16 00:15")
    assert data.describe_source(data.write_source(hw, 3, "vanilla")) == "data: vanilla (a fresh install, no family data)"


def live_copy(root, stamp, rows=3):
    d = root / "data" / "live-copies" / stamp
    db(d / "homehiro" / "homehiro.db", SETTING + "create table person(id integer, name text);"
       + "".join(f"insert into person values ({i}, 'p{i}');" for i in range(rows)))
    (d / "counts.json").write_text(json.dumps({
        "homehiro/homehiro.db": {"live": {"person": rows, "setting": 0}, "copy": {"person": rows, "setting": 0},
                                 "scrubbed": {}, "check": "ok", "alembic": None, "bytes": 1},
        "core/db/data.db": {"missing": True}}), encoding="utf-8")
    return d


def test_the_live_copies_on_the_pc_say_their_size_rows_and_which_env0_holds(tmp_path):
    hw = FakeHw(tmp_path)
    live_copy(tmp_path, "2026-11-15_2300", rows=2)
    live_copy(tmp_path, "2026-11-16_0015", rows=3)
    data.write_source(hw, 0, "live", "2026-11-16_0015", data.stamp_time("2026-11-16_0015"))
    copies = data.live_copy_list(hw)
    assert [(c["stamp"], c["databases"], c["rows"], c["in_env0"]) for c in copies] == [
        ("2026-11-16_0015", 1, 3, True), ("2026-11-15_2300", 1, 2, False)]
    assert copies[0]["bytes"] > 0


def test_a_live_copy_younger_than_an_hour_is_used_and_an_older_one_fetched_again(tmp_path, lists, monkeypatch):
    hw = FakeHw(tmp_path)
    now = data.datetime.now()
    fresh = live_copy(tmp_path, (now - timedelta(minutes=10)).strftime(data.STAMP))
    assert data.fresh_copy(hw, lists) == fresh
    old_stamp = (now - timedelta(hours=3)).strftime(data.STAMP)
    import shutil
    shutil.rmtree(fresh)
    old = live_copy(tmp_path, old_stamp)
    fetched = []
    monkeypatch.setattr(data, "fetch", lambda hw_, lists_: fetched.append(1) or tmp_path / "new")
    assert data.fresh_copy(hw, lists) == tmp_path / "new" and fetched == [1]
    assert data.fresh_copy(hw, lists, old_stamp) == old  # named: used as it is
    with pytest.raises(FakeHw.Stop):
        data.fresh_copy(hw, lists, "2020-01-01_0000")


def test_a_live_copys_databases_take_an_environments_place_with_its_own_per_place_rows(tmp_path, lists):
    hw = FakeHw(tmp_path)
    src = live_copy(tmp_path, "2026-11-16_0015", rows=5)
    target = db(tmp_path / "data" / "env2" / "homehiro" / "homehiro.db", SETTING
                + "insert into setting values ('ha_token','env0-token'),('status_home_tz','tz');"
                + "create table person(id integer, name text); insert into person values (9,'env0');")
    lines = data.copy_live_into(hw, 2, src, lists)
    assert lines == ["homehiro/homehiro.db: from live copy 2026-11-16_0015"]
    assert rows(target, "select count(*) from person") == [(5,)]  # live's rows
    assert rows(target, "select key from setting") == [("ha_token",)]  # env0's own per-place row kept


def test_a_live_copy_from_before_the_lists_is_refused_for_an_environment_too(tmp_path, lists):
    hw = FakeHw(tmp_path)
    src = tmp_path / "data" / "live-copies" / "2026-11-16_0015"
    src.mkdir(parents=True)
    (src / "counts.json").write_text(json.dumps({"core/workspace.db": {"live": {}, "copy": {}}}), encoding="utf-8")
    with pytest.raises(FakeHw.Stop, match="no copy list names"):
        data.copy_live_into(hw, 2, src, lists)
    assert not (tmp_path / "data" / "env2" / "core").exists()  # nothing was written


# ----------------------------------------------------------------------------- the PC's dev secrets

SECRET_LISTS = {
    "core": CORE_LIST.replace("LIVE", "~/x") + '''
[[secret]]
name = "openai_api_key"
what = "OpenAI's key"
when = "ai"
env = "OPENAI_API_KEY"
why = "AI"
[[secret]]
name = "plan_codex"
what = "Codex's sign-in"
folder = "plans/codex"
why = "never copied"
''',
    "homehiro": APP_LISTS["homehiro"].replace("LIVE", "~/x") + '''
[[secret]]
name = "ha_token"
what = "HA's token"
when = "reads"
setting = "ha_token"
why = "HA"
[[secret]]
name = "mqtt_password"
what = "MQTT"
when = "reads"
setting = "mqtt_password"
why = "MQTT"
''',
}


@pytest.fixture
def secret_lists(tmp_path, monkeypatch):
    root = tmp_path / "repos"
    for group, text in SECRET_LISTS.items():
        repo = "hiroleague" if group == "core" else group
        (root / repo).mkdir(parents=True)
        (root / repo / "data.toml").write_text(text, "utf-8")
    text = APP_LISTS["homehiro"].replace("LIVE", "~/x")
    (root / "homehiro" / "data.toml").write_text(SECRET_LISTS["homehiro"].replace(
        '[[setting]]\nkey = "tv_cast"', '[[setting]]\nkey = "mqtt_password"\nneeds = "reads"\nwhy = "MQTT"\n[[setting]]\nkey = "tv_cast"'), "utf-8")
    monkeypatch.setattr(data, "APPS", ["homehiro"])
    return data.load(root)


@pytest.mark.parametrize("bad, says", [
    ('[[secret]]\nname = "k"\nwhat = "w"\nwhy = "w"\n', "one of setting, env or folder"),
    ('[[secret]]\nname = "k"\nwhat = "w"\nwhy = "w"\nwhen = "ai"\nfolder = "plans/x"\n', "never given"),
    ('[[secret]]\nname = "K-1"\nwhat = "w"\nwhy = "w"\nenv = "X"\n', "lower case"),
    ('[[secret]]\nname = "k"\nwhat = "w"\nwhy = "w"\nwhen = "sometimes"\nenv = "X"\n', "when"),
])
def test_a_wrong_secret_line_is_refused(bad, says):
    head = 'live = "~/x"\n[[item]]\npath = "a"\nkind = "folder"\nlive = "own"\nenvs = "none"\nwhy = "w"\n'
    with pytest.raises(copylist.ListError, match=says):
        copylist.parse(head + bad, "homehiro")


def test_a_secret_in_a_setting_that_isnt_per_place_is_refused(tmp_path):
    (tmp_path / "hiroleague").mkdir()
    (tmp_path / "hiroleague" / "data.toml").write_text(CORE_LIST.replace("LIVE", "~/x"), "utf-8")
    (tmp_path / "homehiro").mkdir()
    (tmp_path / "homehiro" / "data.toml").write_text(
        'live = "~/h"\n[[item]]\npath = "a.db"\nkind = "database"\nlive = "copy"\nenvs = "copy"\nwhy = "w"\n'
        '[[secret]]\nname = "pin"\nwhat = "a pin"\nwhen = "reads"\nsetting = "door_pin"\nwhy = "w"\n', "utf-8")
    with pytest.raises(copylist.ListError, match="isn't per-place"):
        copylist.load_all(tmp_path, ["homehiro"])


def test_the_store_is_filled_once_from_env0_and_the_pc_never_from_a_folder(tmp_path, secret_lists):
    hw = FakeHw(tmp_path)
    db(tmp_path / "data" / "env0" / "homehiro" / "homehiro.db", SETTING
       + "insert into setting values ('ha_token','env0-token'),('mqtt_password','env0-mqtt');")
    took = data.fill_store(hw, secret_lists, {"OPENAI_API_KEY": "pc-key"})
    assert sorted(took) == ["ha_token", "mqtt_password", "openai_api_key"]
    assert data.read_store(hw) == {"ha_token": "env0-token", "mqtt_password": "env0-mqtt", "openai_api_key": "pc-key"}
    assert data.fill_store(hw, secret_lists, {"OPENAI_API_KEY": "another"}) == []  # what it has, it keeps
    assert data.secret_states(hw, secret_lists) == {
        "openai_api_key": "set", "plan_codex": "never", "ha_token": "set", "mqtt_password": "set"}


def test_an_environment_gets_a_secret_only_while_it_asks_for_its_system_and_a_missing_one_is_named(
        tmp_path, secret_lists):
    env = tmp_path / "env2"
    copy = db(env / "homehiro" / "homehiro.db", SETTING
              + "insert into setting values ('ha_token','env0-token'),('mqtt_password','env0-mqtt'),('a','1');")
    did, missing = data.give_secrets(env, [data.READS], secret_lists, {"ha_token": "dev-token"})
    assert dict(rows(copy, "select key, value from setting")) == {"a": "1", "ha_token": "dev-token"}  # env0's gone
    assert missing == ["mqtt_password"] and json.loads((env / "source.json").read_text())["missing_secrets"] == missing
    assert "homehiro: 1 secret(s) from the PC's store" in did
    did, missing = data.give_secrets(env, [], secret_lists, {"ha_token": "dev-token"})
    assert dict(rows(copy, "select key, value from setting")) == {"a": "1"} and missing == []  # reads off: none


def test_a_cores_ai_keys_come_from_the_store_only_with_real_ai(secret_lists):
    environ = {"OPENAI_API_KEY": "pc-key", "PATH": "p"}
    assert data.core_env(environ, [], secret_lists, {"openai_api_key": "dev-key"}) == {"OPENAI_API_KEY": ""}
    assert data.core_env(environ, [data.AI], secret_lists, {"openai_api_key": "dev-key"}) == {"OPENAI_API_KEY": "dev-key"}
