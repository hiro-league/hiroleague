"""One frame too big for the gateway never breaks the link every phone shares (Ground B phase 2).

On a real socket, with the gateway's own frame limit: the gateway closes a connection that sends past it, and the
devices channel's one connection carries every phone's messages, so the channel drops such a frame itself.
"""

from __future__ import annotations

import asyncio
import json
import logging

import pytest
import websockets
from hiro_channel_sdk.constants import GATEWAY_MAX_MESSAGE_BYTES
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons.log import Logger
from hiro_commons.logging_foundation import bridge

from hiro_channel_devices import plugin as devices


@pytest.fixture(autouse=True)
def core_logging():
    Logger.setup(console=False)
    yield
    bridge.unwire()


def _reply(body: str) -> UnifiedMessage:
    return UnifiedMessage(
        routing=MessageRouting(channel="devices", direction="outbound", sender_id="hiro", recipient_id="phone-1"),
        content=[ContentItem(content_type="text", body=body)],
    )


def test_a_frame_too_big_is_dropped_and_the_link_keeps_working(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="DEVICES")
    received: list[dict] = []

    async def gateway(ws) -> None:
        async for raw in ws:
            received.append(json.loads(raw))

    async def scenario() -> None:
        async with websockets.serve(gateway, "127.0.0.1", 0, max_size=GATEWAY_MAX_MESSAGE_BYTES) as server:
            port = next(iter(server.sockets)).getsockname()[1]
            channel = devices.DevicesChannel()
            channel._gateway_ws = await websockets.connect(f"ws://127.0.0.1:{port}", max_size=GATEWAY_MAX_MESSAGE_BYTES)

            await channel.send(_reply("a" * GATEWAY_MAX_MESSAGE_BYTES))  # past the limit once wrapped
            await channel.send(_reply("b" * (GATEWAY_MAX_MESSAGE_BYTES - 64 * 1024)))  # a long one that fits
            await channel.send(_reply("after"))

            deadline = asyncio.get_running_loop().time() + 20
            while len(received) < 2:
                assert asyncio.get_running_loop().time() < deadline, "the link broke"
                await asyncio.sleep(0.01)
            await channel._gateway_ws.close()

    asyncio.run(scenario())

    bodies = [frame["payload"]["content"][0]["body"] for frame in received]
    assert [len(b) for b in bodies] == [GATEWAY_MAX_MESSAGE_BYTES - 64 * 1024, len("after")]
    assert any("too big for the gateway" in r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)


def test_a_reply_handed_over_while_the_gateway_is_away_is_not_sent_now() -> None:
    # Ground B, phase 6: the channel dropped it with a warning, and the core counted it as sent
    from hiro_channel_sdk.base import ChannelNotSent, ChannelRefused

    channel = devices.DevicesChannel()
    with pytest.raises(ChannelNotSent):
        asyncio.run(channel.deliver(_reply("hi")))

    class _Ws:
        async def send(self, text: str) -> None: ...

    channel._gateway_ws = _Ws()  # type: ignore[assignment]
    asyncio.run(channel.deliver(_reply("hi")))  # taken
    with pytest.raises(ChannelRefused):
        asyncio.run(channel.deliver(_reply("x" * GATEWAY_MAX_MESSAGE_BYTES)))
