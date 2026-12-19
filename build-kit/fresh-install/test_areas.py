"""The areas' helpers, which run inside a throwaway machine: typing a password at a terminal (typed.py), the admin
asked as its page asks it (admin.py), the household read before and after an upgrade (household.py), the browser's
walk called step by step (browser.py: its calls and what it prints; the walk itself runs only in a machine, where
Playwright is), what the install area reads of an install (install/state.py) and https asked as a device asks it
(install/https.py, against the core's own certificates). On this computer only: the admin and the
core's control port are fakes on 127.0.0.1, the questions a small Python program."""

from __future__ import annotations

import importlib.util
import json
import os
import struct
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

AREAS = Path(__file__).resolve().parent / "areas"
TYPED = AREAS / "onboarding" / "typed.py"


def _load(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # a dataclass reads its own module (browser.py's Seen)
    spec.loader.exec_module(module)
    return module


admin = _load(AREAS / "onboarding" / "admin.py")
household = _load(AREAS / "upgrade" / "household.py")
browser = _load(AREAS / "e2e" / "browser.py")  # Playwright is imported only by a walk: none here
https = _load(AREAS / "install" / "https.py")
state = _load(AREAS / "install" / "state.py")  # the core is imported only to find its workspace: none here

# Asks for a password twice, hidden, as `hiro people owner` does (getpass: a terminal only)
ASKS = """
import getpass, sys
if not sys.stdin.isatty():
    print("not a terminal"); sys.exit(4)
a = getpass.getpass("Password (at least 8 characters): ")
b = getpass.getpass("Repeat for confirmation: ")
print("same" if a == b == "lab-test-pass" else "different")
sys.exit(0 if a == b == "lab-test-pass" else 3)
"""


def _typed(*args: str, password: str | None = "lab-test-pass") -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "LAB_PASSWORD"}
    if password is not None:
        env["LAB_PASSWORD"] = password
    return subprocess.run([sys.executable, str(TYPED), *args], capture_output=True, text=True, env=env, timeout=120,
                          check=False)


def test_typed_answers_each_hidden_question_at_a_terminal_and_never_prints_the_answer(tmp_path) -> None:
    asks = tmp_path / "asks.py"  # a file: Windows' cmd carries no line break in a command line
    asks.write_text(ASKS, encoding="utf-8")
    done = _typed("--answer", "Password", "LAB_PASSWORD", "--answer", "Repeat", "LAB_PASSWORD", "--",
                  sys.executable, str(asks))
    assert done.returncode == 0, done.stdout + done.stderr
    assert "same" in done.stdout and "answered 'Repeat'" in done.stdout
    assert "lab-test-pass" not in done.stdout + done.stderr


def test_typed_says_which_question_never_came() -> None:
    done = _typed("--answer", "Password", "LAB_PASSWORD", "--", sys.executable, "-c", "print('no question')")
    assert done.returncode == 1 and "'Password' was never asked" in done.stdout


def test_typed_takes_an_answer_only_from_a_variable_that_is_set() -> None:
    done = _typed("--answer", "Password", "LAB_PASSWORD", "--", sys.executable, "-c", "pass", password=None)
    assert done.returncode != 0 and "LAB_PASSWORD isn't set" in done.stderr


class _FakeAdmin(BaseHTTPRequestHandler):
    """The admin behind the front door: the sign-in, who is signed in, Providers' Scan environment."""

    password = "lab-test-pass"
    seen: list[tuple[str, str, str]] = []
    anyone_signs_in = True

    def _answer(self, status: int, body: dict, cookie: str = "") -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        if cookie:
            self.send_header("Set-Cookie", f"{cookie}; HttpOnly; Path=/")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802 (http.server's name)
        self.seen.append(("GET", self.path, self.headers.get("Host", "")))
        signed = self.headers.get("Cookie") == "hiro_admin_1=token"
        self._answer(200, {"signed_in": signed, "owner": signed, "anyone_signs_in": self.anyone_signs_in})

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
        self.seen.append(("POST", self.path, self.headers.get("Host", "")))
        if self.path == "/api/auth/sign-in":
            if body == {"sign_in": "owner", "password": self.password}:
                self._answer(200, {"person": {"name": "Lab Owner"}}, cookie="hiro_admin_1=token")
            else:
                self._answer(401, {"detail": "Wrong name or password."})
        elif self.path == "/api/providers/scan-env" and self.headers.get("Cookie") == "hiro_admin_1=token":
            self._answer(200, {"data": 1})
        else:
            self._answer(401, {"detail": "Sign in to the admin first."})

    def log_message(self, *_args) -> None:
        return


@pytest.fixture
def front_door(monkeypatch):
    _FakeAdmin.seen = []
    _FakeAdmin.anyone_signs_in = True
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeAdmin)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(admin, "FRONT_DOOR", ("127.0.0.1", server.server_address[1]))
    monkeypatch.setenv("LAB_PASSWORD", "lab-test-pass")
    yield _FakeAdmin
    server.shutdown()
    server.server_close()


