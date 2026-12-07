"""OutboundSink — protocol the CommunicationManager uses to dispatch to channels.

Defining this as a Protocol lets ``CommunicationManager`` depend on a shape
(``send_to_channel(channel_name, message)``) rather than the concrete
``ExtensionManager``. This breaks the previous bidirectional import / setter
injection between the two managers.

``ExtensionManager`` already exposes ``async def send_to_channel(...)`` and
satisfies this protocol structurally — no inheritance needed.
"""

from __future__ import annotations

from typing import Any, Protocol

# What a reply's hand-over answered (Ground B, phase 6): the plugin took it (WhatsApp or the gateway did), couldn't send
# it now, refused it for good, gave no answer in time (unsure: it may have arrived), or the channel isn't connected.
TAKEN = "taken"
NOT_SENT = "not_sent"
REFUSED = "refused"
UNSURE = "unsure"
NOT_CONNECTED = "not_connected"


class OutboundSink(Protocol):
    """Anything that can deliver an outbound UnifiedMessage to a named channel."""

    async def send_to_channel(
        self, channel_name: str, message: dict[str, Any]
    ) -> None: ...

    async def hand_over(self, channel_name: str, frame: dict[str, Any]) -> str:
        """A reply handed over as a call the plugin answers: one of the outcomes above."""
        ...

    def channel_connected(self, channel_name: str) -> bool: ...
