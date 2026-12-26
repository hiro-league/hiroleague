"""The skills the PC's helper hands CodeHiro (skills.py)."""

import http.server
import json
import threading

import pytest

import skills


def make(folder, text="---\nname: lab\ndescription: >\n  Run the lab\n  on request.\n---\n# Lab\n", **others):
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(text, encoding="utf-8")
    for name, body in others.items():
        (folder / f"{name}.md").write_text(body, encoding="utf-8")
    return folder


def test_a_skills_fields_and_its_text():
    text = '---\nname: lab\ndescription: >\n  Run the lab\n  on request.\n---\n# Lab\n'
    assert skills.front_matter(text) == ({"name": "lab", "description": "Run the lab on request."}, "# Lab\n")
    assert skills.front_matter("# No fields\n") == ({}, "# No fields\n")


def test_his_own_and_each_projects_skills_with_their_documents(tmp_path):
    claude, env0 = tmp_path / "claude", tmp_path / "env0"
    mine = make(claude / "skills" / "lab", more="# More\n")
    (mine / "run.py").write_text("print()", encoding="utf-8")  # a script never goes
    make(env0 / "designhiro" / ".claude" / "skills" / "models", "# No fields\n")
    make(claude / "skills" / "synced" / "of-claude")  # a folder deeper: Claude's own
    own, project = skills.read(claude, env0)
    assert (own["name"], own["description"], own["group"], own["where"]) == ("lab", "Run the lab on request.", "Yours", "")
    assert own["documents"] == [{"name": "SKILL.md", "text": "# Lab\n"}, {"name": "more.md", "text": "# More\n"}]
    assert (project["name"], project["group"], project["where"]) == ("models", "In a project", "designhiro")


def test_a_skill_linked_from_a_project_is_listed_once_with_its_project(tmp_path):
    claude, env0 = tmp_path / "claude", tmp_path / "env0"
    real = make(env0 / "designhiro" / ".claude" / "skills" / "models")
    (claude / "skills").mkdir(parents=True)
    try:
        (claude / "skills" / "models").symlink_to(real, target_is_directory=True)
    except OSError:
        pytest.skip("this Windows user can't make a link")
    [one] = skills.read(claude, env0)
    assert (one["group"], one["where"], one["path"]) == ("Yours", "designhiro", str(real.resolve()))


def test_a_skill_that_cant_be_read_is_left_out_and_said(tmp_path):
    make(tmp_path / "claude" / "skills" / "good")
    bad = make(tmp_path / "claude" / "skills" / "bad")
    (bad / "SKILL.md").write_bytes(b"\xff\xfe\xff")
    said = []
    assert [s["name"] for s in skills.read(tmp_path / "claude", tmp_path / "env0", said.append)] == ["lab"]
    assert len(said) == 1 and "bad left out" in said[0]


def test_they_go_whole_with_the_work_key(monkeypatch):
    got = []

    class CodeHiro(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            got.append((self.path, self.headers["X-Work-Key"], json.loads(body)))
            self.send_response(200 if len(got) == 1 else 404)
            self.end_headers()

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), CodeHiro)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(skills, "URL", f"http://127.0.0.1:{server.server_port}/api/work/skills")
        skills.send([{"id": "a"}], "k")
        assert got == [("/api/work/skills", "k", {"skills": [{"id": "a"}]})]
        with pytest.raises(OSError):  # a CodeHiro too old to take them
            skills.send([], "k")
    finally:
        server.shutdown()
        server.server_close()