def test_the_owner_signs_in_at_the_core_s_name_then_presses_scan_environment(front_door, capsys) -> None:
    assert admin.main(["hirofresh", "scan-env", "owner"]) == 0
    assert front_door.seen == [("POST", "/api/auth/sign-in", "hirofresh.local"),
                               ("POST", "/api/providers/scan-env", "hirofresh.local")]
    said = capsys.readouterr().out
    assert "lab-test-pass" not in said and "token" not in said  # neither the password nor the session


def test_a_wrong_password_fails_the_sign_in(front_door, monkeypatch) -> None:
    monkeypatch.setenv("LAB_PASSWORD", "wrong-one")
    with pytest.raises(SystemExit, match="couldn't sign in"):
        admin.main(["hirofresh", "sign-in", "owner"])
    assert admin.main(["hirofresh", "nobody"]) == 1  # someone signs in already
    front_door.anyone_signs_in = False
    assert admin.main(["hirofresh", "nobody"]) == 0


# What the core's commands print, as rich's tables with the run's 160 columns
SHOW = """             Workspace: default
  Name          default
  ID            3f2a9c1e-5b7d-4e2a-9c1e-5b7d4e2a9c1e
  Path          /home/person/.local/share/hiro/workspaces/default
  Device ID     dev-8a1b2c3d
  HTTP port     18080
"""
CHARACTERS = "  id          name\n  hiro        Hiro\n  lab-friend  Lab Friend\n"
PROVIDERS = "┃ id     ┃ display ┃\n│ openai │ OpenAI  │\n"


def test_the_household_is_read_from_the_core_s_own_tables(monkeypatch) -> None:
    said = {("workspaces", "show"): SHOW, ("character", "list"): CHARACTERS, ("provider", "list"): PROVIDERS}
    monkeypatch.setattr(household, "said", lambda *args: said[args])
    found = household.household()
    assert found == {"workspace_id": "3f2a9c1e-5b7d-4e2a-9c1e-5b7d4e2a9c1e", "device_id": "dev-8a1b2c3d",
                     "character": True, "provider": True}
    assert household.missing(found, provider=True) == []
    said[("provider", "list")] = "No providers configured for this workspace."
    said[("workspaces", "show")] = SHOW.replace("dev-8a1b2c3d", "—")
    assert household.missing(household.household(), provider=True) == ["no device id in `hiro workspaces show`",
                                                                       "openai isn't in `hiro provider list`"]
    # 0.2.0 stores no key where no keyring answers: the household is then kept without one
    assert household.missing(household.household(), provider=False) == ["no device id in `hiro workspaces show`"]


def test_an_upgrade_that_changed_the_workspace_or_the_machine_is_found(monkeypatch, tmp_path) -> None:
    said = {("workspaces", "show"): SHOW, ("character", "list"): CHARACTERS, ("provider", "list"): PROVIDERS}
    monkeypatch.setattr(household, "said", lambda *args: said[args])
    before = tmp_path / "before.json"
    assert household.main(["record", str(before)]) == 0 and before.is_file()
    assert household.main(["same", str(before)]) == 0
    said[("provider", "list")] = "No providers configured for this workspace."
    assert household.main(["same", str(before)]) == 1  # the release stored a key: it must be kept
    said[("provider", "list")] = PROVIDERS
    said[("workspaces", "show")] = SHOW.replace("3f2a9c1e-5b7d-4e2a-9c1e-5b7d4e2a9c1e", "a-new-one")
    assert household.main(["same", str(before)]) == 1


# The browser's walk (areas/e2e/browser.py)


