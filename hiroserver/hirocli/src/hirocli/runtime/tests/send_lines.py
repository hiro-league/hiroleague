"""Stand-in channels behind real send lines (Ground B, phase 10): only a send line hands a person a message, so a test
that speaks gives its context the real ``OutboundPipeline`` over channels that answer as the test says.

Nothing beyond this computer is reached: WhatsApp's send call and the device app's hand-over are recorded here.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from hirocli.domain.preferences.models_channels import ChannelsPreferences
from hirocli.domain.preferences.models_chat import ChatPreferences
from hirocli.domain.preferences.models_feelings import FeelingsPreferences
from hirocli.runtime.outbound_pipeline import OutboundPipeline
from hirocli.runtime.outbound_sink import NOT_CONNECTED, TAKEN


class Channels:
    """The channels: connected or away; WhatsApp's send call and each device's hand-over are recorded. ``fails`` is
    the reason WhatsApp's send call fails with ("" = it sends)."""

    def __init__(self, *, connected: bool = True, devices: tuple[str, ...] = ("phone-1",)) -> None:
        self.connected = connected
        self.devices = devices
        self.calls: list[dict[str, Any]] = []
        self.handed: list[dict[str, Any]] = []
        self.fails = ""

    async def call_channel(self, channel: str, name: str, params: dict[str, Any], *, timeout: float) -> Any:
        from hirocli.runtime.extension_manager import ChannelCallError

        if not self.connected:
            raise ChannelCallError(f"The {channel} channel isn't running", "not_running")
        if self.fails:
            raise ChannelCallError("not sent", self.fails)
        self.calls.append(params)
        return {"sent": True}

    async def hand_over(self, channel_name: str, frame: dict[str, Any]) -> str:
        if not self.connected:
            return NOT_CONNECTED
        self.handed.append(frame)
        return TAKEN

    async def send_to_channel(self, channel_name: str, message: dict[str, Any]) -> None: ...

    def channel_connected(self, channel_name: str) -> bool:
        return self.connected


class Taking:
    """What a test's own WhatsApp stand-in lacks to sit behind the send lines: the channel is connected, and a device's
    hand-over is taken. Mixed into a stand-in that has its own ``call_channel``."""

    devices: tuple[str, ...] = ("phone-1",)

    async def hand_over(self, channel_name: str, frame: dict[str, Any]) -> str:
        return TAKEN

    async def send_to_channel(self, channel_name: str, message: dict[str, Any]) -> None: ...

    def channel_connected(self, channel_name: str) -> bool:
        return True


def with_send_lines(ctx: Any, channels: Any = None) -> Any:
    """The context with real send lines over ``channels`` (and the chat settings and device lookup they read)."""
    channels = channels if channels is not None else Channels()
    if getattr(ctx, "preferences", None) is None:
        ctx.preferences = SimpleNamespace(current=SimpleNamespace(chat=ChatPreferences(),
                                                                  channels=ChannelsPreferences(),
                                                                  feelings=FeelingsPreferences()))
    if getattr(ctx, "device_targeting", None) is None:
        ctx.device_targeting = SimpleNamespace(for_conversation=lambda conversation: list(channels.devices))
    if getattr(ctx, "device_names", None) is None:
        ctx.device_names = SimpleNamespace(resolve=lambda device: device)
    ctx.extension_manager = channels
    ctx.send_lines = OutboundPipeline(ctx, channels)
    return ctx
