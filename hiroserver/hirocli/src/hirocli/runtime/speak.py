"""One way for Hiro to speak (Ground B, phase 8): every message Hiro sends a person goes through here.

Whoever asks (the turn's reply, a reply that never ran, the missed-messages notice, Delivery's reminders, check-ins and
part notices, an app's message through ``notify``, the owner's voice try) hands over one shape, :class:`Saying` ("What
Hiro says"), and names one of the declared :data:`KINDS`. This module then:

1. **Stops a second copy:** a sending id kept already is not kept or sent again.
2. **Words it** in the character's voice when the kind can be worded and the asker gave an instruction (one AI call,
   spent under the kind's use for the person). When the character can't write, the plain words go; with none, nothing
   is kept or sent. **Its feeling** (Hiro Row 1 - Body) is the one the mind named beside the words, or, when the owner
   chose the decision model (``prefs.feelings.way``), the one the feeling picker picks from words the character wrote
   (``services/feelings/picker.py``): once the message has gone, within its time limit, then added to its row, so
   it never holds or fails the message. Either may name a
   sign for the strip above the face, and an action on the face (laughing): each stays only when the chat's last few
   messages carried none of its kind, and the decision model isn't even asked for one that couldn't stay; a kept
   action brings its own sign (``services/face/rare.py``, ``prefs.feelings.strip_every`` and ``action_every``).
   Each part that doesn't show keeps its reason beside the expression (``NOT_SHOWN_KEY``), which the admin's chat
   page says in words (phase 12).
3. **Keeps it** in the person's conversation before it leaves, with one mark (:data:`SAID_KEY`: its kind, who asked,
   what about, Mind B's stamp) and a place for each way it goes out, each waiting (``domain/reply_delivery.py``,
   Ground B phase 10). A keep that fails is an ERROR: the message still goes, once.
4. **Hands each place to its send line** (``outbound_pipeline.py``) and waits for its first answer: the channel the
   person wrote on (a reply: its frame goes on the line), the device app's chat, WhatsApp (the switchboard decides
   whether a send is real here). A place that can't go now waits, and the outbox (``outbox.py``) sends it again until
   its trying time ends (a reply's answer window; else ``chat.trying_hours``); a WhatsApp place of a kind that
   doesn't wait ends refused, so its asker hears so now.
5. **Tells open pages** the conversation changed.

Only this module keeps a message Hiro sends, and only the send lines hand one to a channel.
``runtime/tests/test_one_way_to_speak.py`` lists the doors and refuses any other caller.

Each turn reads its history from the chat: :func:`in_history` says which of Hiro's messages it shows, and the label of
one that wasn't a reply ("a reminder, Today 8:00 AM"); memory reads the chat by the same rule.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from datetime import datetime, timedelta

from hiro_channel_sdk.models import UnifiedMessage
from hiro_commons import switchboard, tasks
from hiro_commons.constants.domain import MANDATORY_CHANNEL_NAME
from hiro_commons.log import Logger
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_now

from ..domain import reply_delivery
from ..domain.expression import (
    ACTION_PART,
    BY_MODEL,
    EXPRESSION_KEY,
    FEELING_PART,
    NOT_SHOWN_KEY,
    REPLY_PARTS,
    SIGN_PART,
    WHY_ACTION_HAS_ONE,
    WHY_CHARACTER_OFF,
    WHY_FAILED,
    WHY_LATELY,
    WHY_MIND_NONE,
    WHY_NONE,
    WHY_OFF,
    WHY_PLAIN,
    not_shown,
    switched,
    why_not,
)
from ..domain.message_marks import REPLY_TO_KEY
from ..domain.said import (
    APP,
    APP_MESSAGE,
    CHECK_IN,
    KINDS,
    MISSED_NOTICE,
    NEVER_RAN,
    PART_STATE,
    REMINDER,
    REPLY,
    SAID_KEY,
    STARTED,
    TO_ALWAYS,
    VOICE_TRY,
    WHATSAPP,
    WRITTEN_ON,
    Kind,
)
from ..domain.preferences.models_feelings import WAY_MODEL
from ..services.ai_ask.gate import spending
from .link_cards import ToMake, to_make

if TYPE_CHECKING:
    from .server_context import ServerContext

log = Logger.get("SPEAK")

EmitOutbound = Callable[[UnifiedMessage], Awaitable[None]]

@dataclass
class Saying:
    """What Hiro says: the one shape every asker hands over.

    ``for_person`` is the person's id ("" = the owner). ``conversation_id`` is where a reply is kept (the one the
    person wrote in); for the rest the one way finds the person's own conversation. ``words`` are sent as written, or
    what goes when the character can't write; ``instruction`` is what the character is asked to say. ``answers`` is
    the person's message a reply answers. ``details`` are more of the row's metadata (a reply's run record)."""

    kind: str
    for_person: str = ""
    by: str = ""
    words: str = ""
    instruction: str = ""
    sending_id: str = ""
    conversation_id: int | None = None
    answers: UnifiedMessage | None = None
    media: Mapping[str, Any] = field(default_factory=dict)
    about: str = ""
    why: str = ""
    stamp: Mapping[str, Any] | None = None
    code: str = ""
    whatsapp: bool = True  # False: no WhatsApp copy
    whatsapp_from: datetime | None = None  # the WhatsApp copy goes no sooner (the end of quiet hours, for a notice)
    to_number: str = ""  # a number nobody in the family list has (whatsapp.send): sent, never kept
    details: Mapping[str, Any] = field(default_factory=dict)
    # The feeling the character named beside words it wrote (Hiro Row 1 - Body: a reply's answer, a wake's
    # decision), as ``domain/expression.py`` keeps it; None for words it didn't write or a character whose feelings
    # are off. A kind the character words here gets its feeling from that wording instead.
    expression: Mapping[str, Any] | None = None
    # The character wrote ``words`` (a reply's answer, a wake's message): when a decision model picks feelings, it
    # picks theirs (phase 5). A kind the character words here is known to be written by it.
    by_character: bool = False
    answers_text: str = ""  # a reply: the person's words it answers, which the picker reads with it
    # A reply that quotes an earlier message of the person's (``domain/message_marks.py``)
    reply_to: Mapping[str, Any] | None = None
    # A reply on WhatsApp whose voice stands for its words: kept, and held until its voice goes or can't
    # (``Spoken.held``; its asker lets it go)
    voice_alone: bool = False


@dataclass
class Spoken:
    """What happened: kept (and its row), where it reached, the WhatsApp copy's state, the words that went, whether
    the character wrote them, and words for a person when it wasn't sent."""

    sending_id: str
    kept: bool = False
    row_id: int | None = None
    sent_to: list[str] = field(default_factory=list)
    whatsapp: str = ""
    words: str = ""
    worded: bool = False
    # The feeling kept with it, and carried in its frames; one a decision model picks comes once the message is sent
    # (``feeling``, the task that picks and keeps it), and no frame carries it
    expression: dict[str, Any] | None = None
    feeling: asyncio.Task[None] | None = None
    # Why each part of it that doesn't show doesn't (Hiro Row 1 - Body, phase 12), kept with it; carried in no frame
    not_shown: dict[str, dict[str, Any]] = field(default_factory=dict)
    already: bool = False
    held: UnifiedMessage | None = None  # a reply's frame, not sent: it waits for its voice (``Saying.voice_alone``)
    waits_for_card: bool = False  # the WhatsApp copy goes in a few seconds, with its link's card
    name: str = ""
    number: str = ""
    error: str = ""
    error_code: str = ""  # the WhatsApp plugin's reason, when it wasn't sent there

    @property
    def sent(self) -> bool:
        return self.already or bool(self.sent_to) or self.whatsapp == reply_delivery.WAITING


class NotWorded(RuntimeError):
    """The character couldn't write it, and there are no plain words to send instead."""


__all__ = ["APP_MESSAGE", "CHECK_IN", "MISSED_NOTICE", "NEVER_RAN", "PART_STATE", "REMINDER", "REPLY", "STARTED",
           "VOICE_TRY", "NotWorded", "Saying", "Spoken", "speak"]

# The channels a place goes out on, by the way out it is
_WHATSAPP_CHANNEL = "whatsapp"


def kind_of(name: str) -> Kind:
    try:
        return KINDS[name]
    except KeyError:
        raise ValueError(f"No kind of message is called {name!r} (one of: {', '.join(KINDS)})") from None


def mark(saying: Saying, kind: Kind) -> dict[str, Any]:
    """The one mark a kept message carries."""
    said: dict[str, Any] = {"kind": kind.name, "by": saying.by or kind.by}
    if kind.started:
        said["started"] = True  # the admin's chat shows the mark of what Hiro started; the gate counts these kinds
    for key, value in (("about", saying.about), ("why", saying.why), ("code", saying.code)):
        if value:
            said[key] = value
    if saying.stamp:
        said["stamp"] = dict(saying.stamp)
    return said


def _kept_already(workspace_path: Path, sending_id: str) -> bool:
    """Whether a message with this sending id is kept in a conversation already (blocking)."""
    from ..domain.data_store import data_db_path, ensure_data_db

    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        return conn.execute("SELECT 1 FROM messages WHERE external_id = ?", (sending_id,)).fetchone() is not None


@dataclass(frozen=True)
class _Where:
    conversation_id: int | None
    name: str  # what Hiro calls them
    number: str  # the WhatsApp number this kind goes to, "" for none


def _digits(number: str) -> str:
    return "".join(ch for ch in (number or "") if ch.isdigit())


def _where(workspace_path: Path, saying: Saying, kind: Kind) -> _Where:
    """The person's conversation, what Hiro calls them and the number this kind goes to (blocking)."""
    from ..domain.conversation_channel import person_conversation
    from ..domain.people import get_person, list_people
    from ..domain.talkers import chat_user_for, owner_person

    people = list_people(workspace_path)
    if saying.to_number:
        person = next((p for p in people if p.whatsapp and _digits(p.whatsapp) == _digits(saying.to_number)), None)
        if person is None:  # nobody in the family list: sent, never kept
            return _Where(None, saying.to_number, _digits(saying.to_number))
    else:
        person = get_person(workspace_path, saying.for_person) if saying.for_person else owner_person(people)
    conversation_id = saying.conversation_id
    if conversation_id is None:
        user_id = chat_user_for(workspace_path, person, people)
        conversation_id = int(person_conversation(workspace_path, user_id).id) if user_id is not None else None
    if person is None:
        return _Where(conversation_id, "you", "")
    wants = kind.whatsapp_to == TO_ALWAYS or person.whatsapp_reminders
    return _Where(conversation_id, person.hiro_calls_them, _digits(person.whatsapp) if wants else "")


async def speak(ctx: ServerContext, saying: Saying, emit: EmitOutbound | None = None) -> Spoken:
    """Word, keep and send one message (see the module). Raises :class:`NotWorded` when the character couldn't write
    it and there are no plain words; ``ValueError`` for an unknown kind."""
    kind = kind_of(saying.kind)
    path = Path(ctx.workspace_path)
    saying.sending_id = saying.sending_id or f"said-{uuid.uuid4()}"
    out = Spoken(sending_id=saying.sending_id)
    if await asyncio.to_thread(_kept_already, path, saying.sending_id):
        log.info(f"Speak: {kind.name} already sent — not sent again", sending_id=saying.sending_id)
        out.already = out.kept = True
        return out
    where = await asyncio.to_thread(_where, path, saying, kind)
    out.name = where.name
    number = where.number if WHATSAPP in kind.ways and saying.whatsapp else ""
    to_app = APP in kind.ways and where.conversation_id is not None
    if WRITTEN_ON not in kind.ways and not number and not to_app:
        # A fix (Ground B, phase 8's design): the person has no way out this kind uses (an app's message to someone
        # with no WhatsApp number), so nothing is worded, kept or sent. Kept, it read in Hiro's next turn as said.
        if kind.ways == (WHATSAPP,) and saying.whatsapp:
            out.error = f"{where.name} has no WhatsApp number"
        return out
    out.words, out.worded, worded_feeling = await _words(ctx, saying, kind, where)
    felt = worded_feeling if out.worded else saying.expression
    reasons: dict[str, dict[str, Any]] = {}  # why a part doesn't show, for the words under the message (phase 12)
    picked_after = False
    if felt is None and out.words and _carries_feeling(kind):
        if not (out.worded or saying.by_character):
            reasons = _every_part(WHY_PLAIN)
        elif _prefs(ctx).feelings.way == WAY_MODEL:
            # A fix: the message waited for its feeling (about 0.7 s a reply). It goes first, and gets it after
            picked_after = True
        else:
            felt, reasons = await _picked(ctx, saying, kind, where, out.words)
    if not picked_after:
        await _express(ctx, out, felt, reasons, saying.conversation_id or where.conversation_id)
    if WRITTEN_ON not in kind.ways:
        number = _whatsapp_here(number, where.name, saying.sending_id)
    lines = getattr(ctx, "send_lines", None) if picked_after else None
    if lines is not None and (number or _answers_whatsapp(saying, kind)):
        lines.feeling_awaited(out.sending_id)  # the face follows its message on WhatsApp once both are there
    if WRITTEN_ON in kind.ways:
        await _reply(ctx, saying, kind, out, emit)
    else:
        await _send(ctx, saying, kind, where, out, number, to_app)
    if picked_after:
        out.feeling = tasks.keep(_feel_after(ctx, saying, kind, where, out), name=f"feeling-{out.sending_id}")
    return out


def _answers_whatsapp(saying: Saying, kind: Kind) -> bool:
    """Whether this is a reply on WhatsApp. Pure."""
    return WRITTEN_ON in kind.ways and saying.answers is not None \
        and saying.answers.routing.channel == _WHATSAPP_CHANNEL


async def _express(ctx: ServerContext, out: Spoken, felt: Mapping[str, Any] | None,
                   reasons: dict[str, dict[str, Any]], conversation_id: int | None, before: int | None = None) -> None:
    """What the message expresses and why a part of it doesn't show, written on ``out``: ``felt`` through the owner's
    switches, its rare parts kept rare. ``before`` is the message's own row, when it is kept already."""
    by_model = bool(felt) and felt.get("by") == BY_MODEL
    if felt:
        # The owner's switches, an experiment (Hiro Row 1 - Body, phase 10): the reply's feeling and its action
        switches = _prefs(ctx).feelings
        felt = switched(dict(felt), feeling=bool(switches.reply_feeling), action=bool(switches.reply_action))
        reasons = {**_switched_off(switches), **reasons}
    out.expression = dict(felt) if felt else None
    if out.expression and (out.expression.get("strip") or out.expression.get("action")):
        reasons.update(await _kept_rare(ctx, out.expression, conversation_id, out.sending_id, before))
    if reasons or out.expression:
        out.not_shown = not_shown(out.expression, reasons, REPLY_PARTS, WHY_NONE if by_model else WHY_MIND_NONE)


async def _feel_after(ctx: ServerContext, saying: Saying, kind: Kind, where: _Where, out: Spoken) -> None:
    """The feeling of a message that has gone, picked and added to its row: the chat page reads it at its next poll,
    and on WhatsApp the face follows. A message that couldn't be kept has nothing to add it to, and gets none."""
    from ..domain.message_store import patch_message_metadata

    try:
        if out.row_id is None:
            return
        felt, reasons = await _picked(ctx, saying, kind, where, out.words, before=out.row_id)
        await _express(ctx, out, felt, reasons, saying.conversation_id or where.conversation_id, out.row_id)
        patch = {key: dict(value) for key, value in ((EXPRESSION_KEY, out.expression), (NOT_SHOWN_KEY, out.not_shown))
                 if value}
        await patch_message_metadata(Path(ctx.workspace_path), out.row_id, patch)
    finally:  # whatever happened to its row, the face stops waiting; a failure is logged by tasks.keep
        lines = getattr(ctx, "send_lines", None)
        if lines is not None:
            lines.feeling_picked(out.sending_id, out.expression)


async def _send(ctx: ServerContext, saying: Saying, kind: Kind, where: _Where, out: Spoken, number: str,
                to_app: bool) -> None:
    """A message that isn't a reply: kept in the person's conversation, then handed to the send line of each place it
    goes to. What came of it is written on ``out``."""
    path = Path(ctx.workspace_path)
    out.number = number
    body = _kept_words(out.words, saying.media)
    now = utc_now()
    until = now + timedelta(hours=int(_chat(ctx).trying_hours))
    text = out.words if body != out.words else ""
    places: dict[str, Any] = {}
    card = await _card_to_make(ctx, kind, out.words, where.conversation_id)
    # On WhatsApp the card is part of the message, which waits for it a few seconds (``runtime/link_cards.py``). A
    # picture or a voice note carries none, and one that waits for quiet hours to end has it by then
    held = card is not None and bool(number) and not saying.media and saying.whatsapp_from is None
    earliest = card.place_waits(now) if card is not None and held else saying.whatsapp_from
    if number:
        marked = f"{kind.whatsapp_mark}{out.words}" if kind.whatsapp_mark else text
        places[_WHATSAPP_CHANNEL] = reply_delivery.place(until=max(until, saying.whatsapp_from or until), to=number,
                                                         waits=kind.waits, earliest=earliest, text=marked, now=now)
    if to_app:
        places[MANDATORY_CHANNEL_NAME] = reply_delivery.place(until=until, text=text, now=now)
    if where.conversation_id is not None and body:
        out.row_id = await _keep(path, where.conversation_id, body, saying, kind,
                                 {**({reply_delivery.PLACES_KEY: places} if places else {}),
                                  **(card.details(now) if card is not None else {})}, out.expression, out.not_shown)
        out.kept = out.row_id is not None
    if held and out.row_id is not None and where.conversation_id is not None:
        ctx.send_lines.cards.hold(out.row_id, out.sending_id, where.conversation_id, _WHATSAPP_CHANNEL)
    if number:
        handed = await _hand(ctx, out, _WHATSAPP_CHANNEL, waits=kind.waits, to=number, media=saying.media)
        out.whatsapp, out.error, out.error_code = handed.state, handed.error, handed.reason
        out.waits_for_card = held and out.whatsapp == reply_delivery.WAITING
        if out.whatsapp == reply_delivery.SENT:
            out.sent_to.append(WHATSAPP)
    elif WHATSAPP in kind.ways and kind.ways == (WHATSAPP,) and saying.whatsapp:
        out.error = f"{where.name} has no WhatsApp number"
    if to_app:
        handed = await _hand(ctx, out, MANDATORY_CHANNEL_NAME, conversation_id=where.conversation_id,
                             said=mark(saying, kind), expression=out.expression)
        if handed.state == reply_delivery.SENT:
            out.sent_to.append(APP)
    if out.row_id is not None:
        await _sent_to(path, out.row_id, where.conversation_id if kind.on_pages else None, out.sent_to)
        if card is not None and where.conversation_id is not None:
            ctx.send_lines.cards.make(card, out.row_id, out.sending_id, where.conversation_id)


async def _card_to_make(ctx: ServerContext, kind: Kind, words: str, conversation_id: int | None) -> ToMake | None:
    """The card the message's link is to have; None with no link that gets one, or no send lines to make it."""
    if getattr(ctx, "send_lines", None) is None:
        return None
    return await to_make(Path(ctx.workspace_path), kind, words, conversation_id)


def _prefs(ctx: ServerContext) -> Any:
    """The preferences now."""
    prefs_runtime = getattr(ctx, "preferences", None)
    if prefs_runtime is not None:
        return prefs_runtime.current
    from ..domain.preferences import load_preferences

    return load_preferences(ctx.workspace_path)


def _chat(ctx: ServerContext) -> Any:
    """The chat settings (the answer window, how long a message keeps trying)."""
    return _prefs(ctx).chat


def _expressions_before(workspace_path: Path, conversation_id: int, most: int, before: int | None = None
                        ) -> list[dict[str, Any] | None]:
    """The expressions of Hiro's last ``most`` messages in a conversation, newest first (blocking); before the row
    ``before``, when it is given."""
    from ..domain.data_store import data_db_path, ensure_data_db
    from ..domain.expression import expression_in

    if most <= 0:
        return []
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        rows = conn.execute(
            "SELECT metadata FROM messages WHERE channel_id = ? AND sender_type = 'agent' "
            "AND (? IS NULL OR id < ?) ORDER BY id DESC LIMIT ?",
            (conversation_id, before, before, most),
        ).fetchall()
    found: list[dict[str, Any] | None] = []
    for (metadata,) in rows:
        try:
            found.append(expression_in(json.loads(metadata or "{}")))
        except ValueError:  # a row whose metadata isn't JSON carries no expression
            found.append(None)
    return found


def acted_before(workspace_path: Path, conversation_id: int, most: int, before: int | None = None
                 ) -> list[dict[str, Any] | None]:
    """The chat's last ``most`` rows of both sides, newest first, each as what can carry an action: a message of
    Hiro's its expression, a person's message the reaction it got (blocking); before the row ``before``, when it is
    given."""
    from ..domain.data_store import data_db_path, ensure_data_db
    from ..domain.expression import REACTION_KEY, expression_in

    if most <= 0:
        return []
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        rows = conn.execute(
            "SELECT sender_type, metadata FROM messages WHERE channel_id = ? AND (? IS NULL OR id < ?) "
            "ORDER BY id DESC LIMIT ?",
            (conversation_id, before, before, most),
        ).fetchall()
    found: list[dict[str, Any] | None] = []
    for sender_type, metadata in rows:
        try:
            found.append(expression_in(json.loads(metadata or "{}"),
                                       *(() if sender_type == "agent" else (REACTION_KEY,))))
        except ValueError:  # a row whose metadata isn't JSON carries nothing
            found.append(None)
    return found


async def _lately(ctx: ServerContext, conversation_id: int | None, sending_id: str, before_row: int | None = None
                  ) -> tuple[list[dict[str, Any] | None], list[dict[str, Any] | None], dict[str, int]]:
    """What the rare parts are counted on: the expressions of Hiro's last messages in the chat, what its last rows of
    both sides carried (the reactions count with the replies' actions), and the window of each part. Never raises."""
    from ..services.face.rare import RARE, action_rows

    feelings = _prefs(ctx).feelings
    every = {"strip": int(feelings.strip_every), "action": int(feelings.action_every)}
    try:
        before = [] if conversation_id is None else await asyncio.to_thread(
            _expressions_before, Path(ctx.workspace_path), conversation_id, max(every.values()) - 1, before_row)
        # Actions are counted with the reactions to the person's messages: one count for both (phase 10)
        acted = [] if conversation_id is None else await asyncio.to_thread(
            acted_before, Path(ctx.workspace_path), conversation_id, action_rows(every["action"]), before_row)
    except Exception:  # a failed read leaves both out, as the rarer choice; logged
        log.error("❌ Speak: the chat's last expressions couldn't be read — the strip's sign and the action are left "
                  "out", sending_id=sending_id, exc_info=True)
        before = [dict.fromkeys(RARE, "unknown")]
        acted = before
    return before, acted, every


def _every_part(why: str) -> dict[str, dict[str, Any]]:
    """The same reason for every part of a message's expression. Pure."""
    return {part: why_not(why) for part in REPLY_PARTS}


def _switched_off(switches: Any) -> dict[str, dict[str, Any]]:
    """The parts the owner's reply switches leave out (the sign goes with the feeling's), each with that reason.
    Pure."""
    off = (() if switches.reply_feeling else (FEELING_PART, SIGN_PART)) + (() if switches.reply_action else (ACTION_PART,))
    return {part: why_not(WHY_OFF) for part in off}


async def _kept_rare(ctx: ServerContext, expression: dict[str, Any], conversation_id: int | None,
                     sending_id: str, before_row: int | None = None) -> dict[str, dict[str, Any]]:
    """Leaves the strip's sign and the action out of ``expression`` when one of its kind went with the chat's last
    few messages, and the sign when the action stays (it brings its own); returns why, by part. Never raises: the
    message goes either way, its feeling kept."""
    from ..services.face.rare import ACTION_HAS_ONE, kept_rare

    before, acted, every = await _lately(ctx, conversation_id, sending_id, before_row)
    shown = {"strip": expression.get("strip"), "action": (expression.get("action") or {}).get("name")}
    reasons: dict[str, dict[str, Any]] = {}
    for key, why in kept_rare(expression, before, every, acted):
        part = "the strip's sign" if key == "strip" else "the action"
        reason = "the action brings its own" if why == ACTION_HAS_ONE else \
            f"one went with the chat's last {every[key] - 1} messages"
        log.info(f"Speak: {part} {shown[key]!r} left out — {reason}", sending_id=sending_id)
        reasons[key] = why_not(WHY_ACTION_HAS_ONE) if why == ACTION_HAS_ONE else why_not(WHY_LATELY, name=shown[key])
    return reasons


def _carries_feeling(kind: Kind) -> bool:
    """Whether a message of this kind carries a feeling: a reply, what Hiro starts (Hiro Row 1 - Body)."""
    return kind.name in (REPLY.name, STARTED.name) or kind.feels


async def _picked(ctx: ServerContext, saying: Saying, kind: Kind, where: _Where, words: str, *,
                  before: int | None = None) -> tuple[dict[str, Any] | None, dict[str, dict[str, Any]]]:
    """What the decision model picks for words the character wrote, when the owner chose that way and the character's
    feelings are on (phase 5): the feeling, and the sign and the action (phase 11), each asked for only when its
    switch is on and none of its kind went lately. None otherwise; and why, for each part that doesn't show (phase
    12). ``before`` is the message's own row when it is kept already: the chat is read up to it. Never raises: the
    message goes either way."""
    from ..services.face.rare import STRIP, acts, shows
    from ..services.feelings.context import context_of
    from ..services.feelings.picker import pick_feeling

    try:
        prefs = _prefs(ctx)
        feeling, action = bool(prefs.feelings.reply_feeling), bool(prefs.feelings.reply_action)
        reasons = _switched_off(prefs.feelings)
        if not (feeling or action) or ctx.agent_manager is None:
            return None, reasons
        character = await asyncio.to_thread(ctx.agent_manager.character_of, where.conversation_id)
        if not character.emotions_enabled:
            return None, _every_part(WHY_CHARACTER_OFF)
        if prefs.feelings.way != WAY_MODEL:
            return None, {**_every_part(WHY_MIND_NONE), **reasons}
        said, acted, every = await _lately(ctx, saying.conversation_id or where.conversation_id, saying.sending_id,
                                           before)
        strip = feeling and shows(said, every["strip"], STRIP)  # the sign goes with the feeling's switch
        if feeling and not strip:
            reasons[SIGN_PART] = why_not(WHY_LATELY)
        if action and not acts(acted, every["action"]):
            action = False
            reasons[ACTION_PART] = why_not(WHY_LATELY)
        if not (feeling or action):
            return None, reasons
        answers = saying.answers_text.strip() if kind.name == REPLY.name else ""
        # Who Hiro and the person are, and the conversation before the message answered (phase 10)
        try:
            context = await asyncio.to_thread(
                context_of, Path(ctx.workspace_path), conversation_id=where.conversation_id, user_id=None,
                character_id=str(getattr(character, "id", "") or ""),
                leave_out=saying.answers.routing.id if saying.answers is not None else "", before=before,
                user_name=str(getattr(getattr(prefs, "memory", None), "user_name", "") or ""))
        except Exception:  # the pick goes on without it, as the rarer loss; logged
            log.error("❌ Speak: the feeling's context couldn't be read — it is picked from the words alone",
                      sending_id=saying.sending_id, exc_info=True)
            context = None
        picked = await pick_feeling(Path(ctx.workspace_path), prefs, words, answers=answers, person=where.name,
                                    hiro=character.name, context=context, feeling=feeling, strip=strip,
                                    action=action)
        return picked.shown, {**reasons, **picked.reasons}
    except Exception:  # a bug in picking a feeling never stops the message: logged, and it goes without one
        log.error(f"❌ Speak: picking the feeling of {kind.label or kind.name} failed — it goes without one",
                  sending_id=saying.sending_id, exc_info=True)
        return None, _every_part(WHY_FAILED)


async def _hand(ctx: ServerContext, out: Spoken, channel: str, *, waits: bool = True, to: str = "",
                media: Mapping[str, Any] | None = None, conversation_id: int | None = None,
                said: Mapping[str, Any] | None = None, expression: Mapping[str, Any] | None = None) -> Any:
    """One place to its send line, and its first answer. A message with no row (not kept) is handed over once."""
    from .outbound_pipeline import Handed

    lines = getattr(ctx, "send_lines", None)
    if lines is None:  # never in a running core; its place stays waiting for the outbox at the next start
        log.warning(f"⚠️ Speak: not sent on {channel} now — the send lines aren't running", sending_id=out.sending_id)
        state = reply_delivery.WAITING if waits else reply_delivery.REFUSED
        if out.row_id is not None and state == reply_delivery.REFUSED:
            await asyncio.to_thread(reply_delivery.move, ctx.workspace_path, out.row_id, channel, state)
        return Handed(state, "HiroLeague's send lines aren't running", "not_running")
    if out.row_id is not None:
        return await lines.hand_place(out.row_id, channel, media=media)
    return await lines.send_once(channel, sending_id=out.sending_id, words=out.words, to=to,
                                 conversation_id=conversation_id, said=said, media=media, expression=expression)


async def _reply(ctx: ServerContext, saying: Saying, kind: Kind, out: Spoken, emit: EmitOutbound | None) -> None:
    """A reply: kept waiting on the channel the person wrote on, then handed to that channel's send line, which
    writes what came of it (Ground B, phase 6). A reply that couldn't be kept still goes out."""
    from .graph_event_subscriber import _build_reply_envelope

    answers = saying.answers
    if answers is None:
        raise ValueError(f"A {kind.name} names the message it answers")
    frame = _build_reply_envelope(answers, out.words, saying.sending_id, out.expression, saying.reply_to)
    card: ToMake | None = None
    held = False
    conversation_id = saying.conversation_id
    if conversation_id is None:
        from ..domain.conversation_channel import resolve_chat_channel_from_metadata

        try:
            conversation_id = int((await asyncio.to_thread(resolve_chat_channel_from_metadata, ctx.workspace_path,
                                                           answers.routing.metadata)).id)
        except Exception:
            log.error(f"❌ Speak: the conversation of a {kind.name} couldn't be found — it goes out unkept",
                      sending_id=saying.sending_id, exc_info=True)
    if conversation_id is not None:
        now = utc_now()
        until = now + timedelta(minutes=int(_chat(ctx).answer_window_min))
        card = await _card_to_make(ctx, kind, out.words, conversation_id)
        # On WhatsApp the card is part of the message, which waits for it a few seconds (``runtime/link_cards.py``);
        # one that waits for its voice goes with the card it has by then
        held = card is not None and answers.routing.channel == _WHATSAPP_CHANNEL and not saying.voice_alone
        earliest = card.place_waits(now) if card is not None and held else None
        if saying.voice_alone:
            # By then its turn has ended, and its words went with it; a core that stopped meanwhile sends them then
            earliest = min(now + timedelta(seconds=int(_chat(ctx).turn_time_limit_s)), until)
        states = reply_delivery.waiting(answers.routing.channel, until=until, earliest=earliest)
        out.row_id = await _keep(Path(ctx.workspace_path), conversation_id, out.words, saying, kind,
                                 {"in_reply_to": answers.routing.id, **states,
                                  **({REPLY_TO_KEY: dict(saying.reply_to)} if saying.reply_to else {}),
                                  **(card.details(now) if card is not None else {})}, out.expression, out.not_shown)
        out.kept = out.row_id is not None
    if emit is not None and saying.voice_alone and out.row_id is not None:
        out.held = frame
    elif emit is not None:  # a reply that couldn't be kept has nothing to wait on: its words go now
        if held and out.row_id is not None and conversation_id is not None:
            ctx.send_lines.cards.hold(out.row_id, saying.sending_id, conversation_id, _WHATSAPP_CHANNEL, frame)
        await emit(frame)
        out.sent_to.append(answers.routing.channel)
    if card is not None and out.row_id is not None and conversation_id is not None:
        ctx.send_lines.cards.make(card, out.row_id, saying.sending_id, conversation_id)


async def _words(ctx: ServerContext, saying: Saying, kind: Kind,
                 where: _Where) -> tuple[str, bool, dict[str, Any] | None]:
    """The words that go out, whether the character wrote them, and the feeling it named beside them (None for none:
    a kind that carries no feeling, or a character whose feelings are off) — the one wording step."""
    plain = saying.words.strip()
    if not kind.write_as or not saying.instruction.strip():
        return plain, False, None
    agent = ctx.agent_manager
    try:
        if agent is None:
            raise RuntimeError("Hiro isn't running, so his character can't write it")
        with spending(use=kind.use, person_id=saying.for_person, label=saying.why):
            written = await agent.write_as_character(
                where.conversation_id, kind.write_as.format(name=where.name, instruction=saying.instruction.strip()),
                plain_ending=kind.plain_ending, feels=kind.feels)
    except Exception as exc:  # no model, its limit used, or the call failed
        if plain:
            log.warning(f"⚠️ Speak: the character couldn't word {kind.label or kind.name} — the plain words go",
                        error=str(exc), sending_id=saying.sending_id)
            return plain, False, None
        log.warning(f"⚠️ Speak: the character couldn't word {kind.label or kind.name} — not sent",
                    error=str(exc), sending_id=saying.sending_id)
        raise NotWorded(f"Hiro couldn't write it: {exc}") from exc
    return written.text, True, written.expression


def _kept_words(words: str, media: Mapping[str, Any]) -> str:
    """What the conversation shows for a message with a picture or a voice note."""
    if media.get("image_b64"):
        return f"{words} (with a picture)" if words else "(a picture)"
    if media.get("voice_b64"):
        transcript = str(media.get("transcript") or "").strip()
        return f"(voice note) {transcript}" if transcript else "(a voice note)"
    return words


async def _keep(workspace_path: Path, conversation_id: int, body: str, saying: Saying, kind: Kind,
                extra: Mapping[str, Any], expression: Mapping[str, Any] | None = None,
                reasons: Mapping[str, Any] | None = None) -> int | None:
    """Kept in the conversation, with its mark, the feeling it carries and why a part of it doesn't show
    (``reasons``); the row's id, or None when it couldn't be (an ERROR: it still goes)."""
    from ..domain.message_store import save_message

    metadata = {**saying.details, SAID_KEY: mark(saying, kind), "sent_to": [], **extra}
    if expression:
        metadata[EXPRESSION_KEY] = dict(expression)
    if reasons:
        metadata[NOT_SHOWN_KEY] = dict(reasons)
    try:
        return await save_message(workspace_path, external_id=saying.sending_id, channel_id=conversation_id,
                                  sender_type="agent", sender_id="server", content_type="text", body=body,
                                  metadata=metadata)
    except Exception:
        log.error(f"❌ Speak: {kind.label or kind.name} not kept in the conversation — it still goes, and Hiro's "
                  "next turn won't see it", sending_id=saying.sending_id, exc_info=True)
        return None


async def _sent_to(workspace_path: Path, row_id: int, conversation_id: int | None, sent_to: list[str]) -> None:
    """Where it reached, on its row; open pages are told the conversation changed (``conversation_id``; None: no page
    lists it). Best effort: it went out."""
    from ..domain.conversation_channel import notify_conversation_channel_changed, update_last_message_at
    from ..domain.message_store import patch_message_metadata

    try:
        await patch_message_metadata(workspace_path, row_id, {"sent_to": sent_to})
        if conversation_id is not None:
            await asyncio.to_thread(update_last_message_at, workspace_path, conversation_id)
            await asyncio.to_thread(notify_conversation_channel_changed, workspace_path, conversation_id)
    except Exception:
        log.error("❌ Speak: where a message reached couldn't be written on its row", row_id=row_id, exc_info=True)


def _whatsapp_here(number: str, name: str, sending_id: str) -> str:
    """The number, when WhatsApp sends here (real, or a test environment's stand-in); "" when the switchboard has it
    off."""
    if not number:
        return ""
    mode = switchboard.mode("whatsapp")
    if mode in (switchboard.REAL, switchboard.FAKE):
        return number
    log.warning(f"⚠️ Speak: not sent on WhatsApp to {name} — WhatsApp is {mode} here", sending_id=sending_id)
    return ""
