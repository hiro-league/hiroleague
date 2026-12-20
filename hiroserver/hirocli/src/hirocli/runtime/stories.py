"""The core's own stories (the logging plan's phase 6a): what the core starts and names, each with its kind.

A story is listed only when its feature names it (`story.named`), and only with a declared name; the apps declare
theirs in `Extension(stories=...)`, the core here. Importing this module declares them in the process.

    with stories.started(stories.KNOWLEDGE_INGEST, "knowledge.ingest", area="KNOWLEDGE"):
        ...
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from hiro_commons.logging_foundation import story
from hiro_commons.logging_foundation.story import Declared

CHAT_TURN = Declared("core.chat_turn", "conversation", "Chat turn")
KNOWLEDGE_INGEST = Declared("core.knowledge_ingest", "job", "Knowledge ingest")
GRAPH_INGEST = Declared("core.graph_ingest", "job", "Knowledge graph ingest")
TRY_PROFILE = Declared("core.try_profile", "action", "Try an AI profile")
TRY_VOICE = Declared("core.try_voice", "action", "Try a voice")
GENERATE_IMAGE = Declared("core.generate_image", "action", "Generate an image")
EXTENSION_APPROVED = Declared("core.extension_approved", "action", "Approve an app")  # Permissions phase 8
# Installing apps, phase 5: the core's own part of an install (the package unpacked, the service started) and of a
# removal (what it kept for the app dropped)
EXTENSION_INSTALL = Declared("core.extension_install", "job", "Install an app")
EXTENSION_REMOVE = Declared("core.extension_remove", "action", "Remove an app")
EXTENSION_UPGRADE = Declared("core.extension_upgrade", "job", "Upgrade an app")
# Onboarding, phase 2: the core's own install, step by step (install_steps.py), told by the `hiro service install` run
CORE_INSTALL = Declared("core.install", "job", "Install the core")
# Onboarding, phase 3: one setup item filled, the core's or an app's (the app's check and save are a step of it),
# titled by its outcome ("AI key: saved", "Home Assistant: not saved, the token")
SETUP = Declared("core.setup", "action", "Set something up")
# Hiro Row 1 - Mind A: a person's next look, the reminder agent reading their reminders whose look has arrived,
# titled with how many it read and what it set ("3 reminder(s) read for Michel: 1 rewritten, 2 nothing yet")
REMINDER_LOOK = Declared("core.reminder_look", "round", "Reminders read again")
# Hiro Row 1 - Mind A, phase 6: a reminder brought up at one of its moments (its time, an early alert, a check-in),
# through the hub and the gate to delivery, titled with the reminder, the person and what became of it
# ("Due: Dentist for Michel: sent", "Check-in: Dentist for Michel: held, quiet hours")
REMINDER_DUE = Declared("core.reminder_due", "event", "Reminder brought up")
# The permission gate's review of what it holds, titled with how many it judged and what became of each
# ("2 held message(s) reviewed: 1 sent, 1 wait again")
GATE_REVIEW = Declared("core.gate_review", "round", "Held messages reviewed")
# Ground B, phase 6: a part of the core went down or is back, told to the owner, titled with the part and its state
# ("The devices channel is down, trying every 60 s")
PART_STATE = Declared("core.part_state", "event", "A part's state")
# Ground B, phase 10: the outbox's rounds: a channel's waiting messages sent again, titled with what came of them
# ("3 messages sent again on whatsapp, 1 unsure"), and at start the ones a stop left handed over, settled ("2 messages
# settled at start: 1 unsure, 1 waiting again"); none when nothing is due
OUTBOX_ROUND = Declared("core.outbox_round", "round", "Messages sent again")
# Ground B, phase 12: a stop of the core, from the ask to its parts stopping: what ran, what it waited for, what it cut,
# titled by its outcome ("Stopped: waited for 2 pieces of work", "Stopped now: 1 cut")
CORE_STOP = Declared("core.stop", "action", "Stop the core")

# Hiro Row 1 - Mind B: a run of memory extraction, reading a conversation's new exchanges for what Hiro knows about
# the person and what is on their mind, titled with the person and what it changed ("Michel: 2 facts, 1 item")
MEMORY_EXTRACTION = Declared("core.memory_extraction", "job", "Memory extraction")

# Hiro Row 1 - Mind B: a wake of the time trigger that reached the initiation turn, titled with the person and what
# Hiro did ("Michel: stayed quiet", "Michel: started a conversation (About you): sent"). A wake the gate refused
# before any AI call is a quiet tick: unnamed, and kept on the Events page
INITIATION = Declared("core.initiation", "round", "Hiro's wake")

# Https on the house names: the owner turned it on or off, or removed the certificate, titled by its outcome ("Https on
# for hiro.local", "Https off", "Certificate removed", "Https not turned on: port 443 is in use")
HTTPS = Declared("core.https", "action", "Https")

STORIES = (CHAT_TURN, KNOWLEDGE_INGEST, GRAPH_INGEST, TRY_PROFILE, TRY_VOICE, GENERATE_IMAGE,
           EXTENSION_APPROVED, EXTENSION_INSTALL, EXTENSION_REMOVE, EXTENSION_UPGRADE, CORE_INSTALL, SETUP,
           REMINDER_LOOK, REMINDER_DUE, GATE_REVIEW, PART_STATE,
           OUTBOX_ROUND, MEMORY_EXTRACTION, INITIATION, CORE_STOP, HTTPS)
story.declare(*STORIES)


@contextmanager
def started(declared: Declared, step: str, *, title: str | None = None, area: str = story.AREA, own: bool = False,
            **fields: Any) -> Iterator[story.Step]:
    """A step named as this story. Under the current story (an admin request's), or with `own` a story of its own
    even inside another (a job a request starts runs on after its answer): it then names the story it came from
    (`story.from`)."""
    came_from = story.current_id() if own else None
    opened = (story.begin(step, area=area, level=logging.DEBUG) if own
              else story.step(step, area=area, level=logging.DEBUG))
    with opened as s:
        extra = {"story.from": came_from} if came_from else {}
        story.named(declared.name, title, **extra, **fields)
        yield s
