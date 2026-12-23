"""Memory extraction's AI call (Hiro Row 1 - Mind B): what it is told, and what a call that can't be made says.

- It is given the person, the day, the two notes as they stand with their ids and who spoke of each thing (an item
  that is over marked so, with the day it ended), and the new exchanges, dated.
- A job with no model to run now, or at its AI limit, waits: its error says so, and no failure is counted.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from hirocli.domain.person_memory import CLOSED, OUTCOME_NOT_KNOWN, Fact, Group, Item
from hirocli.domain.skill_records import Entry
from hirocli.domain.skill_uses import LEFT, QUIET, SkillUse
from hirocli.services.ai_ask import structured
from hirocli.services.memory import extraction
from hirocli.services.memory.extraction import ExtractionError, Said
from hirocli.services.skills.registry import Skill


def _use(use_id: int, skill: str, began: datetime, *, how: str = "", ended: datetime | None = None) -> SkillUse:
    return SkillUse(id=use_id, user_id=1, character_id="hiro", skill=skill, channel_id=1, read_at="m", by_hiro=False,
                    began=began.isoformat(), how=how, ended=ended.isoformat() if ended else "")


def test_it_is_told_who_the_day_the_notes_with_their_ids_and_the_new_exchanges() -> None:
    today = datetime(2026, 12, 9, 21, 40).astimezone()
    text = extraction.context_text(
        person="Michel", character="Hiro", today=today,
        groups=[Group(id=1, name="Work", facts=[Fact(id=12, fact="his own software projects", said_on="2026-12-01",
                                                     last_spoken_of="2026-12-05", person_days=3,
                                                     hiro_first="2026-12-05", hiro_last="2026-12-05", hiro_days=1)]),
                Group(id=2, name="Films", skill="media", facts=[Fact(id=13, fact="loved Severance")])],
        items=[Item(id=7, kind="coming", what="blood test results", weight="major", own_date="2026-12-08",
                    matters_until="2026-12-12", state=OUTCOME_NOT_KNOWN),
               Item(id=8, kind="going_on", what="painting the kitchen", matters_until="2026-12-20"),
               Item(id=5, kind="coming", what="the trip to Luxor", own_date="2026-12-04", matters_until="2026-12-12",
                    state=CLOSED, ended_on="2026-12-05")],
        said=[Said("Michel", today, "The results came back fine"), Said("Hiro", today, "Good news!")],
        asks=[Entry(id=3, user_id=1, character_id="hiro", skill="about_you", what="his age",
                    started_at=today.isoformat(), ended="", ended_at="")],
        uses=[_use(4, "about_you", today), _use(5, "media", today, how=QUIET, ended=today),
              _use(6, "media", today, how=LEFT, ended=today)],
        skills=[Skill("about_you", "About you", "when", "text", keep="lasting facts"),
                Skill("media", "Media", "when", "text", keep="what they watched"),
                Skill("jokes", "Jokes", "when", "text")])
    assert text.splitlines() == [
        "The person: Michel",
        "The character: Hiro",
        "Today: Wednesday 2026-12-09 (the house's date)",
        "",
        "THE CHARACTER'S SKILLS (each with its keep line):",
        "- About you: lasting facts",
        "- Media: what they watched",
        "- Jokes",
        "",
        "ABOUT Michel (each fact with its id):",
        "About you / Work",
        "- [12] his own software projects (Michel: 3 days, last Dec 5 · Hiro: 1 day (Dec 5))",
        "Media / Films",
        "- [13] loved Severance",
        "",
        "ON THEIR MIND (each item with its id):",
        "- [7] coming · major · its own day 2026-12-08 · matters until 2026-12-12 · outcome not known: "
        "blood test results",
        "- [8] going_on · normal · matters until 2026-12-20: painting the kitchen",
        "- [5] coming · normal · its own day 2026-12-04 · over, ended 2026-12-05: the trip to Luxor",
        "",
        "QUESTIONS ASKED (what Hiro asked Michel about themselves, still waiting; each with its id and its "
        "skill):",
        "- [3] About you: his age (asked 2026-12-09)",
        "",
        "SKILLS USED (each time Hiro used one in these exchanges, with its id):",
        "- [4] About you, since Wed 2026-12-09 21:40: goes on",
        "- [5] Media, since Wed 2026-12-09 21:40: went quiet 2026-12-09",
        "- [6] Media, since Wed 2026-12-09 21:40: left by Hiro",
        "",
        "THE NEW EXCHANGES:",
        "[Wed 2026-12-09 21:40] Michel: The results came back fine",
        "[Wed 2026-12-09 21:40] Hiro: Good news!",
    ]


def test_with_nothing_known_yet_it_is_told_so() -> None:
    text = extraction.context_text(person="Michel", character="Hiro", today=datetime(2026, 12, 9).astimezone(),
                                   groups=[], items=[], said=[])
    assert "THE CHARACTER'S SKILLS: none" in text
    assert "ABOUT Michel: nothing yet" in text and "ON THEIR MIND: nothing now" in text
    assert "SKILLS USED" not in text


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
