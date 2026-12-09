"""A chat turn's story when the owner keeps no conversation text in the logs (Hiro Row 1 - Ground B, phase 4): its
lines name the message and hold no words, and the Stories list and a story's page title it with the message's words,
read from the chat; a message deleted since keeps the stored title."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from hirocli.domain.tests.test_chat_words import say
from hirocli.tools import logs

TURN = {"story.kind": "conversation", "story.name": "core.chat_turn", "story.label": "Chat turn"}


def _line(body: str, story_id: str, ago: float, **attributes) -> dict:
    at = datetime.now(timezone.utc) - timedelta(seconds=ago)
    return {"Timestamp": at.isoformat().replace("+00:00", "Z"), "SeverityText": "INFO", "SeverityNumber": 9,
            "Body": body, "InstrumentationScope": "AGENT", "TraceId": story_id, "SpanId": "a" * 16,
            "Attributes": attributes, "Resource": {"service.name": "core"}}


def _turn(story_id: str, message: str, ago: float, title: str = "Michel · text") -> list[dict]:
    """A turn's first line and its named step's end, as story.named writes them without the words."""
    fields = {**TURN, "story.title": title, "story.message": message}
    return [_line(f"Chat turn: {title}", story_id, ago, **fields),
            _line("agent.run took 900 ms", story_id, ago - 1, step="agent.run", elapsed_ms=900, outcome="ok",
                  **fields)]


@pytest.fixture
def workspace(tmp_path: Path):
    folder = tmp_path / "logs"
    folder.mkdir()
    with (
        patch.object(logs, "_resolve_log_dir", return_value=folder),
        patch.object(logs, "_resolve_gateway_log_dir", return_value=None),
        patch.object(logs, "_resolve_gateway_instance_path", return_value=None),
        patch.object(logs, "_workspace_path", return_value=tmp_path),
    ):
        yield tmp_path


def _server_file(workspace: Path, lines: list[dict]) -> None:
    path = workspace / "logs" / f"server-{logs._today().isoformat()}.jsonl"
    path.write_text("".join(json.dumps(x, separators=(",", ":")) + "\n" for x in lines), encoding="utf-8")


def test_the_stories_list_titles_a_turn_with_its_messages_words_from_the_chat(workspace: Path) -> None:
    long = "Is the garage closed? " + "and the porch light " * 10
    say(workspace, "m1", long)
    say(workspace, "m2", "Good night")
    _server_file(workspace, _turn("1" * 32, "m1", 30) + _turn("2" * 32, "m2", 20, title="Maro · voice")
                 + _turn("3" * 32, "m3-deleted", 10))
    with patch.object(logs, "_titles_from_chat", wraps=logs._titles_from_chat) as filled:
        got = logs.LogStoriesTool().execute(since="1h")
    assert filled.call_count == 1  # one batch for the whole list
    titles = {s["story_id"][0]: s["title"] for s in got.stories}
    assert titles == {
        "1": f'Michel: "{" ".join(long.split())[:80]}"',
        "2": 'Maro: "Good night"',
        "3": "Michel · text",  # its message deleted since: the stored title stays
    }
    assert all("message" not in s for s in got.stories)


def test_a_storys_page_titles_it_from_the_chat(workspace: Path) -> None:
    say(workspace, "m1", "Is the garage closed?")
    _server_file(workspace, _turn("1" * 32, "m1", 30))
    story = logs.LogStoryTool().execute(story_id="1" * 32)
    assert story.kind == "conversation" and story.title == 'Michel: "Is the garage closed?"'


def test_a_story_with_its_words_in_the_title_reads_no_chat(workspace: Path) -> None:
    fields = {**TURN, "story.title": 'Michel: "hello"'}
    _server_file(workspace, [_line('Chat turn: Michel: "hello"', "4" * 32, 10, **fields)])
    with patch.object(logs, "_workspace_path", side_effect=AssertionError("the chat was read")):
        got = logs.LogStoriesTool().execute(since="1h")
    assert [s["title"] for s in got.stories] == ['Michel: "hello"']
