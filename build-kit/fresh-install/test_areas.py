"""The areas' helpers, which run inside a throwaway machine: the stand-in for Ollama (ai_server.py, asked by the core's
own code), the household read before and after an upgrade (household.py), the browser's walk called step by step
(browser.py: its calls and what it prints; the walk itself runs only in a machine, where Playwright is), what the
install area reads of an install (install/state.py) and https asked as a device asks it (install/https.py, against the
core's own certificates). On this computer only: the core's control port is a fake on 127.0.0.1."""

from __future__ import annotations

import importlib.util
import json
import struct
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

AREAS = Path(__file__).resolve().parent / "areas"


def _load(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # a dataclass reads its own module (browser.py's Seen)
    spec.loader.exec_module(module)
    return module


ai_server = _load(AREAS / "onboarding" / "ai_server.py")
household = _load(AREAS / "upgrade" / "household.py")
browser = _load(AREAS / "e2e" / "browser.py")  # Playwright is imported only by a walk: none here
https = _load(AREAS / "install" / "https.py")
state = _load(AREAS / "install" / "state.py")  # the core is imported only to find its workspace: none here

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
    assert browser.parse(["hirofresh-mac15", "owner", "Owner"]) == ("hirofresh-mac15", "owner", "Owner")
    assert browser.parse(["hirofresh-mac15", "ai"]) == ("hirofresh-mac15", "ai", "")
    for wrong in (["core"], ["core", "nowhere"], ["core", "owner"], ["core", "nobody", "extra"], ["core", "sign-in"], ["core", "opens", "extra"],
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


@pytest.mark.parametrize("step", ["ai", "providers"])
def test_a_step_after_the_sign_in_needs_its_session(step, monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setenv("E2E_STATE", str(tmp_path / "session.json"))
    assert browser.main(["hirofresh", step]) == 1
    assert "the sign-in step comes first" in capsys.readouterr().out


def test_every_step_of_the_walk_can_be_called() -> None:
    assert set(browser.WALK) == set(browser.STEPS)
    assert set(browser.NEEDS_ARG) | set(browser.NO_SESSION) | set(browser.SIGNS_IN) <= set(browser.STEPS)


# The stand-in for Ollama (areas/onboarding/ai_server.py), asked by what asks it in the core


@pytest.fixture
def ollama():
    server = ThreadingHTTPServer(("127.0.0.1", 0), ai_server.Ollama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_the_core_finds_the_stand_in_s_models_the_catalog_recommends(ollama) -> None:
    from hirocli.domain.discovered_models import probe_local_models
    from hirocli.domain.model_catalog import get_model_catalog

    picks = get_model_catalog().suggested_defaults("ollama")
    assert picks["chat"] == f"ollama:{ai_server.CHAT_MODEL}"
    assert f"{picks['embedding']}:latest" == f"ollama:{ai_server.MEMORY_MODEL}"
    assert [m.id for m in probe_local_models("ollama", ollama)] == [picks["chat"]]  # chat models only


def test_a_chat_gets_its_line_and_a_form_the_least_that_fits_it(ollama, capsys) -> None:
    from langchain_ollama import ChatOllama
    from pydantic import BaseModel

    class Found(BaseModel):
        why: str
        sure: bool
        parts: list[str]
        day: str | None
        left: int = 3

    model = ChatOllama(model=ai_server.CHAT_MODEL, base_url=ollama)
    assert model.invoke("the person's words").content == ai_server.REPLY
    assert "".join(str(c.content) for c in model.stream("Hi")) == ai_server.REPLY
    assert model.with_structured_output(Found).invoke("Hi") == Found(why="", sure=False, parts=[], day=None)
    said = capsys.readouterr().out
    assert "POST /api/chat gemma4:e4b in a form" in said and "the person's words" not in said


def test_the_least_that_fits_a_schema_follows_its_references_and_choices() -> None:
    schema = {"$defs": {"Kind": {"enum": ["plain", "other"]}, "Item": {"type": "object", "required": ["kind"],
                                                                      "properties": {"kind": {"$ref": "#/$defs/Kind"}}}},
              "type": "object", "required": ["items", "best", "n"],
              "properties": {"items": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/Item"}},
                             "best": {"anyOf": [{"$ref": "#/$defs/Item"}, {"type": "string"}]},
                             "n": {"type": "integer", "minimum": 1}, "left_out": {"type": "string"}}}
    assert ai_server.least(schema) == {"items": [{"kind": "plain"}], "best": {"kind": "plain"}, "n": 1}


def test_memory_gets_a_vector_for_each_text(ollama) -> None:
    from langchain_ollama import OllamaEmbeddings

    found = OllamaEmbeddings(model="nomic-embed-text", base_url=ollama).embed_documents(["one", "two"])
    assert [len(v) for v in found] == [768, 768]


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
