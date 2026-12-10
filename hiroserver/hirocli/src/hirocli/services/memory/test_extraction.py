"""Memory extraction's AI call (Hiro Row 1 - Mind B): what it is told, and what a call that can't be made says.

- It is given the person, the day, the two notes as they stand with their ids and who spoke of each thing, and the
  new exchanges, dated.
- A job with no model to run now, or at its AI limit, waits: its error says so, and no failure is counted.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from hirocli.domain.person_memory import OUTCOME_NOT_KNOWN, Fact, Group, Item
from hirocli.domain.skill_records import Entry
from hirocli.services.ai_ask import structured
from hirocli.services.memory import extraction
from hirocli.services.memory.extraction import ExtractionError, Said


def test_it_is_told_who_the_day_the_notes_with_their_ids_and_the_new_exchanges() -> None:
    today = datetime(2026, 12, 9, 21, 40).astimezone()
    text = extraction.context_text(
        person="Michel", character="Hiro", today=today,
        groups=[Group(id=1, name="Work", facts=[Fact(id=12, fact="his own software projects", said_on="2026-12-01",
                                                     last_spoken_of="2026-12-05", person_days=3,
                                                     hiro_first="2026-12-05", hiro_last="2026-12-05", hiro_days=1)])],
        items=[Item(id=7, kind="coming", what="blood test results", weight="major", own_date="2026-12-08",
                    matters_until="2026-12-12", state=OUTCOME_NOT_KNOWN),
               Item(id=8, kind="going_on", what="painting the kitchen", matters_until="2026-12-20")],
        said=[Said("Michel", today, "The results came back fine"), Said("Hiro", today, "Good news!")],
        asks=[Entry(id=3, user_id=1, character_id="hiro", skill="about_you", what="his age",
                    started_at=today.isoformat(), ended="", ended_at="")])
    assert text.splitlines() == [
        "The person: Michel",
        "The character: Hiro",
        "Today: Wednesday 2026-12-09 (the house's date)",
        "",
        "ABOUT Michel (each fact with its id):",
        "Work",
        "- [12] his own software projects (Michel: 3 days, last Dec 5 · Hiro: 1 day (Dec 5))",
        "",
        "ON THEIR MIND (each item with its id):",
        "- [7] coming · major · its own day 2026-12-08 · matters until 2026-12-12 · outcome not known: "
        "blood test results",
        "- [8] going_on · normal · matters until 2026-12-20: painting the kitchen",
        "",
        "QUESTIONS ASKED (what Hiro asked Michel about themselves, still waiting; each with its id):",
        "- [3] his age (asked 2026-12-09)",
        "",
        "THE NEW EXCHANGES:",
        "[Wed 2026-12-09 21:40] Michel: The results came back fine",
        "[Wed 2026-12-09 21:40] Hiro: Good news!",
    ]


def test_with_nothing_known_yet_it_is_told_so() -> None:
    text = extraction.context_text(person="Michel", character="Hiro", today=datetime(2026, 12, 9).astimezone(),
                                   groups=[], items=[], said=[])
    assert "ABOUT Michel: nothing yet" in text and "ON THEIR MIND: nothing now" in text


@pytest.mark.parametrize(("why", "limit"), [
    (structured.NO_AI, False), (structured.NO_PROFILE, False), (structured.CANT_BUILD, False),
    (structured.LIMIT, True),
])
def test_a_job_with_no_model_to_run_now_waits(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, why: str,
                                              limit: bool) -> None:
    def no_model(*_args: object, **_kw: object) -> object:
        raise structured.NoJobModel(why, "Hiro's chat: $2.00 of $2.00 today")

    monkeypatch.setattr(structured, "job_model", no_model)
    with pytest.raises(ExtractionError) as error:
        extraction._model(tmp_path)
    assert error.value.waits and error.value.limit is limit and error.value.words.startswith("Memory extraction")
