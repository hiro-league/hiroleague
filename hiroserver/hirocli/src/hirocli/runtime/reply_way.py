"""How the reply to one message goes, in text or voice, by the setting of the person who wrote it.

The setting is ``domain/reply_ways.py``'s: the person's own, else the house's. What the channel can do is held here:
on WhatsApp a voice can go alone, and the channel's own "Reply with voice notes" off means no voice there; everywhere
else the words always show, with their voice beside them. Whether a voice can be made at all is the voice step's to
say (``agent_graph/nodes/tts.py``): with none, the words go.
"""

from __future__ import annotations

from pathlib import Path

from hiro_channel_sdk.constants import CONTENT_TYPE_AUDIO
from hiro_channel_sdk.models import UnifiedMessage

from ..domain.channel_config import load_channel_config
from ..domain.people import get_person
from ..domain.preferences import WorkspacePreferences
from ..domain.reply_ways import ReplyAs, reply_as
from .chat_writer import PERSON_ID_METADATA_KEY
from .whatsapp_for_extensions import WHATSAPP_CHANNEL


def reply_goes(workspace_path: Path, msg: UnifiedMessage, prefs: WorkspacePreferences) -> ReplyAs:
    """How the reply to ``msg`` goes (blocking: it reads the person and the channel's settings)."""
    person_id = str((msg.routing.metadata or {}).get(PERSON_ID_METADATA_KEY) or "")
    person = get_person(workspace_path, person_id) if person_id else None
    way = (person.replies_with if person is not None else "") or prefs.voice.replies_with
    goes = reply_as(way, to_voice=any(item.content_type == CONTENT_TYPE_AUDIO for item in msg.content))
    if msg.routing.channel != WHATSAPP_CHANNEL:
        return ReplyAs(voice=goes.voice)
    if goes.voice and not _whatsapp_speaks(workspace_path):
        return ReplyAs(voice=False)
    return goes


def _whatsapp_speaks(workspace_path: Path) -> bool:
    """The WhatsApp channel's "Reply with voice notes", on unless switched off."""
    config = load_channel_config(workspace_path, WHATSAPP_CHANNEL)
    return config is None or config.config.get("audio_out", True) is not False


__all__ = ["reply_goes"]
