"""Asking the core through its restarts (asking.py, Ground B phase 12), against a fake core that was welcomed before:
an ask that waits is asked again by itself while the core stops or is away, within its own time; one that doesn't wait
hears Busy at once; one cut while it ran is an error worded so, never asked again; an app the core never answered
hears not connected."""

import asyncio

import pytest
from hiro_channel_sdk import ExtensionRequestError

from hiro_extension_kit import asking, testing, voices
from hiro_extension_kit.errors import Busy, Unavailable
from hiro_extension_kit.llm import LLMError, core_ai, profiles

SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}}
STOPPING = ExtensionRequestError("busy", "HiroLeague is restarting: ask again shortly.")


@pytest.fixture
def core(monkeypatch):
    fake = testing.FakeCore()
    fake.answered = True
    fake.answers["ai.ask"] = testing.ai_answer()
    for module in (profiles, core_ai):
        monkeypatch.setattr(module, "link", testing.FakeLink(fake))
    monkeypatch.setattr(asking, "AGAIN_EVERY_S", 0.01)
    return fake


def _then(*answers):
    """Each ask answers the next of ``answers`` (an exception is raised), the last one again after that."""
    left = list(answers)

    def answer(_params):
        value = left.pop(0) if len(left) > 1 else left[0]
        if isinstance(value, Exception):
            raise value
        return value

    return answer


def test_an_ask_that_waits_is_asked_again_while_the_core_stops(core):
    core.answers["ai.ask"] = _then(STOPPING, STOPPING, testing.ai_answer())
    a = asyncio.run(profiles.ask(None, "ask", "Who?", [], SCHEMA))
    assert a.text and [m for m, _ in core.asked].count("ai.ask") == 3


def test_an_ask_that_waits_is_asked_again_once_the_link_is_back(core):
    core.answers["ai.ask"] = _then(ExtensionRequestError("not_connected", "connection closed"), testing.ai_answer())
    assert asyncio.run(profiles.ask(None, "ask", "Who?", [], SCHEMA)).text


def test_an_ask_waits_while_the_link_is_down_then_goes(core):
    core.connected = False

    async def back_soon():
        await asyncio.sleep(0.05)
        core.connected = True

    async def scenario():
        asyncio.get_running_loop().create_task(back_soon())
        return await profiles.ask(None, "ask", "Who?", [], SCHEMA)

    assert asyncio.run(scenario()).text


def test_an_ask_that_doesnt_wait_is_busy_at_once(core):
    core.answers["ai.ask"] = STOPPING
    with pytest.raises(Busy, match="restarting"):
        asyncio.run(profiles.ask(None, "ask", "Who?", [], SCHEMA, line="codehiro"))
    core.connected = False
    with pytest.raises(Busy, match="restarting"):
        asyncio.run(profiles.ask(None, "ask", "Who?", [], SCHEMA, line="codehiro"))


def test_an_ask_cut_while_it_ran_is_an_error_and_is_not_asked_again(core):
    core.answers["ai.ask"] = ExtensionRequestError("not_connected", "connection closed", sent=True)
    with pytest.raises(LLMError, match="Not answered: HiroLeague stopped while it answered"):
        asyncio.run(profiles.ask(None, "ask", "Who?", [], SCHEMA))
    assert [m for m, _ in core.asked].count("ai.ask") == 1


def test_past_its_own_time_an_ask_that_waits_is_busy(core):
    core.answers["ai.ask"] = STOPPING
    with pytest.raises(Busy, match="restarting"):
        asyncio.run(profiles.ask(None, "ask", "Who?", [], SCHEMA, timeout=0.01))


def test_an_app_the_core_never_answered_hears_not_connected(core):
    core.answered, core.connected = False, False
    with pytest.raises(Unavailable, match="isn't connected to HiroLeague"):
        asyncio.run(profiles.ask(None, "ask", "Who?", [], SCHEMA))
    assert core.asked == []


def test_the_core_hears_what_an_ask_is_about(core):
    asyncio.run(profiles.ask(None, "ask", "Who?", [], SCHEMA, about="commit 3f2a1c"))
    assert core.asked[-1][1]["about"] == "commit 3f2a1c"


def test_a_voice_past_its_time_while_the_core_stops_is_busy(monkeypatch, core):
    monkeypatch.setattr(voices, "link", testing.FakeLink(core))
    monkeypatch.setattr(voices, "SPEAK_TIMEOUT", 0.05)
    core.answers["voice.speak"] = STOPPING
    with pytest.raises(Busy, match="Not said"):
        asyncio.run(voices.speak(None, "Dinner is ready"))
