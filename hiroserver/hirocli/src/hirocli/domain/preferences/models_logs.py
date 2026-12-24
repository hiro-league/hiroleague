"""The logs (``prefs.logs``; Hiro Row 1 - Ground B, phase 4): whether the family's words stay in them, and how big
their folder may grow. The owner's to change, in Preferences › General › Logs.

- ``keep_conversation_text``: off, a log line names a message by its id, its kind and its size, and the pages that
  show conversations (Graph Runs, Stories) read the words from the chat when they are opened; on, the lines, the
  Graph Runs record and the memory traces keep them as well. Off for a new house; a house whose preferences were
  saved before the setting existed keeps them, as it did (``WorkspacePreferences._keep_words_of_a_house``).
- ``folder_limit_mb``: the core's logs folder never grows past it. Past it, the oldest whole files go first, across
  every part's logs, so every part keeps the same days (hiro_commons.logging_foundation.daily.limit).
- ``langsmith``: each AI call's trace (its prompt, its answer, its steps) goes to the owner's own LangSmith account
  (runtime/ai_traces.py). Off until the owner turns it on: it takes the family's words out of the house. Its switch
  saves at once with its own route (routes/langsmith.py), so the page's Save leaves it out.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from .defaults import pref_field

DEFAULT_FOLDER_LIMIT_MB = 2048
LEAST_FOLDER_LIMIT_MB = 50


class LogsPreferences(BaseModel):
    """What the core's logs keep."""

    keep_conversation_text: bool = Field(
        default=False,
        title="Keep conversation text in logs and diagnostics",
        description="Off, the logs, Graph Runs and the memory traces name each message by its size; Graph Runs and "
                    "Stories read its words from the chat when you open them. On, they keep the words too.",
    )
    folder_limit_mb: int = Field(
        default=DEFAULT_FOLDER_LIMIT_MB,
        ge=LEAST_FOLDER_LIMIT_MB,
        le=1_000_000,
        title="Logs folder size limit (MB)",
        description="Past it, the oldest days of every part's logs are deleted first. Today's are always kept.",
    )
    langsmith: bool = pref_field(
        save_skip=True,
        default=False,
        title="Send AI traces to LangSmith",
        description="Each AI call's prompt, answer and steps go to your own LangSmith account.",
    )
