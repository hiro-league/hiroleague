"""A reply's change of state waits out a busy data.db (Ground B, phase 14).

On a slow Windows 10 under load, the message saves, the turns' marks and the delivery changes queued on data.db's write
lock, and a resend after a core kill failed on "database is locked" at Python's 5 s wait: the reply stayed unsent.
"""

from __future__ import annotations

import asyncio
import sqlite3
import threading
from datetime import timedelta
from pathlib import Path

from hiro_commons.timestamps import utc_now

from hirocli.domain.conversation_channel import min_channel_id
from hirocli.domain.data_store import data_db_path, ensure_data_db
from hirocli.domain.message_store import save_message
from hirocli.domain.reply_delivery import HANDED_OVER, WAITING, by_external_id, move, waiting


def test_a_change_of_state_waits_out_a_writer_longer_than_pythons_five_seconds(tmp_path: Path) -> None:
    ensure_data_db(tmp_path)
    row_id = asyncio.run(save_message(tmp_path, external_id="reply-1", channel_id=min_channel_id(tmp_path) or 0,
                                      sender_type="agent", sender_id="server", content_type="text", body="hi",
                                      metadata=waiting("echo", until=utc_now() + timedelta(minutes=10))))
    other = sqlite3.connect(str(data_db_path(tmp_path)), check_same_thread=False)
    other.execute("BEGIN IMMEDIATE")  # another writer holds the lock past Python's 5 s
    release = threading.Timer(8, other.commit)
    release.start()
    try:
        assert move(tmp_path, row_id, "echo", HANDED_OVER, from_state=WAITING)
    finally:
        release.join()
        other.close()
    row = by_external_id(tmp_path, "reply-1", "echo")
    assert row is not None and row.state == HANDED_OVER