def test_a_walk_is_called_with_its_step_and_only_the_argument_that_step_takes() -> None:
    assert browser.parse(["hirofresh-mac15", "opens"]) == ("hirofresh-mac15", "opens", "")
    assert browser.parse(["hirofresh-mac15", "sign-in", "owner"]) == ("hirofresh-mac15", "sign-in", "owner")
    assert browser.parse(["hirofresh-mac15", "app", "CodeHiro"]) == ("hirofresh-mac15", "app", "CodeHiro")
    for wrong in (["core"], ["core", "nowhere"], ["core", "sign-in"], ["core", "opens", "extra"],
                  ["core", "app", "CodeHiro", "extra"]):
        with pytest.raises(SystemExit) as e:
            browser.parse(wrong)
        assert e.value.code == 2, wrong


def test_a_page_s_address_is_said_without_its_query_where_a_sign_in_s_code_rides() -> None:
    assert browser.plain("http://code.hirofresh.local/api/auth/back?code=one-time&next=%2F#top") ==         "http://code.hirofresh.local/api/auth/back"
    assert browser.plain("about:blank") == "about:blank"


def test_a_server_error_fails_the_step_and_a_refused_request_is_only_said() -> None:
    seen = browser.Seen()
    seen._failed(401, "GET", "http://hirofresh.local/api/auth/me?x=1")
    assert seen.failed == ["HTTP 401 GET http://hirofresh.local/api/auth/me"] and seen.fatal == []
    seen._failed(502, "GET", "http://code.hirofresh.local/")
    seen._error("console: a warning the page logged")
    assert seen.fatal == ["HTTP 502 GET http://code.hirofresh.local/"]
    seen._error("uncaught: TypeError", fatal=True)
    assert seen.fatal[-1] == "uncaught: TypeError"


