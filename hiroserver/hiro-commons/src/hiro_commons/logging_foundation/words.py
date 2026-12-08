"""The family's words in the logs: kept only when the owner keeps them (Hiro Row 1 - Ground B, phase 4).

What people say to Hiro, and what Hiro says back, live in the chat. A log line names a message by its id, its kind
and its size; its words ride along only while the core's owner keeps them (Preferences › General › Logs, "Keep
conversation text in logs and diagnostics": `logs.keep_conversation_text`).

- **One rule, by field name:** a field named for a person's words (`text_preview`, `content_hint`, `transcript`...)
  is written as its size, `"[42 chars]"`, unless the words are kept. The foundation applies it to every line it
  writes (line.fields_of), beside the secrets rule, and the core's log store applies it again to the lines other
  parts send it.
- **A sentence that would carry words** (a story's title) asks `shown(text)` itself.
- **Who keeps them:** a process that never says keeps them as it always did (an app, EvalHiro). The core's server
  follows its owner's choice (`keep()`, at start and on each change). The core's relays (the gateway, the channel
  plugins) keep none: the core logs each message once, with its words when the owner keeps them.
"""

from __future__ import annotations

from typing import Any

# A person's words: the core's message previews, the phone's fields, a transcript, a picture's description
FIELDS = frozenset({
    "text_preview", "content_hint", "preview", "transcript_preview", "description_preview", "query_preview",
    "text", "body", "content", "transcript", "prompt", "caption", "message_text",
})

_kept = True


def keep(kept: bool) -> None:
    """Keep the words in this process's lines (True) or write their size only (False)."""
    global _kept
    _kept = bool(kept)


def kept() -> bool:
    return _kept


def is_words(name: str) -> bool:
    return name.lower() in FIELDS


def size_of(value: Any) -> str:
    """What a line shows in place of words: their size (`"[42 chars]"`), or how many items a list or a dict held."""
    if value is None:
        return ""
    if isinstance(value, str):
        return f"[{len(value)} chars]"
    if isinstance(value, (list, tuple)):
        return f"[{len(value)} items]"
    if isinstance(value, dict):
        return f"[{len(value)} fields]"
    return f"[{len(str(value))} chars]"


def shown(text: Any) -> Any:
    """The words as they are when kept, else their size."""
    return text if _kept or text in (None, "") else size_of(text)


def hide_words(fields: dict[str, Any]) -> dict[str, Any]:
    """The fields with every field named for words written as its size, unless the words are kept."""
    if _kept:
        return fields
    return {k: (size_of(v) if is_words(k) and v not in (None, "") else v) for k, v in fields.items()}
