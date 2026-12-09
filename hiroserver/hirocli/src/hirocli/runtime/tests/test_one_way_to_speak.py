"""Only the one way to speak keeps a message Hiro sends or hands one to a channel (Ground B, phase 8).

Each door is listed with the modules allowed to use it: the one way itself (``runtime/speak.py``), and the send lines
(``runtime/outbound_pipeline.py``), the only way a message reaches a person (Ground B, phase 10). A new writer fails here, by name, until it says
what it says through ``speak``.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # src/hirocli

DOORS: dict[str, tuple[str, set[str]]] = {
    "keeping a message in a conversation": (
        r"\bsave_message\s*\(",
        {"domain/message_store.py", "runtime/speak.py"},
    ),
    "a WhatsApp send": (
        r"\bWHATSAPP_CALL_SEND\b",
        {"runtime/outbound_pipeline.py"},
    ),
    # Ground B, phase 10: only a channel's send line hands a person a message
    "handing a message to a channel": (
        r"\.hand_over\s*\(",
        {"runtime/outbound_pipeline.py"},
    ),
    "a reply's frame": (
        r"\b_build_reply_envelope\s*\(",
        {"runtime/graph_event_subscriber.py", "runtime/speak.py", "runtime/outbound_pipeline.py"},
    ),
    "writing Hiro's copy outside a turn": (r"\b(add_sent_message|aupdate_state)\s*\(", set()),
}


def _sources() -> list[tuple[str, str]]:
    found = []
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT).as_posix()
        if "/tests/" in f"/{rel}" or path.name.startswith("test_") or path.name == "conftest.py":
            continue
        found.append((rel, path.read_text(encoding="utf-8")))
    return found


def test_only_the_one_way_keeps_or_sends_what_hiro_says() -> None:
    outside: list[str] = []
    for rel, text in _sources():
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        for door, (pattern, allowed) in DOORS.items():
            if rel not in allowed and re.search(pattern, code):
                outside.append(f"{rel}: {door}")
    assert outside == [], "Hiro speaks outside the one way (go through runtime/speak.py):\n" + "\n".join(outside)


def test_every_door_is_found_where_it_is_allowed() -> None:
    """The patterns still match the code they guard: a renamed call would let a second way in unseen."""
    sources = dict(_sources())
    for door, (pattern, allowed) in DOORS.items():
        for rel in allowed:
            assert re.search(pattern, sources[rel]), f"{door}: no longer found in {rel}"


def test_every_kind_is_declared_once_and_every_asker_names_one() -> None:
    from hirocli.domain.said import KINDS
    from hirocli.runtime.event_hub import KINDS as EVENT_KINDS
    from hirocli.runtime.event_hub import DELIVERY

    assert len(KINDS) == len({k.name for k in KINDS.values()})
    for event_kind in EVENT_KINDS:
        if event_kind.route == DELIVERY:
            assert event_kind.says in KINDS, f"{event_kind.name} says no declared kind"
