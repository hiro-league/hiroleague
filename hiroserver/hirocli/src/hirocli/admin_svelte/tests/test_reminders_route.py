"""The reminders page's answer carries every field the page saves back (``routes/reminders.py``)."""

from __future__ import annotations

from hirocli.admin_svelte.routes.reminders import ReminderOut, RemindersOut
from hirocli.domain.reminders import Aspects, Reminder

# Kept by the store, never shown on the page: whose it is, and a planned check-in (the agent's, not the person's).
NOT_SHOWN = {"user_id", "check_in_at", "check_in_note"}


def test_the_answer_has_every_field_the_store_keeps_but_those_not_shown() -> None:
    # The page saves the whole reminder back: a field the answer drops comes back empty and wipes the stored one.
    assert set(Reminder.model_fields) - set(ReminderOut.model_fields) == NOT_SHOWN


def test_the_aspects_and_how_long_it_stays_worth_reach_the_page() -> None:
    reminder = Reminder(id=3, user_id=1, title="Pay rent", prompt="Pay the rent on the 1st.", stays_worth=1440,
                        aspects=Aspects(how_early="at its time on the 1st", asked="asked for it"))
    out = RemindersOut.model_validate({"reminders": [{**reminder.model_dump(), "history": [], "times": []}]}).reminders[0]
    assert out.stays_worth == 1440
    assert (out.aspects.how_early, out.aspects.asked, out.aspects.done) == ("at its time on the 1st", "asked for it", "")
