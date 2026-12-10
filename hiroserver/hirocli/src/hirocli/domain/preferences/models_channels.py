"""How the core keeps its channel parts going (``prefs.channels``): the time a reply's hand-over may take, and how a
part that stops on its own is started again (Michel, Dec 3, 2026). All advanced: the right values come from real use."""

from __future__ import annotations

from pydantic import BaseModel

from .defaults import pref_field

# A reply handed to a channel part (the WhatsApp or devices program) over the local socket: a voice reply is one frame
# too, and takes well under a second, so 30 s only ends a part that stopped reading.
DEFAULT_SEND_TIME_LIMIT_S = 30
# A part that stops on its own is started again after a wait that doubles each time, up to the longest. The devices
# part and the gateway start in a second; WhatsApp logs in to WhatsApp's servers at each start, so its waits are
# slower, and a part that keeps crashing doesn't hammer them.
DEFAULT_RESTART_FIRST_S = 1
DEFAULT_RESTART_LONGEST_S = 60
DEFAULT_SLOW_RESTART_FIRST_S = 30
DEFAULT_SLOW_RESTART_LONGEST_S = 600
DEFAULT_RESTARTS_BEFORE_GIVING_UP = 5
# Ground B, phase 12: a part that stops answering is hung. A channel's program or the gateway after 1 minute of
# unanswered checks; the core's own main loop after 10 minutes, since healthy work on the memory graph can hold it for
# minutes (a warning is logged from 2 s). Michel, Dec 2026.
DEFAULT_SILENT_AFTER_S = 60
DEFAULT_CORE_STUCK_AFTER_MIN = 10


class ChannelsPreferences(BaseModel):
    """The channel parts: the hand-over of a reply, and restarting a part that stopped."""

    send_time_limit_s: int = pref_field(
        advanced=True,
        default=DEFAULT_SEND_TIME_LIMIT_S,
        ge=1,
        le=600,
        title="Reply hand-over limit (s)",
        description="A reply a channel doesn't take in this time is not sent again, since it may have arrived.",
    )
    restart_first_s: int = pref_field(
        advanced=True,
        default=DEFAULT_RESTART_FIRST_S,
        ge=1,
        le=3600,
        title="Restart: first wait (s)",
        description="The devices channel and the gateway. The wait doubles at each restart in a row.",
    )
    restart_longest_s: int = pref_field(
        advanced=True,
        default=DEFAULT_RESTART_LONGEST_S,
        ge=1,
        le=86400,
        title="Restart: longest wait (s)",
    )
    slow_restart_first_s: int = pref_field(
        advanced=True,
        default=DEFAULT_SLOW_RESTART_FIRST_S,
        ge=1,
        le=3600,
        title="WhatsApp restart: first wait (s)",
        description="A channel that logs in to an outside service at each start, such as WhatsApp.",
    )
    slow_restart_longest_s: int = pref_field(
        advanced=True,
        default=DEFAULT_SLOW_RESTART_LONGEST_S,
        ge=1,
        le=86400,
        title="WhatsApp restart: longest wait (s)",
    )
    restarts_before_giving_up: int = pref_field(
        advanced=True,
        default=DEFAULT_RESTARTS_BEFORE_GIVING_UP,
        ge=1,
        le=100,
        title="Restarts before it counts as down",
        description=(
            "Restarts in a row of a part that keeps stopping. Past them it counts as down, you are told, and it is "
            "tried again at the longest wait."
        ),
    )
    silent_after_s: int = pref_field(
        advanced=True,
        default=DEFAULT_SILENT_AFTER_S,
        ge=20,
        le=3600,
        title="Hung after (s)",
        description=(
            "A channel's program or the gateway that answers no check for this long is ended and started again, and "
            "you are told."
        ),
    )
    core_stuck_after_min: int = pref_field(
        advanced=True,
        default=DEFAULT_CORE_STUCK_AFTER_MIN,
        ge=2,
        le=240,
        title="Core hung after (min)",
        description=(
            "When the core itself answers nothing for this long, it is ended and its service starts it again, and you "
            "are told. Each time in a row it waits twice as long."
        ),
    )