def test_a_step_after_the_sign_in_needs_its_session(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setenv("E2E_STATE", str(tmp_path / "session.json"))
    assert browser.main(["hirofresh", "providers"]) == 1
    assert "the sign-in step comes first" in capsys.readouterr().out


# --- install/state.py: what the install area reads of an install ----------------------------------------------------

class _FakeControlPort(BaseHTTPRequestHandler):
    """The core's control port: every route needs this start's token; setup_link is refused on the port."""

    token = "this-start-s-token"
    seen: ClassVar[list[tuple[str, str, str]]] = []

    def _answer(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _allowed(self) -> bool:
        return self.headers.get("Authorization") == f"Bearer {self.token}"

    def do_GET(self) -> None:
        self.seen.append(("GET", self.path, self.headers.get("Authorization") or ""))
        if not self._allowed():
            self._answer(401, {"detail": "Hiro's control port needs its token."})
        else:
            self._answer(200, {"running": True})

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
        self.seen.append(("POST", self.path, json.dumps(body)))
        if not self._allowed():
            self._answer(401, {"detail": "Hiro's control port needs its token."})
        elif body.get("tool") == "setup_link":
            self._answer(403, {"detail": "A setup link is made in the admin, never on the control port."})
        else:
            self._answer(200, {"tool": body.get("tool"), "result": {}})

    def log_message(self, *_args) -> None:
        return


@pytest.fixture
def workspace(tmp_path):
    """A workspace as the core leaves it: its config naming its port, its token, its settings."""
    _FakeControlPort.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeControlPort)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    ws = tmp_path / "default"
    (ws / "run").mkdir(parents=True)
    (ws / "config.json").write_text(json.dumps({"http_host": "127.0.0.1", "http_port": server.server_address[1]}))
    (ws / "run" / "control.token").write_text(_FakeControlPort.token + "\n")
    yield ws
    server.shutdown()
    server.server_close()


def test_the_control_port_is_asked_with_no_token_a_wrong_one_or_this_start_s(workspace, capsys) -> None:
    assert state.port(workspace, 401, "none", "GET", "/status")
    assert state.port(workspace, 401, "wrong", "GET", "/status")
    assert state.port(workspace, 200, "right", "GET", "/status")
    assert not state.port(workspace, 200, "none", "GET", "/status")
    sent = [auth for _, _, auth in _FakeControlPort.seen]
    assert sent == ["", f"Bearer {state.WRONG_TOKEN}", "Bearer this-start-s-token", ""]
    assert "this-start-s-token" not in capsys.readouterr().out  # the token is sent, never printed


def test_a_tool_s_call_is_named_without_json_to_quote(workspace) -> None:
    assert state.port(workspace, 403, "right", "POST", "/invoke", "tool:setup_link")
    assert _FakeControlPort.seen[-1] == ("POST", "/invoke", json.dumps({"tool": "setup_link", "params": {}}))


def test_each_read_looks_for_the_installed_service_s_data_first(monkeypatch, tmp_path, capsys) -> None:
    # The core's data is in the Hiro home, under its own account: state.py finds it as the `hiro` command does
    from hirocli.domain import workspace as ws_module

    looked = []
    monkeypatch.setattr(ws_module, "find_the_service", lambda: looked.append(True))
    monkeypatch.setattr(state, "data_dir", lambda: tmp_path)
    assert state.main(["data-dir"]) == 0
    assert looked == [True]
    assert str(tmp_path) in capsys.readouterr().out


def test_ready_waits_for_the_port_and_gives_up_at_its_limit(workspace, tmp_path) -> None:
    assert state.ready(workspace, 5, every_s=0.1)
    started = tmp_path / "starting"
    started.mkdir()  # a core that never wrote its config: not ready, said in words
    assert not state.ready(started, 0.3, every_s=0.1)


def _prefs(ws, ai: dict) -> None:
    # The core writes its settings with a BOM on Windows
    (ws / "preferences.json").write_text(json.dumps({"version": 4, "ai": ai}), encoding="utf-8-sig")


def test_ai_uses_are_kept_only_when_each_points_at_the_profile(workspace, capsys) -> None:
    _prefs(workspace, {"profiles": {"hiro-chat": {}, "hiro-vision": {}},
                       "uses": {"lab:one": "hiro-chat", "lab:two": "hiro-chat", "lab:none": None}})
    assert state.profile(workspace) == "hiro-chat"
    assert state.uses(workspace, "hiro-chat", ["lab:one", "lab:two"])
    assert not state.uses(workspace, "hiro-chat", ["lab:one", "lab:three"])
    assert not state.uses(workspace, "hiro-vision", ["lab:one"])
    assert state.uses(workspace, None, ["lab:none"])
    assert "lab:three: not kept" in capsys.readouterr().out


def test_an_install_with_no_ai_profile_names_none(workspace) -> None:
    _prefs(workspace, {"uses": {}})
    assert state.profile(workspace) == ""


def test_the_databases_journal_is_read_from_their_headers(tmp_path) -> None:
    import sqlite3

    db = tmp_path / "db"
    db.mkdir()
    for name in state.DATABASES:
        con = sqlite3.connect(db / name)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("CREATE TABLE t (x)")
        con.commit()
        con.close()
    assert state.wal(tmp_path, knowledge=True)
    con = sqlite3.connect(db / "knowledge.db")
    con.execute("PRAGMA journal_mode=DELETE")
    con.close()
    assert state.journal(db / "knowledge.db") == "rollback"
    assert not state.wal(tmp_path, knowledge=True)
    assert not state.wal(tmp_path, knowledge=False)  # one there is in WAL, shown or not
    (db / "knowledge.db").unlink()
    assert state.wal(tmp_path, knowledge=False)  # knowledge hidden, the default: its database is never made
    assert not state.wal(tmp_path, knowledge=True)
    (db / "data.db").write_bytes(b"not sqlite at all, but long enough")
    assert state.journal(db / "data.db") == "not a database"


def _acl(*entries: tuple[int, int, int]) -> bytes:
    return struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *e) for e in entries)


def test_an_acl_gives_the_core_rwx_only_with_a_mask_that_lets_it() -> None:
    owner, group, other, mask = (0x01, 7, 0xFFFFFFFF), (0x04, 7, 0xFFFFFFFF), (0x20, 0, 0xFFFFFFFF), 0x10
    core = 1000
    assert state.acl_gives(_acl(owner, (state.ACL_USER, 7, core), group, (mask, 7, 0xFFFFFFFF), other), core)
    assert not state.acl_gives(_acl(owner, (state.ACL_USER, 7, core), group, (mask, 5, 0xFFFFFFFF), other), core)
    assert not state.acl_gives(_acl(owner, (state.ACL_USER, 5, core), group, (mask, 7, 0xFFFFFFFF), other), core)
    assert not state.acl_gives(_acl(owner, (state.ACL_USER, 7, 1001), group, (mask, 7, 0xFFFFFFFF), other), core)


