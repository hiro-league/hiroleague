"""A local model server that doesn't answer: normal when nobody set it up, a problem when the person did.

The admin's Providers page checks LM Studio and Ollama on every visit, so a machine with neither installed must add
nothing to `hiro logs problems`; a server the person gave an address of their own that stops answering still warns.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from hiro_commons import log as core_log

from hirocli.domain.credential_store import CredentialStore
from hirocli.domain.discovered_models import LocalServerError
from hirocli.tools import ai as ai_tools
from hirocli.tools.ai import LocalServerCheckTool


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(ai_tools, "_workspace", lambda workspace: ("w", tmp_path))
    # The area's own level: a test before this one (same worker) can leave the core's level at INFO, which would drop
    # the DEBUG line before caplog sees it.
    monkeypatch.setitem(core_log._MODULE_OVERRIDES, "TOOL.AI", logging.DEBUG)

    def _unreached(provider_id: str, base_url: str) -> list:
        raise LocalServerError(f"{base_url} didn't answer")

    # Injects the failure: a real local server on the default port would make the test depend on the machine.
    monkeypatch.setattr(ai_tools, "probe_local_models", _unreached)
    return tmp_path


def _lines(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if "Local server not" in r.getMessage()]


@pytest.mark.parametrize("pid", ["ollama", "lm_studio"])
def test_a_server_nobody_set_up_is_down_without_a_warning(
    workspace: Path, caplog: pytest.LogCaptureFixture, pid: str
) -> None:
    caplog.set_level(logging.DEBUG)
    result = LocalServerCheckTool().execute(provider_id=pid)

    assert (result.state, result.online, result.configured) == ("down", False, False)
    [line] = _lines(caplog)
    assert line.levelno == logging.DEBUG
    assert "not set up" in line.getMessage()


def test_a_server_the_person_set_up_that_stops_answering_warns(
    workspace: Path, caplog: pytest.LogCaptureFixture
) -> None:
    CredentialStore(workspace, "w").set_local_endpoint("lm_studio", "http://192.168.1.90:1234")
    caplog.set_level(logging.DEBUG)
    result = LocalServerCheckTool().execute(provider_id="lm_studio")

    assert (result.state, result.configured) == ("down", True)
    [line] = _lines(caplog)
    assert line.levelno == logging.WARNING
    assert "lm_studio · offline" in line.getMessage()


def test_a_page_that_watches_shares_the_last_answer_and_a_check_always_asks(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    CredentialStore(workspace, "w").set_local_endpoint("ollama", "http://192.168.1.90:11434")
    asked: list[str] = []
    up = False

    def probe(provider_id: str, base_url: str) -> list:
        asked.append(base_url)
        if not up:
            raise LocalServerError("off")
        return []

    monkeypatch.setattr(ai_tools, "probe_local_models", probe)
    check = LocalServerCheckTool().execute
    first = check(provider_id="ollama", fresh=False)
    again = check(provider_id="ollama", fresh=False)
    assert len(asked) == 1 and (again.state, again.error, again.checked_at) == ("down", "off", first.checked_at)
    up = True
    assert check(provider_id="ollama").state == "up" and len(asked) == 2
    assert check(provider_id="ollama", fresh=False).state == "up" and len(asked) == 2
    # Another address is another server: the old one's answer isn't its
    CredentialStore(workspace, "w").set_local_endpoint("ollama", "http://192.168.1.91:11434")
    check(provider_id="ollama", fresh=False)
    assert asked[-1].endswith("91:11434")
    monkeypatch.setattr(ai_tools, "ANSWER_KEPT_S", 0.0)
    check(provider_id="ollama", fresh=False)
    assert len(asked) == 4


def test_a_server_that_stays_off_warns_once(workspace: Path, caplog: pytest.LogCaptureFixture) -> None:
    CredentialStore(workspace, "w").set_local_endpoint("lm_studio", "http://192.168.1.90:1234")
    caplog.set_level(logging.DEBUG)
    for _ in range(3):
        LocalServerCheckTool().execute(provider_id="lm_studio")
    assert [r.levelno for r in caplog.records if "Local server" in r.getMessage()] == [
        logging.WARNING, logging.DEBUG, logging.DEBUG]
