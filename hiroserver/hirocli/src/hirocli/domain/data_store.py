"""Data store module — manages data.db for user content.

Separate from workspace.db (system config). data.db holds users, channels,
and messages — data that should survive a workspace config reset.

Storage layout:
    <workspace>/data/data.db
    <workspace>/data/media/<channel_id>/<message_pk>.<ext>

Follows the same ensure/upgrade pattern as domain/db.py.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from hiro_commons.constants.storage import DATA_DB_FILENAME, DATA_DIR, DB_DIR, MEDIA_DIR
from hiro_commons.log import Logger
from hiro_commons.sqlite import Busy, opened
from hiro_commons.timestamps import utc_iso, utc_now

from .db import add_missing_columns, first_open_lock, use_wal

log = Logger.get("DATA_STORE")

_initialized: set[str] = set()

_DEFAULT_USER_NAME = "owner"

# How long a write on a message's path waits for data.db's write lock (Ground B, phase 14). Python's 5 s was too short
# on a slow Windows under load: a reply's change of state failed on "database is locked" after a core kill, and in the
# lab run of December 10, 2026 so did a person's first message at admission (dropped) and a reply's save. These writes
# run in a thread, never on the loop, so a longer wait holds up only their own message.
WRITE_WAIT_S = 30.0
# They take turns here first, as the devices' writes do (domain/pairing.py): SQLite's busy wait keeps no queue, so a
# writer that waits can lose every time
_writes = threading.Lock()
_DEFAULT_CHANNEL_NAME = "General"

# ---------------------------------------------------------------------------
# DDL
# ---------------------------------------------------------------------------

_DDL = [
    """
    CREATE TABLE IF NOT EXISTS users (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        name       TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL,
        person_id  TEXT NOT NULL DEFAULT ''
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS channels (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        name            TEXT NOT NULL,
        type            TEXT NOT NULL DEFAULT 'direct',
        character_id    TEXT NOT NULL,
        user_id         INTEGER NOT NULL REFERENCES users(id),
        description     TEXT NOT NULL DEFAULT '',
        created_at      TEXT NOT NULL,
        last_message_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS messages (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        external_id  TEXT NOT NULL UNIQUE,
        channel_id   INTEGER NOT NULL REFERENCES channels(id),
        user_id      INTEGER REFERENCES users(id),
        sender_type  TEXT NOT NULL,
        sender_id    TEXT NOT NULL,
        content_type TEXT NOT NULL,
        body         TEXT NOT NULL DEFAULT '',
        metadata     TEXT NOT NULL DEFAULT '{}',
        created_at   TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS message_attachments (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        message_pk   INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
        slot_index   INTEGER NOT NULL,
        content_type TEXT NOT NULL,
        blob_id      TEXT NOT NULL,
        media_type   TEXT NOT NULL,
        size         INTEGER NOT NULL,
        media_path   TEXT NOT NULL,
        filename     TEXT,
        duration_ms  INTEGER,
        metadata     TEXT NOT NULL DEFAULT '{}',
        created_at   TEXT NOT NULL,
        UNIQUE(message_pk, slot_index)
    )
    """,
    # Windowed memory ingestion (docs/memory-eval-vs-chat-parity.md → "Ingestion — implementation
    # design"): one cursor per conversation channel marking the last message folded into long-term
    # memory. Chat batches N exchanges into one memory episode, so the watermark advances only past
    # what was ingested — the store IS the source of truth for pending turns (read via
    # message_store.list_messages(after_id=...)). Keyed by channel; cascades when the channel is gone.
    """
    CREATE TABLE IF NOT EXISTS memory_ingest_cursors (
        channel_id       INTEGER PRIMARY KEY REFERENCES channels(id) ON DELETE CASCADE,
        last_ingested_id TEXT NOT NULL DEFAULT '',
        last_ingested_at TEXT NOT NULL DEFAULT '',
        updated_at       TEXT NOT NULL DEFAULT '',
        -- Ground B: the window that keeps failing (its watermark id) and its failed tries; skipped after the last
        failing_window   TEXT NOT NULL DEFAULT '',
        failed_tries     INTEGER NOT NULL DEFAULT 0
    )
    """,
    # Hiro Row 1 - Mind A, plain reminders: what each person asked Hiro to remind them of (``domain/reminders.py``).
    # One row per reminder, its person's chat user its owner: its words (``prompt``, written by the reminder agent)
    # and its fields, which code reads. ``date``/``time`` are the house's wall clock (a reminder's day is the day as
    # people mean it); every other moment is UTC. Kept until its person deletes it; a closed one stays.
    """
    CREATE TABLE IF NOT EXISTS reminders (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id      INTEGER NOT NULL REFERENCES users(id),
        title        TEXT NOT NULL DEFAULT '',
        emoji        TEXT NOT NULL DEFAULT '',
        prompt       TEXT NOT NULL DEFAULT '',
        about_person TEXT NOT NULL DEFAULT '',
        place        TEXT NOT NULL DEFAULT '',
        date         TEXT NOT NULL DEFAULT '',
        time         TEXT NOT NULL DEFAULT '',
        part_of_day  TEXT NOT NULL DEFAULT '',
        deadline     TEXT NOT NULL DEFAULT '',
        early_alerts TEXT NOT NULL DEFAULT '[]',
        repeat       TEXT NOT NULL DEFAULT '',
        importance   TEXT NOT NULL DEFAULT 'medium',
        status       TEXT NOT NULL DEFAULT 'open',
        asked_by     TEXT NOT NULL DEFAULT 'person',
        follow_up    INTEGER NOT NULL DEFAULT 1,
        next_look    TEXT NOT NULL DEFAULT '',
        words_behind INTEGER NOT NULL DEFAULT 0,
        check_in_at  TEXT NOT NULL DEFAULT '',
        check_in_note TEXT NOT NULL DEFAULT '',
        stays_worth  INTEGER NOT NULL DEFAULT 0,
        aspects      TEXT NOT NULL DEFAULT '',
        created_at   TEXT NOT NULL DEFAULT '',
        updated_at   TEXT NOT NULL DEFAULT '',
        closed_at    TEXT NOT NULL DEFAULT ''
    )
    """,
    # What happened to one reminder at one of its moments (added, changed, done, dropped; later sent, failed, held,
    # answered). A reminder and a moment together are a sending's id: at most one "sent" for each. Kept as long as
    # its reminder.
    """
    CREATE TABLE IF NOT EXISTS reminder_records (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        reminder_id INTEGER NOT NULL REFERENCES reminders(id) ON DELETE CASCADE,
        what        TEXT NOT NULL,
        moment      TEXT NOT NULL DEFAULT '',
        by_whom     TEXT NOT NULL DEFAULT '',
        detail      TEXT NOT NULL DEFAULT '',
        created_at  TEXT NOT NULL DEFAULT ''
    )
    """,
    # The job table (Hiro Row 1 - Mind A's scheduler, grown in Ground B phase 10; ``domain/wake_ups.py``): one piece
    # of work a part wants done, unique by the part and its key (``purpose``): its time (UTC), how often it repeats
    # (seconds, 0 = once) and a version each new time moves, so a run that ends removes it only when nobody set it
    # again meanwhile. It carries the work in plain words, the data the work needs (JSON), the step a run reached, the
    # failures in a row, the last error, when the run now going started ("" = not running) and whether it failed
    # for good (1: kept for the owner). Kept until its work is done; a failed one until the owner clears it.
    """
    CREATE TABLE IF NOT EXISTS wake_ups (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        part           TEXT NOT NULL,
        purpose        TEXT NOT NULL,
        at             TEXT NOT NULL,
        every_s        INTEGER NOT NULL DEFAULT 0,
        version        INTEGER NOT NULL DEFAULT 0,
        created_at     TEXT NOT NULL DEFAULT '',
        updated_at     TEXT NOT NULL DEFAULT '',
        what           TEXT NOT NULL DEFAULT '',
        data           TEXT NOT NULL DEFAULT '{}',
        step           TEXT NOT NULL DEFAULT '',
        failures       INTEGER NOT NULL DEFAULT 0,
        last_error     TEXT NOT NULL DEFAULT '',
        running_since  TEXT NOT NULL DEFAULT '',
        failed         INTEGER NOT NULL DEFAULT 0
    )
    """,
    # Hiro Row 1 - Mind A, the permission gate's waiting list (``domain/held_events.py``): one event the gate holds,
    # with its facts (JSON), the rule that held it, when it is judged again and when it loses its value. Its sending id
    # is unique, so an event is held once. Kept until it passes or is dropped.
    """
    CREATE TABLE IF NOT EXISTS held_events (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        sending_id     TEXT NOT NULL,
        kind           TEXT NOT NULL,
        for_person     TEXT NOT NULL DEFAULT '',
        event          TEXT NOT NULL DEFAULT '{}',
        rule           TEXT NOT NULL DEFAULT '',
        review_at      TEXT NOT NULL DEFAULT '',
        loses_value_at TEXT NOT NULL DEFAULT '',
        tries          INTEGER NOT NULL DEFAULT 0,
        held_at        TEXT NOT NULL DEFAULT '',
        updated_at     TEXT NOT NULL DEFAULT ''
    )
    """,
    # Hiro Row 1 - Mind A, the Events page (``domain/mind_records.py`` writes, ``domain/mind_events.py`` reads): what
    # Hiro's parts did, for debugging. Each kept 30 days: every write removes the rows older than that.
    # One event the hub received: its facts, what the gate did (each time it judged it: ``judgements``, JSON), where
    # it went, how it ended, and each part's work on it (``steps``, JSON). Its sending id is unique: a retry or a
    # review adds to its row.
    """
    CREATE TABLE IF NOT EXISTS hub_events (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        at            TEXT NOT NULL,
        sending_id    TEXT NOT NULL,
        kind          TEXT NOT NULL,
        kind_label    TEXT NOT NULL DEFAULT '',
        for_person    TEXT NOT NULL DEFAULT '',
        chosen_by     TEXT NOT NULL DEFAULT '',
        about         TEXT NOT NULL DEFAULT '',
        pressing      TEXT NOT NULL DEFAULT '',
        explicit      INTEGER NOT NULL DEFAULT 1,
        wants_wording INTEGER NOT NULL DEFAULT 0,
        verdict       TEXT NOT NULL DEFAULT '',
        rule          TEXT NOT NULL DEFAULT '',
        words         TEXT NOT NULL DEFAULT '',
        route         TEXT NOT NULL DEFAULT '',
        outcome       TEXT NOT NULL DEFAULT '',
        story_id      TEXT NOT NULL DEFAULT '',
        judgements    TEXT NOT NULL DEFAULT '[]',
        steps         TEXT NOT NULL DEFAULT '[]',
        updated_at    TEXT NOT NULL DEFAULT ''
    )
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_hub_events_sending ON hub_events(sending_id)",
    "CREATE INDEX IF NOT EXISTS idx_hub_events_at ON hub_events(at)",
    # One run of a job (the job table keeps only what waits): the part, its key, when it was due and when it ran, how
    # it ended, and its story; the work in plain words, the job's added time, the step it reached and its error, so a
    # job's times and runs stay after the job is gone. Kept 30 days.
    """
    CREATE TABLE IF NOT EXISTS wake_up_runs (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        part      TEXT NOT NULL,
        purpose   TEXT NOT NULL,
        every_s   INTEGER NOT NULL DEFAULT 0,
        due_at    TEXT NOT NULL DEFAULT '',
        ran_at    TEXT NOT NULL,
        took_ms   INTEGER NOT NULL DEFAULT 0,
        outcome   TEXT NOT NULL DEFAULT '',
        words     TEXT NOT NULL DEFAULT '',
        story_id  TEXT NOT NULL DEFAULT '',
        what      TEXT NOT NULL DEFAULT '',
        added_at  TEXT NOT NULL DEFAULT '',
        step      TEXT NOT NULL DEFAULT '',
        error     TEXT NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_wake_up_runs_ran ON wake_up_runs(ran_at)",
    # One round of next looks: the reminder agent read a person's reminders whose look had come, in one AI call. Its
    # AI call, its story, and what came of each reminder (``items``, JSON).
    """
    CREATE TABLE IF NOT EXISTS look_rounds (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        at         TEXT NOT NULL,
        person     TEXT NOT NULL DEFAULT '',
        took_ms    INTEGER NOT NULL DEFAULT 0,
        ai         TEXT NOT NULL DEFAULT '',
        outcome    TEXT NOT NULL DEFAULT '',
        story_id   TEXT NOT NULL DEFAULT '',
        items      TEXT NOT NULL DEFAULT '[]'
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_look_rounds_at ON look_rounds(at)",
    # Hiro Row 1 - Mind B, the two memories (``domain/person_memory.py``), each kept per person (their chat user) and
    # character, as long-term memory is. Memory extraction is their one writer (``services/memory/extraction.py``).
    # What Hiro knows: one group of facts about a person, under one skill (``skill``, its id: About you for a group that
    # is no other's), with a free name ("Work", "Family"), unique within that skill for the person and character
    # whatever its case (``_ABOUT_GROUPS_INDEX``), and its place in their list. Kept while it holds a fact.
    """
    CREATE TABLE IF NOT EXISTS about_groups (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id      INTEGER NOT NULL REFERENCES users(id),
        character_id TEXT NOT NULL,
        name         TEXT NOT NULL,
        place        INTEGER NOT NULL DEFAULT 0,
        created_at   TEXT NOT NULL DEFAULT '',
        skill        TEXT NOT NULL DEFAULT 'about_you'
    )
    """,
    # One lasting fact Hiro knows about a person, in one group. Both voices, each day the house's: the person spoke of
    # it first on ``said_on``, last on ``last_spoken_of``, on ``person_days`` days; the character first on
    # ``hiro_first``, last on ``hiro_last``, on ``hiro_days`` days. Kept until it is changed or removed.
    """
    CREATE TABLE IF NOT EXISTS about_facts (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        group_id       INTEGER NOT NULL REFERENCES about_groups(id) ON DELETE CASCADE,
        fact           TEXT NOT NULL,
        said_on        TEXT NOT NULL DEFAULT '',
        last_spoken_of TEXT NOT NULL DEFAULT '',
        person_days    INTEGER NOT NULL DEFAULT 0,
        hiro_first     TEXT NOT NULL DEFAULT '',
        hiro_last      TEXT NOT NULL DEFAULT '',
        hiro_days      INTEGER NOT NULL DEFAULT 0,
        created_at     TEXT NOT NULL DEFAULT '',
        updated_at     TEXT NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_about_facts_group ON about_facts(group_id)",
    # Short-term memory: one thing on a person's mind (it happened, it is coming, it is going on), with its weight,
    # both voices as a fact has them (the person's first day ``said_on``, last ``last_spoken_of``, ``person_days``;
    # the character's ``hiro_first``, ``hiro_last``, ``hiro_days``), its own date when it has one and the day it stops
    # mattering. Every day is the house's (YYYY-MM-DD). Two states are kept, each with its day: ``closed`` (the
    # person said it is over, ``closed_on``) and ``left_on`` (it left past the size limit); the others follow from the
    # dates when the item is read. An item that is over stays a while, for the owner to see and memory extraction
    # to update, then the daily sweep removes it (the owner's ``memory.person.over_kept_days``).
    """
    CREATE TABLE IF NOT EXISTS short_term_items (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id        INTEGER NOT NULL REFERENCES users(id),
        character_id   TEXT NOT NULL,
        kind           TEXT NOT NULL,
        what           TEXT NOT NULL,
        weight         TEXT NOT NULL DEFAULT 'normal',
        said_on        TEXT NOT NULL DEFAULT '',
        last_spoken_of TEXT NOT NULL DEFAULT '',
        person_days    INTEGER NOT NULL DEFAULT 0,
        hiro_first     TEXT NOT NULL DEFAULT '',
        hiro_last      TEXT NOT NULL DEFAULT '',
        hiro_days      INTEGER NOT NULL DEFAULT 0,
        own_date       TEXT NOT NULL DEFAULT '',
        matters_until  TEXT NOT NULL DEFAULT '',
        closed         INTEGER NOT NULL DEFAULT 0,
        closed_on      TEXT NOT NULL DEFAULT '',
        left_on        TEXT NOT NULL DEFAULT '',
        created_at     TEXT NOT NULL DEFAULT '',
        updated_at     TEXT NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_short_term_items_person ON short_term_items(user_id, character_id)",
    # Memory extraction's bookmark, beside the long-term write's (``memory_ingest_cursors``): the last message of a
    # conversation it has read. A row of its own, so reading from a conversation's start and never having read it are
    # told apart. Goes with its conversation.
    """
    CREATE TABLE IF NOT EXISTS memory_extraction_cursors (
        channel_id   INTEGER PRIMARY KEY REFERENCES channels(id) ON DELETE CASCADE,
        last_read_id TEXT NOT NULL DEFAULT '',
        last_read_at TEXT NOT NULL DEFAULT '',
        updated_at   TEXT NOT NULL DEFAULT ''
    )
    """,
    # One run of memory extraction, for the Events page (``domain/mind_records.py``): the person and character, the
    # conversation, its AI call, how it ended, its story, the exchanges it read and each edit it made (JSON). Kept 30
    # days, as the page's other records.
    """
    CREATE TABLE IF NOT EXISTS extraction_runs (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        at           TEXT NOT NULL,
        user_id      INTEGER NOT NULL DEFAULT 0,
        character_id TEXT NOT NULL DEFAULT '',
        person       TEXT NOT NULL DEFAULT '',
        channel_id   INTEGER NOT NULL DEFAULT 0,
        took_ms      INTEGER NOT NULL DEFAULT 0,
        ai           TEXT NOT NULL DEFAULT '',
        outcome      TEXT NOT NULL DEFAULT '',
        story_id     TEXT NOT NULL DEFAULT '',
        exchanges    TEXT NOT NULL DEFAULT '[]',
        edits        TEXT NOT NULL DEFAULT '[]'
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_extraction_runs_at ON extraction_runs(at)",
    # One wake of the time trigger for one person (Hiro Row 1 - Mind B, ``services/initiation``), for the Events page
    # (``domain/mind_records.py``): the gate's answer before any AI call, what the initiation turn was shown, its
    # decision with the stamp or the reason for staying quiet, the message and the sending id of the event it became
    # (JSON where a field holds several things), and the owner's note. ``ended`` is how the wake itself ended: held
    # (the gate refused it), quiet, spoke (the message went to the hub: what the gate and delivery then did is the
    # event's own record), failed. Kept 30 days, as the page's other records.
    """
    CREATE TABLE IF NOT EXISTS initiation_wakes (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        at           TEXT NOT NULL,
        user_id      INTEGER NOT NULL DEFAULT 0,
        character_id TEXT NOT NULL DEFAULT '',
        person       TEXT NOT NULL DEFAULT '',
        character    TEXT NOT NULL DEFAULT '',
        every_s      INTEGER NOT NULL DEFAULT 0,
        ended        TEXT NOT NULL DEFAULT '',
        words        TEXT NOT NULL DEFAULT '',
        gate         TEXT NOT NULL DEFAULT '',
        shown        TEXT NOT NULL DEFAULT '',
        decision     TEXT NOT NULL DEFAULT '',
        message      TEXT NOT NULL DEFAULT '',
        sending_id   TEXT NOT NULL DEFAULT '',
        took_ms      INTEGER NOT NULL DEFAULT 0,
        ai           TEXT NOT NULL DEFAULT '',
        story_id     TEXT NOT NULL DEFAULT '',
        note_verdict TEXT NOT NULL DEFAULT '',
        note_words   TEXT NOT NULL DEFAULT '',
        noted_at     TEXT NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_initiation_wakes_at ON initiation_wakes(at)",
    # Hiro Row 1 - Mind B, skills (``domain/skill_records.py``): one thing one skill did with one person, and how it
    # ended (for About you: one question asked; open, answered or refused). Kept per person and character, as memory
    # is. ``ended`` "" is an open entry: at most one open entry for the same skill and the same thing. Kept as long as
    # the person's memories (``skill_records.clear``).
    """
    CREATE TABLE IF NOT EXISTS skill_record_entries (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id      INTEGER NOT NULL REFERENCES users(id),
        character_id TEXT NOT NULL,
        skill        TEXT NOT NULL,
        what         TEXT NOT NULL,
        started_at   TEXT NOT NULL,
        ended        TEXT NOT NULL DEFAULT '',
        ended_at     TEXT NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_skill_records_person ON skill_record_entries(user_id, character_id, skill)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_skill_records_open ON skill_record_entries(user_id, character_id, skill, "
    "what COLLATE NOCASE) WHERE ended = ''",
    # Each stretch of one skill with one person, in one conversation (``domain/skill_uses.py``): the message where Hiro
    # read it, since when, where it stands, and how it ended ("" while in use; left by Hiro, its conversation went
    # quiet, or its skill was switched off) and on which message. Kept as long as the person's memories
    # (``skill_records.clear``), so a use outlives its chat: ``channel_id`` names no row by a foreign key.
    """
    CREATE TABLE IF NOT EXISTS skill_uses (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id      INTEGER NOT NULL REFERENCES users(id),
        character_id TEXT NOT NULL,
        skill        TEXT NOT NULL,
        channel_id   INTEGER NOT NULL,
        read_at      TEXT NOT NULL,
        by_hiro      INTEGER NOT NULL DEFAULT 0,
        began        TEXT NOT NULL,
        stands       TEXT NOT NULL DEFAULT '',
        ended        TEXT NOT NULL DEFAULT '',
        how          TEXT NOT NULL DEFAULT '',
        why          TEXT NOT NULL DEFAULT '',
        ended_in     TEXT NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_skill_uses_person ON skill_uses(user_id, character_id, skill)",
    "CREATE INDEX IF NOT EXISTS idx_skill_uses_ended_in ON skill_uses(ended_in)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_skill_uses_read_at ON skill_uses(read_at, skill)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_skill_uses_open ON skill_uses(channel_id, character_id, skill) "
    "WHERE ended = ''",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_held_events_sending ON held_events(sending_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_wake_ups_part_purpose ON wake_ups(part, purpose)",
    "CREATE INDEX IF NOT EXISTS idx_wake_ups_at ON wake_ups(at)",
    "CREATE INDEX IF NOT EXISTS idx_reminders_user_status ON reminders(user_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_reminder_records_reminder ON reminder_records(reminder_id, created_at)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_reminder_records_sent ON reminder_records(reminder_id, moment) "
    "WHERE what = 'sent'",
    "CREATE INDEX IF NOT EXISTS idx_messages_channel_ts ON messages(channel_id, created_at)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_ext_id ON messages(external_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_channels_user_name ON channels(user_id, name)",
    "CREATE INDEX IF NOT EXISTS idx_message_attachments_blob ON message_attachments(blob_id)",
    "CREATE INDEX IF NOT EXISTS idx_message_attachments_message ON message_attachments(message_pk)",
]

_EXPECTED_COLUMNS: list[tuple[str, str, str]] = [
    # users
    ("users", "name",       "TEXT NOT NULL DEFAULT ''"),
    ("users", "created_at", "TEXT NOT NULL DEFAULT ''"),
    # Permissions phase 3: the person in the family list this chat user is ("" = nobody yet). Each person who talks
    # to Hiro has one chat user; their conversations and memory group are keyed by its id.
    ("users", "person_id",  "TEXT NOT NULL DEFAULT ''"),
    # channels
    ("channels", "name",            "TEXT NOT NULL DEFAULT ''"),
    ("channels", "type",            "TEXT NOT NULL DEFAULT 'direct'"),
    ("channels", "character_id",    "TEXT NOT NULL DEFAULT ''"),
    ("channels", "user_id",         "INTEGER NOT NULL DEFAULT 0"),
    ("channels", "description",     "TEXT NOT NULL DEFAULT ''"),
    ("channels", "created_at",      "TEXT NOT NULL DEFAULT ''"),
    ("channels", "last_message_at", "TEXT"),
    # Monotonic epoch: server clears all messages in channel → incremented (see conversation_channel.clear_channel_messages).
    ("channels", "last_deleted", "INTEGER NOT NULL DEFAULT 0"),
    # messages
    ("messages", "external_id",  "TEXT NOT NULL DEFAULT ''"),
    ("messages", "channel_id",   "INTEGER NOT NULL DEFAULT 0"),
    ("messages", "user_id",      "INTEGER"),
    ("messages", "sender_type",  "TEXT NOT NULL DEFAULT ''"),
    ("messages", "sender_id",    "TEXT NOT NULL DEFAULT ''"),
    ("messages", "content_type", "TEXT NOT NULL DEFAULT ''"),
    ("messages", "body",         "TEXT NOT NULL DEFAULT ''"),
    ("messages", "metadata",     "TEXT NOT NULL DEFAULT '{}'"),
    ("messages", "created_at",   "TEXT NOT NULL DEFAULT ''"),
    # message_attachments
    ("message_attachments", "message_pk",   "INTEGER NOT NULL DEFAULT 0"),
    ("message_attachments", "slot_index",   "INTEGER NOT NULL DEFAULT 0"),
    ("message_attachments", "content_type", "TEXT NOT NULL DEFAULT ''"),
    ("message_attachments", "blob_id",      "TEXT NOT NULL DEFAULT ''"),
    ("message_attachments", "media_type",   "TEXT NOT NULL DEFAULT ''"),
    ("message_attachments", "size",         "INTEGER NOT NULL DEFAULT 0"),
    ("message_attachments", "media_path",   "TEXT NOT NULL DEFAULT ''"),
    ("message_attachments", "filename",     "TEXT"),
    ("message_attachments", "duration_ms",  "INTEGER"),
    ("message_attachments", "metadata",     "TEXT NOT NULL DEFAULT '{}'"),
    ("message_attachments", "created_at",   "TEXT NOT NULL DEFAULT ''"),
    # reminders: a setting changed on the page, and the reminder agent hasn't brought the words in line yet
    ("reminders", "words_behind", "INTEGER NOT NULL DEFAULT 0"),
    # reminders: a check-in the reminder agent planned at a next look (when, UTC, and what it would say)
    ("reminders", "check_in_at", "TEXT NOT NULL DEFAULT ''"),
    ("reminders", "check_in_note", "TEXT NOT NULL DEFAULT ''"),
    # reminders: how long after its time it is still worth saying, in minutes (its aspect "what time does to it")
    ("reminders", "stays_worth", "INTEGER NOT NULL DEFAULT 0"),
    # reminders: the reminder agent's judgment of its five aspects, one short line each (JSON, "" = not written yet)
    ("reminders", "aspects", "TEXT NOT NULL DEFAULT ''"),
    # reminders: the emoji that shows what it is about ("" = none chosen yet)
    ("reminders", "emoji", "TEXT NOT NULL DEFAULT ''"),
    # memory_ingest_cursors
    ("memory_ingest_cursors", "last_ingested_id", "TEXT NOT NULL DEFAULT ''"),
    ("memory_ingest_cursors", "last_ingested_at", "TEXT NOT NULL DEFAULT ''"),
    ("memory_ingest_cursors", "updated_at",       "TEXT NOT NULL DEFAULT ''"),
    ("memory_ingest_cursors", "failing_window",   "TEXT NOT NULL DEFAULT ''"),
    ("memory_ingest_cursors", "failed_tries",     "INTEGER NOT NULL DEFAULT 0"),
    # wake_ups, grown into the job table (Ground B phase 10): the work in plain words, its data (JSON), the step a run
    # reached, the failures in a row, the last error, when the run now going started, and whether it failed for good
    ("wake_ups", "what",          "TEXT NOT NULL DEFAULT ''"),
    ("wake_ups", "data",          "TEXT NOT NULL DEFAULT '{}'"),
    ("wake_ups", "step",          "TEXT NOT NULL DEFAULT ''"),
    ("wake_ups", "failures",      "INTEGER NOT NULL DEFAULT 0"),
    ("wake_ups", "last_error",    "TEXT NOT NULL DEFAULT ''"),
    ("wake_ups", "running_since", "TEXT NOT NULL DEFAULT ''"),
    ("wake_ups", "failed",        "INTEGER NOT NULL DEFAULT 0"),
    # wake_up_runs: the work in plain words, the job's added time, the step a run reached and its error
    ("wake_up_runs", "what",     "TEXT NOT NULL DEFAULT ''"),
    ("wake_up_runs", "added_at", "TEXT NOT NULL DEFAULT ''"),
    ("wake_up_runs", "step",     "TEXT NOT NULL DEFAULT ''"),
    ("wake_up_runs", "error",    "TEXT NOT NULL DEFAULT ''"),
    # extraction_runs (Hiro Row 1 - Mind B, the Events page): what the run was given beside the exchanges (the facts
    # and short-term memory as they stood, JSON), and the owner's note on it (right or wrong, a few words, when)
    ("extraction_runs", "given",        "TEXT NOT NULL DEFAULT ''"),
    ("extraction_runs", "note_verdict", "TEXT NOT NULL DEFAULT ''"),
    ("extraction_runs", "note_words",   "TEXT NOT NULL DEFAULT ''"),
    ("extraction_runs", "noted_at",     "TEXT NOT NULL DEFAULT ''"),
    # about_facts and short_term_items (Mind B, phase 9): both voices on every remembered thing, each a first day, a
    # last day and a count of days (``domain/person_memory.py``)
    ("about_facts", "last_spoken_of", "TEXT NOT NULL DEFAULT ''"),
    ("about_facts", "person_days",    "INTEGER NOT NULL DEFAULT 0"),
    ("about_facts", "hiro_first",     "TEXT NOT NULL DEFAULT ''"),
    ("about_facts", "hiro_last",      "TEXT NOT NULL DEFAULT ''"),
    ("about_facts", "hiro_days",      "INTEGER NOT NULL DEFAULT 0"),
    ("short_term_items", "person_days", "INTEGER NOT NULL DEFAULT 0"),
    ("short_term_items", "hiro_first",  "TEXT NOT NULL DEFAULT ''"),
    ("short_term_items", "hiro_last",   "TEXT NOT NULL DEFAULT ''"),
    ("short_term_items", "hiro_days",   "INTEGER NOT NULL DEFAULT 0"),
    # short_term_items (Mind B, phase 10): an item that is over is kept to be seen, with the day it was closed or left
    ("short_term_items", "closed_on",   "TEXT NOT NULL DEFAULT ''"),
    ("short_term_items", "left_on",     "TEXT NOT NULL DEFAULT ''"),
    # about_groups (Hiro Harness - What Hiro has in mind, phase 2): the skill a group belongs to. Every group kept
    # before is About you's
    ("about_groups", "skill", "TEXT NOT NULL DEFAULT 'about_you'"),
]

_USERS_PERSON_INDEX = "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_person ON users(person_id) WHERE person_id != ''"
_ABOUT_GROUPS_INDEX = ("CREATE UNIQUE INDEX IF NOT EXISTS idx_about_groups_name "
                       "ON about_groups(user_id, character_id, skill, name COLLATE NOCASE)")

# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------


def data_dir(workspace_path: Path) -> Path:
    return workspace_path / DATA_DIR


def data_db_path(workspace_path: Path) -> Path:
    # data.db lives under the consolidated db/ folder; media blobs stay under data/.
    return workspace_path / DB_DIR / DATA_DB_FILENAME


def media_dir(workspace_path: Path) -> Path:
    return data_dir(workspace_path) / MEDIA_DIR


# ---------------------------------------------------------------------------
# Initialization
# ---------------------------------------------------------------------------


def _migrate_channels_agent_id_to_character_id(conn: sqlite3.Connection) -> None:
    """Rename legacy ``agent_id`` column on channels (Phase 4: character entity).

    Fresh installs create ``character_id`` directly; existing workspaces keep data
    via SQLite ``RENAME COLUMN`` (3.25+).
    """
    cols = {str(row[1]) for row in conn.execute("PRAGMA table_info(channels)")}
    if "character_id" in cols:
        return
    if "agent_id" in cols:
        conn.execute("ALTER TABLE channels RENAME COLUMN agent_id TO character_id")


def _group_names_within_a_skill(conn: sqlite3.Connection) -> None:
    """A group's name is used once within a skill: the index, made after the column. One made before the groups had a
    skill is made anew. It keeps its name, so an older version finds it there and still opens the database when two
    skills use one name."""
    made = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'index' AND name = 'idx_about_groups_name'").fetchone()
    if made is not None and "skill" not in str(made[0]):
        conn.execute("DROP INDEX IF EXISTS idx_about_groups_name")
    conn.execute(_ABOUT_GROUPS_INDEX)


def ensure_data_db(workspace_path: Path) -> None:
    """Create data.db, upgrade tables, seed defaults (sync, idempotent)."""
    key = str(workspace_path.resolve())
    if key in _initialized:
        return
    with first_open_lock(data_db_path(workspace_path)):  # two first opens at once (db.first_open_lock)
        if key in _initialized:
            return
        _set_up_data_db(workspace_path, key)


def _set_up_data_db(workspace_path: Path, key: str) -> None:
    data_dir(workspace_path).mkdir(parents=True, exist_ok=True)
    media_dir(workspace_path).mkdir(parents=True, exist_ok=True)
    # data.db now lives under db/, not data/ — ensure that folder exists too.
    data_db_path(workspace_path).parent.mkdir(parents=True, exist_ok=True)

    db = str(data_db_path(workspace_path))
    with opened(db) as conn:
        use_wal(conn)
        # SQLite needs foreign_keys=ON per-connection; without it the
        # ON DELETE CASCADE on message_attachments(message_pk) is a no-op.
        # Other connections (see conversation_channel.delete_channel) still
        # delete attachments manually rather than rely on the cascade so
        # they remain correct even without this pragma.
        conn.execute("PRAGMA foreign_keys = ON")
        # The skill uses' first rows are made with the table, and only then (read before it is there)
        uses_are_new = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'skill_uses'"
                                    ).fetchone() is None
        for ddl in _DDL:
            conn.execute(ddl)

        # Must run before ADD COLUMN logic so we never end up with both names.
        try:
            _migrate_channels_agent_id_to_character_id(conn)
        except sqlite3.OperationalError as exc:
            # Very old SQLite without RENAME COLUMN — surface a clear error.
            log.error(
                "channels migration failed (need SQLite 3.25+ for RENAME COLUMN)",
                error=str(exc),
            )
            raise

        # workspace.db's one way, which takes a column another process added meanwhile (a bare ALTER failed on it)
        add_missing_columns(conn, _EXPECTED_COLUMNS)
        # One chat user per person (Permissions phase 3); made after the column, which an old data.db lacks
        conn.execute(_USERS_PERSON_INDEX)
        _group_names_within_a_skill(conn)
        # Ground B, phase 8: the marks from before move into the one mark of what Hiro says, once
        from .said import move_old_marks

        moved = move_old_marks(conn)
        if moved:
            log.info(f"Chat: {moved} message mark(s) moved into the one mark of what Hiro says", moved=moved)
        # Ground B, phase 10: each message's one delivery state becomes its one place, once
        from .reply_delivery import places_for_old_states

        placed = places_for_old_states(conn)
        if placed:
            log.info(f"Chat: {placed} message delivery state(s) became one place each", placed=placed)
        # Ground B, phase 10: the conversations the hourly memory sweep would have saved get their save job, once
        from .memory_ingest_cursor import saves_for_pending

        saves = saves_for_pending(conn, utc_iso(utc_now().replace(microsecond=0)))
        if saves:
            log.info(f"Memory: {saves} conversation(s) with turns not yet saved get their save job", saves=saves)

        # Mind B, phase 9: the facts and items kept before the person's days were counted get their count, once
        from .person_memory import count_old_days

        counted = count_old_days(conn)
        if counted:
            log.info(f"Memory: {counted} remembered thing(s) kept before days were counted get their count",
                     counted=counted)

        # Each skill a message was marked with before the uses had a table becomes a use that went quiet, once: a
        # skill's last use stays known. The marks stay on their messages, unread
        if uses_are_new:
            from .skill_uses import uses_from_marks

            made = uses_from_marks(conn)
            if made:
                log.info(f"Skills: {made} use(s) marked on messages kept in the skills' record", made=made)

        conn.commit()

        _seed_defaults(conn, workspace_path)

    from hirocli.domain.conversation_channel_photo import seed_min_id_channel_thumbnail_if_missing

    seed_min_id_channel_thumbnail_if_missing(workspace_path)

    _initialized.add(key)
    log.info("Data store initialized", path=db)


def _seed_defaults(conn: sqlite3.Connection, workspace_path: Path) -> None:
    """Create default user and default channel if they don't exist."""
    from .character import default_character_id

    now = utc_iso(utc_now())
    # Before the first write: seeding the characters copies folders and writes workspace.db, and data.db would stay
    # locked for writes all that time.
    character_id = default_character_id(workspace_path)

    # Default user
    conn.execute(
        "INSERT OR IGNORE INTO users (name, created_at) VALUES (?, ?)",
        (_DEFAULT_USER_NAME, now),
    )

    user_row = conn.execute(
        "SELECT id FROM users WHERE name = ?", (_DEFAULT_USER_NAME,)
    ).fetchone()
    user_id = user_row[0]

    # Default channel — linked to default user and default character (slug in workspace.db index)
    conn.execute(
        """
        INSERT OR IGNORE INTO channels (name, type, character_id, user_id, description, created_at)
        VALUES (?, 'direct', ?, ?, '', ?)
        """,
        (_DEFAULT_CHANNEL_NAME, character_id, user_id, now),
    )
    conn.commit()


@contextmanager
def writing(workspace_path: Path) -> Iterator[sqlite3.Connection]:
    """One write on a message's path (the person's first chat user and conversation, the message's save, its turn's
    marks, the reply's save and its delivery states): its turn, then data.db with the longer wait; committed, and the
    connection closed. A turn that doesn't come within the wait is :class:`Busy`, as SQLite's own wait running out
    is "database is locked": ``hiro_commons.sqlite.busy`` reads both. Never taken inside itself."""
    ensure_data_db(workspace_path)
    if not _writes.acquire(timeout=WRITE_WAIT_S):
        raise Busy(f"data.db's writers' turn didn't come in {WRITE_WAIT_S:g} s")
    try:
        with opened(data_db_path(workspace_path), timeout=WRITE_WAIT_S) as conn:
            yield conn
    finally:
        _writes.release()


def get_default_user_id(workspace_path: Path) -> int:
    """Return the seeded default user id."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        row = conn.execute(
            "SELECT id FROM users WHERE name = ?",
            (_DEFAULT_USER_NAME,),
        ).fetchone()
        if row is None:
            raise RuntimeError("Default user is missing from data.db")
        return int(row[0])


def chat_user_id(workspace_path: Path, person_id: str, *, owner: bool) -> int:
    """The chat user Hiro keeps for a person (Permissions phase 3): their conversations and memory group are keyed by
    its id, so each person has their own.

    The first owner to talk takes the seeded user, which holds every conversation and memory made before phase 3:
    they stay where they are, and are the owner's. Anyone else gets a chat user of their own the first time. ``""``
    (no family list yet: whoever talks is the owner) is the seeded user.
    """
    if not person_id:
        return get_default_user_id(workspace_path)
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        row = conn.execute("SELECT id FROM users WHERE person_id = ?", (person_id,)).fetchone()
    if row is not None:
        return int(row[0])
    # A person's first message makes their chat user, in the writers' turn: with the short wait and no turn, the lab's
    # Windows 11 dropped that message at admission while another writer held data.db (December 10, 2026)
    with writing(workspace_path) as conn:
        row = conn.execute("SELECT id FROM users WHERE person_id = ?", (person_id,)).fetchone()
        if row is not None:
            return int(row[0])  # another message of theirs made it meanwhile
        if owner:
            # Only while the seeded user is nobody's: a second owner gets a chat user of their own
            claimed = conn.execute(
                "UPDATE users SET person_id = ? WHERE name = ? AND person_id = ''", (person_id, _DEFAULT_USER_NAME)
            ).rowcount
            if claimed:
                conn.commit()
                log.info("Conversations: the owner's chat user is now their person's", person_id=person_id)
                seeded = conn.execute("SELECT id FROM users WHERE name = ?", (_DEFAULT_USER_NAME,)).fetchone()
                return int(seeded[0])
        conn.execute(
            "INSERT OR IGNORE INTO users (name, created_at, person_id) VALUES (?, ?, ?)",
            (f"person:{person_id}", utc_iso(utc_now()), person_id),
        )
        conn.commit()
        row = conn.execute("SELECT id FROM users WHERE person_id = ?", (person_id,)).fetchone()
        if row is None:
            raise RuntimeError(f"The chat user for person {person_id} is missing after it was made")
        return int(row[0])


def chat_user_of(workspace_path: Path, person_id: str, *, owner: bool) -> int | None:
    """The chat user a person has, None when they never talked to Hiro: a read, which makes and claims nothing
    (:func:`chat_user_id` does). ``owner`` is for the first owner: while the seeded user is nobody's, it is theirs."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        row = conn.execute("SELECT id FROM users WHERE person_id = ?", (person_id,)).fetchone() if person_id else None
        if row is None and (owner or not person_id):
            row = conn.execute("SELECT id FROM users WHERE name = ? AND person_id = ''",
                               (_DEFAULT_USER_NAME,)).fetchone()
        return int(row[0]) if row else None


def person_of_chat_user(workspace_path: Path, user_id: int) -> str:
    """The person a chat user is, "" when it is nobody's yet (the seeded user before its owner talks)."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        row = conn.execute("SELECT person_id FROM users WHERE id = ?", (user_id,)).fetchone()
        return str(row[0]) if row else ""


def json_keys_set(column: str, patch: dict[str, Any]) -> tuple[str, list[Any]]:
    """An SQL expression that sets ``patch``'s top-level keys in a JSON object column, in the one statement that
    writes it, and its values. Ground B, phase 6: the details were read, changed and written back, so two writers at
    once could lose a field. Details that aren't a JSON object start again from an empty one, as before."""
    # Nested CASE: json_type raises on text that isn't JSON, and a CASE reads only the branch it takes
    base = (f"CASE WHEN json_valid({column}) THEN CASE WHEN json_type({column}) = 'object' THEN {column} ELSE '{{}}' END "
            "ELSE '{}' END")
    paths = ", ".join("?, json(?)" for _ in patch)
    values: list[Any] = []
    for key, value in patch.items():
        # A JSON path can't name a key holding a quote or a backslash on every SQLite: Simone's 3.45 refuses the
        # escape the PC's 3.50 takes. Every key here is one of the code's own names, so such a key is a mistake.
        if '"' in key or "\\" in key:
            raise ValueError(f"A details key can't hold a quote or a backslash: {key!r}")
        values += ['$."' + key + '"', json.dumps(value, ensure_ascii=False, separators=(",", ":"))]
    return f"json_set({base}, {paths})", values