# --- https, as a device set up for it asks (install/https.py) --------------------------------------------------------


class _FakeSite(BaseHTTPRequestHandler):
    """A house name by http, with the file a device downloads, and by https."""

    certificate: ClassVar[bytes | None] = None
    https_off: ClassVar[bool] = False

    def do_GET(self) -> None:  # noqa: N802 (http.server's name)
        status, body, headers = 200, b"the page", {}
        if self.path == https.DEVICE_FILE:
            status, body = (200, self.certificate) if self.certificate else (404, b"{}")
        elif self.server.server_address[1] == https.HTTPS_PORT and self.https_off:
            status, body, headers = 307, b"", {"Location": f"http://{self.headers['Host']}{self.path}"}
        self.send_response(status)
        for name, value in {"Content-Length": str(len(body)), **headers}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args) -> None:
        return


@pytest.fixture
def house(monkeypatch, tmp_path):
    """lab-core.local at http and https on this computer, with a certificate the core's own maker signed."""
    import ssl

    from hirocli.domain.https_certificates import HttpsCertificates

    made = HttpsCertificates(tmp_path / "ws")
    made.make("lab-core.local")
    pair = made.for_names(["lab-core.local"])[0]
    shown = tmp_path / "shown.pem"
    shown.write_text(pair.certificate + pair.key, encoding="ascii")
    monkeypatch.setattr(_FakeSite, "certificate", made.device_file())
    monkeypatch.setattr(_FakeSite, "https_off", False)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(shown)
    plain, secure = (ThreadingHTTPServer(("127.0.0.1", 0), _FakeSite) for _ in range(2))
    secure.socket = context.wrap_socket(secure.socket, server_side=True)
    for server in (plain, secure):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(https, "HTTP_PORT", plain.server_address[1])
    monkeypatch.setattr(https, "HTTPS_PORT", secure.server_address[1])
    yield _FakeSite
    for server in (plain, secure):
        server.shutdown()
        server.server_close()


def test_https_is_checked_with_hiro_s_certificate_alone(house, tmp_path, monkeypatch, capsys) -> None:
    from hirocli.domain.https_certificates import HttpsCertificates

    assert https.main(["lab-core", "serves"]) == 0
    assert https.main(["lab-core", "closed"]) == 1  # it still answers
    assert https.main(["other-core", "serves"]) == 1  # its certificate is for another name
    other = HttpsCertificates(tmp_path / "other")
    other.make("lab-core.local")
    monkeypatch.setattr(house, "certificate", other.device_file())
    assert https.main(["lab-core", "serves"]) == 1  # another Hiro's certificate: not trusted
    assert "CERTIFICATE_VERIFY_FAILED" in capsys.readouterr().out


def test_an_https_link_goes_on_to_http_only_while_it_is_off(house, tmp_path, monkeypatch) -> None:
    kept = str(tmp_path / "kept.crt")
    assert https.main(["lab-core", "file", kept]) == 0
    assert https.main(["lab-core", "goes-on", kept]) == 1
    monkeypatch.setattr(house, "https_off", True)
    assert https.main(["lab-core", "serves"]) == 1
    monkeypatch.setattr(house, "certificate", None)  # off, the core gives no file
    assert https.main(["lab-core", "goes-on", kept]) == 0


def test_the_certificate_a_device_took_is_compared_with_todays(house, tmp_path, monkeypatch) -> None:
    kept = tmp_path / "kept.crt"
    assert https.main(["lab-core", "file", str(kept)]) == 0
    assert https.main(["lab-core", "same", str(kept)]) == 0
    monkeypatch.setattr(house, "certificate", b"another")
    assert https.main(["lab-core", "same", str(kept)]) == 1


def test_https_removed_is_a_closed_port_and_no_file(house, monkeypatch) -> None:
    import socket

    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    monkeypatch.setattr(https, "HTTPS_PORT", port)
    assert https.main(["lab-core", "closed"]) == 1  # there is still a file to download
    monkeypatch.setattr(house, "certificate", None)
    assert https.main(["lab-core", "closed"]) == 0
    assert https.main(["lab-core", "serves"]) == 1
    assert https.main(["lab-core", "what"]) == 2
