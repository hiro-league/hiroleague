"""What the decision model reads beside the words it picks a feeling for (Hiro Row 1 - Body, phase 10): who the
character is, who the person is, and the conversation so far. A feeling read from one message alone can't tell what
a "yes" or an "ok" answers (Michel, Dec 18, 2026).

Everything here is already kept, so reading it adds no wait: the character's name, description and personality
prompt (``characters/<id>/character.json``; its backstory stays out), the person's name and roles from the family
list, and the chat's last messages as they read in it. Memories and knowledge stay out: they are searched while the
reaction runs, and waiting for them would hold it back.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from hiro_commons.sqlite import opened

# How many of the chat's messages before the new one the decision model reads
HISTORY = 10


@dataclass(frozen=True)
class FeelingContext:
    """Who is who, and the conversation before the words a feeling is picked for: each turn ``(is_person, words)``,
    oldest first."""

    hiro: str = "Hiro"
    description: str = ""
    personality: str = ""
    person: str = ""
    roles: tuple[str, ...] = ()
    turns: tuple[tuple[bool, str], ...] = field(default_factory=tuple)

    def about(self) -> str:
        """The lines that say who the character and the person are, for the request's instructions. Pure."""
        lines: list[str] = []
        if self.description:
            lines.append(f"{self.hiro}: {self.description}")
        if self.personality:
            lines.append(f"How {self.hiro} is: {self.personality}")
        if self.person and self.roles:
            lines.append(f"{self.person} is the house's {' and '.join(r.lower() for r in self.roles)}.")
        return "\n".join(lines)


def context_of(workspace_path: Path, *, conversation_id: int | None, user_id: int | None, character_id: str,
               leave_out: str = "", before: int | None = None, user_name: str = "") -> FeelingContext:
    """The context of a feeling picked in a conversation (blocking): ``leave_out`` is the external id of the message
    being judged, read on its own, and ``before`` the row the conversation is read up to (the reply whose feeling is
    picked, kept already); ``user_name`` is what the owner's own chat user is called (``memory.user_name``);
    with no ``user_id``, the conversation's own person. A part nobody set is left out: the pick goes on with less."""
    from ...domain.character import load_character_from_disk
    from ...domain.data_store import data_db_path, ensure_data_db, person_of_chat_user
    from ...domain.memory import speaker_name
    from ...domain.people import get_person, get_role

    character = load_character_from_disk(workspace_path, character_id) if character_id else None
    hiro = (character.name if character else "") or "Hiro"
    person, roles = "", ()
    if user_id is None and conversation_id is not None:
        ensure_data_db(workspace_path)
        with opened(str(data_db_path(workspace_path))) as conn:
            row = conn.execute("SELECT user_id FROM channels WHERE id = ?", (conversation_id,)).fetchone()
        user_id = int(row[0]) if row and row[0] is not None else None
    if user_id is not None:
        person = speaker_name(workspace_path, user_id, user_name)
        found = get_person(workspace_path, pid) if (pid := person_of_chat_user(workspace_path, user_id)) else None
        if found is not None:
            person = person or found.hiro_calls_them
            roles = tuple(r.name for rid in found.role_ids if (r := get_role(workspace_path, rid)) is not None)
    turns: list[tuple[bool, str]] = []
    if conversation_id is not None:
        ensure_data_db(workspace_path)
        with opened(str(data_db_path(workspace_path))) as conn:
            rows = conn.execute(
                "SELECT sender_type, body FROM messages WHERE channel_id = ? AND external_id != ? "
                "AND (? IS NULL OR id < ?) ORDER BY id DESC LIMIT ?",
                (conversation_id, leave_out, before, before, HISTORY),
            ).fetchall()
        turns = [(sender == "user", body.strip()) for sender, body in reversed(rows) if (body or "").strip()]
    return FeelingContext(hiro=hiro, description=(character.description if character else "").strip(),
                          personality=(character.prompt if character else "").strip(), person=person, roles=roles,
                          turns=tuple(turns))


__all__ = ["HISTORY", "FeelingContext", "context_of"]
