"""Phase 8: an extension's request handler answers a contract's own error code (e.g. sign_in.finish not_linked)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from hiro_channel_sdk.extension import (
    ExtensionClient,
    ExtensionCredentials,
    ExtensionInfo,
    ExtensionRequestError,
    build_request,
    parse_response,
)


def _answer(tmp_path: Path, handler: Any) -> Any:
    client = ExtensionClient("ws://127.0.0.1:1", ExtensionInfo(name="home"), ExtensionCredentials(tmp_path))
    client.register_request("sign_in.finish", handler)
    msg = build_request("sign_in.finish", {}, sender_id="core", direction="outbound", recipient_id="ext")
    return asyncio.run(client._call_handler(msg, "sign_in.finish", {}, "ext"))


def test_a_refusal_keeps_its_code(tmp_path: Path) -> None:
    async def refuse(_params: dict[str, Any]) -> dict[str, Any]:
        raise ExtensionRequestError("not_linked", "Mark's Home Assistant user isn't linked to anyone.")

    with pytest.raises(ExtensionRequestError) as caught:
        parse_response(_answer(tmp_path, refuse))
    assert caught.value.code == "not_linked"
    assert caught.value.message == "Mark's Home Assistant user isn't linked to anyone."


def test_any_other_failure_is_an_internal_error(tmp_path: Path) -> None:
    async def broken(_params: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("boom")

    with pytest.raises(ExtensionRequestError) as caught:
        parse_response(_answer(tmp_path, broken))
    assert caught.value.code == "internal_error"


# Ground B, phase 12: a request that fails on a dropped link says whether it had gone out (the kit asks again only one
# that hadn't), and the client says whether this core ever welcomed it (a link down after that is a restart)


class _Link:
    def __init__(self, fails: bool) -> None:
        self.fails = fails

    async def send(self, _raw: str) -> None:
        from websockets.exceptions import ConnectionClosed

        if self.fails:
            raise ConnectionClosed(None, None)


def _connected(tmp_path: Path, link: _Link) -> ExtensionClient:
    from hiro_channel_sdk.extension import STATUS_CONNECTED

    client = ExtensionClient("ws://127.0.0.1:1", ExtensionInfo(name="home"), ExtensionCredentials(tmp_path))
    client._ws = link
    client._status = STATUS_CONNECTED
    return client


def test_a_request_that_never_went_out_is_not_sent(tmp_path: Path) -> None:
    client = _connected(tmp_path, _Link(fails=True))
    with pytest.raises(ExtensionRequestError) as caught:
        asyncio.run(client.request("ai.ask", {}, timeout=1))
    assert (caught.value.code, caught.value.sent) == ("not_connected", False)


def test_a_request_dropped_while_it_ran_was_sent(tmp_path: Path) -> None:
    client = _connected(tmp_path, _Link(fails=False))

    async def scenario() -> None:
        asking = asyncio.create_task(client.request("ai.ask", {}, timeout=5))
        await asyncio.sleep(0.01)
        for fut in client._pending.values():  # what the session does when the link closes
            fut.set_exception(ExtensionRequestError("not_connected", "connection closed", sent=True))
        with pytest.raises(ExtensionRequestError) as caught:
            await asking
        assert (caught.value.code, caught.value.sent) == ("not_connected", True)

    asyncio.run(scenario())


def test_the_client_says_whether_the_core_welcomed_it_at_this_address(tmp_path: Path) -> None:
    from hiro_channel_sdk.extension import STATUS_CONNECTED, STATUS_DISCONNECTED

    client = ExtensionClient("ws://127.0.0.1:1", ExtensionInfo(name="home"), ExtensionCredentials(tmp_path))
    assert not client.answered
    asyncio.run(client._set_status(STATUS_CONNECTED, {}))
    asyncio.run(client._set_status(STATUS_DISCONNECTED, {}))
    assert client.answered  # down after a welcome: the core restarts
    client.set_url("ws://127.0.0.1:2")
    assert not client.answered
