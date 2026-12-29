"""WhatsApp channel configuration schema (design §5.1).

Declares the channel's config keys as a pydantic model. ``model_json_schema()`` is
shipped to the server at registration (``ChannelInfo.config_schema``) so the server
can validate config writes and the admin UI can render the settings form
generically — the server never imports this module (plugins run in isolated envs).

This model is the single source of truth for *what keys exist*; the running plugin
still reads the pushed config dict directly (see ``plugin.on_configure``), so a
value stored before a schema field existed is tolerated.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class WhatsAppChannelConfig(BaseModel):
    """Editable configuration for the WhatsApp channel."""

    # extra="forbid" ⇒ the JSON Schema sets additionalProperties:false, so the
    # server rejects a typo'd/unknown config key at write time.
    model_config = ConfigDict(extra="forbid")

    owner_number: str | None = Field(
        default=None,
        title="Owner number",
        description=(
            "Read no more: who may write to Hiro is the people on People whose roles may talk to it "
            "(Permissions phase 3). Kept so settings saved before still load."
        ),
    )
    allowed_senders: list[str] = Field(
        default_factory=list,
        title="Allowed senders",
        description=(
            "Set by the core at each start, and when people or roles change: the numbers of the people who may "
            "talk to Hiro. A value saved here is replaced (Permissions phase 3)."
        ),
    )
    send_read_receipts: bool = Field(
        default=True,
        title="Send read receipts",
        description="Show blue ticks when the assistant reads an incoming message.",
    )
    audio_in: bool = Field(
        default=True,
        title="Accept voice notes",
        description="Transcribe inbound WhatsApp voice notes and pass them to the agent.",
    )
    audio_out: bool = Field(
        default=True,
        title="Reply with voice notes",
        description="When the character speaks (TTS ran), also send a WhatsApp voice note.",
    )
    default_character_id: str | None = Field(
        default=None,
        title="Default character",
        description="Character for new conversations (default: the workspace default).",
        # The admin's form leaves it out while this feature is off in the core's feature ledger
        json_schema_extra={"feature": "characters"},
    )
    default_channel: str | None = Field(
        default=None,
        title="Default conversation",
        description="Conversation the owner's messages route to (default: General).",
    )
    whatsmeow_log_level: Literal["", "INFO", "DEBUG"] = Field(
        default="",
        title="WhatsApp library log level",
        description=(
            "Writes the WhatsApp library's own lines (whatsmeow: what it encrypts, sends and gets back) into this "
            "channel's log, to find out why a message isn't delivered. Takes effect at the next Reconnect. Empty: "
            "its warnings only."
        ),
    )
    session_db_path: str | None = Field(
        default=None,
        title="Session database path",
        description=(
            "Where the WhatsApp link session is stored. Default: under the workspace "
            "(<workspace>/channels/whatsapp/session.db)."
        ),
    )
