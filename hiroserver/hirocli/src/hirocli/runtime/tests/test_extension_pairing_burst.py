"""An app's pairing code holds against tries sent at once (Ground B, phase 2).

Each sign-in runs in its own task and reads the code in a thread: before the lock, tries sent at once each saw the code
alive, so a right guess among a burst of wrong ones still paired after the fifth wrong try should have killed the code.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from hiro_channel_sdk.extension import ExtensionInfo
from hiro_commons.keys import generate_private_key, public_key_to_b64
from hiro_commons.nonces import generate_nonce
from hiro_commons.signing import sign_nonce

from hirocli.domain.config import Config
from hirocli.domain.extensions import list_paired_extensions, load_extension_pairing, start_extension_pairing
from hirocli.runtime.extension_manager import ExtensionManager, _Denied
from hirocli.runtime.request_handler import RequestHandler


def _manager(workspace: Path) -> ExtensionManager:
    ctx = SimpleNamespace(
        workspace_path=workspace, workspace_name="test", config=Config(extension_host="127.0.0.1", extension_port=0),
        stop_event=asyncio.Event(),
    )
    return ExtensionManager(ctx, RequestHandler(ctx))  # type: ignore[arg-type]


async def _try(manager: ExtensionManager, code: str) -> str:
    key = generate_private_key()
    nonce = generate_nonce()
    frame = {"code": code, "public_key": public_key_to_b64(key.public_key())}
    try:
        await manager._pair(frame, ExtensionInfo(name="home", version="1.0"), nonce, sign_nonce(key, nonce))
    except _Denied as exc:
        return exc.reason
    return "paired"


def test_a_right_guess_after_five_wrong_ones_sent_at_once_is_refused(tmp_path: Path) -> None:
    session = start_extension_pairing(tmp_path, code_length=6, ttl_seconds=60)
    wrong = "0" * 6 if session.code != "0" * 6 else "1" * 6
    manager = _manager(tmp_path)

    async def burst() -> list[str]:
        return await asyncio.gather(*([_try(manager, wrong) for _ in range(8)] + [_try(manager, session.code)]))

    results = asyncio.run(burst())

    assert "paired" not in results
    assert list_paired_extensions(tmp_path) == []
    assert load_extension_pairing(tmp_path) is None  # the code died after five wrong tries
