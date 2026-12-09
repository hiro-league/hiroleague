"""A command that reads a file the person names reads it here, and hands what it holds to the running core, the
workspace's one writer: a character's photo, HomeHiro's AI profiles and its usage rows."""

from __future__ import annotations

import base64
import json
import sqlite3
from pathlib import Path

import pytest
import typer
from rich.console import Console
from typer.testing import CliRunner

from hiro_commons.constants.storage import DEFAULT_CHARACTER_ID
from hirocli.commands import ai as ai_cmd
from hirocli.commands import character as character_cmd
from hirocli.domain.character import character_dir, seed_default_characters
from hirocli.domain.credential_store import CredentialStore
from hirocli.tools import ai as ai_tools
from hirocli.tools import character as character_tools
from hirocli.tools.character import CharacterUploadPhotoResult, CharacterUploadPhotoTool


def _group(register) -> typer.Typer:
    group = typer.Typer()
    register(group, Console())
    return group


def _as_the_port(params: dict) -> dict:
    return json.loads(json.dumps(params))  # what crosses the control port


def test_upload_photo_sends_the_bytes_to_the_core(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: dict = {}

    def run_tool(tool, **params):
        sent.update(_as_the_port(params), tool=tool.name)
        return CharacterUploadPhotoResult(character_id="hiro", photo_filename="photo.jpg")

    monkeypatch.setattr(character_cmd, "run_tool", run_tool)
    photo = tmp_path / "me.jpg"
    photo.write_bytes(b"\xff\xd8 a jpeg")
    out = CliRunner().invoke(_group(character_cmd.register), ["upload-photo", "hiro", str(photo)])
    assert out.exit_code == 0, out.output
    assert sent["tool"] == "character_upload_photo" and "photo_path" not in sent
    assert base64.b64decode(sent["photo_base64"]) == b"\xff\xd8 a jpeg" and sent["photo_suffix"] == ".jpg"


def test_the_cores_tool_writes_the_photo_from_its_bytes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(character_tools, "_resolve_path", lambda _ws: tmp_path)
    seed_default_characters(tmp_path)
    data = base64.b64encode(b"\xff\xd8 a jpeg").decode("ascii")
    done = CharacterUploadPhotoTool().execute(DEFAULT_CHARACTER_ID, photo_base64=data, photo_suffix=".JPG")
    assert done.photo_filename == "photo.jpg"
    assert (character_dir(tmp_path, DEFAULT_CHARACTER_ID) / "photo.jpg").read_bytes() == b"\xff\xd8 a jpeg"
    with pytest.raises(ValueError, match="isn't base64"):
        CharacterUploadPhotoTool().execute(DEFAULT_CHARACTER_ID, photo_base64="not base64!")


def _homehiro_db(tmp_path: Path) -> Path:
    db = tmp_path / "homehiro.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE llmprofile (id TEXT, name TEXT, provider TEXT, model TEXT, fallback_id TEXT)")
        conn.execute("CREATE TABLE llmserver (id TEXT, name TEXT, kind TEXT, address TEXT)")
        conn.execute("INSERT INTO llmserver VALUES ('s1', 'Desk', 'ollama', 'http://10.0.0.5:11434/')")
    return db


def test_import_homehiro_reads_the_file_here_and_the_core_writes_the_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setattr(ai_tools, "_workspace", lambda _ws: ("ws-1", ws))
    sent: dict = {}

    def run_tool(tool, **params):  # the core's side: its tool, run with what crossed the port
        sent.update(_as_the_port(params))
        return tool.execute(**sent)

    monkeypatch.setattr(ai_cmd, "run_tool", run_tool)
    out = CliRunner().invoke(_ai_group(), ["import-homehiro", str(_homehiro_db(tmp_path))])
    assert out.exit_code == 0, out.output
    assert "db_path" not in sent and sent["plan"]["servers"] == {"ollama": "http://10.0.0.5:11434"}
    assert CredentialStore(ws, "ws-1").get("ollama").base_url == "http://10.0.0.5:11434"


def _ai_group() -> typer.Typer:
    group = typer.Typer()
    ai_cmd.register(group, typer.Typer(), Console())
    return group
