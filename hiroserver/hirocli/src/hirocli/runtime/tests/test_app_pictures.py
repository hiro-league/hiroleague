"""The grid's pictures: the core asks an app for its own when it is new, keeps it, and gives it to the other apps."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_channel_sdk.constants import METHOD_EXTENSION_PICTURE, METHOD_SITES_PICTURE
from hiro_channel_sdk.extension import ExtensionRequestError
from hiro_channel_sdk.pictures import AppPicture

from hirocli.domain import app_pictures
from hirocli.domain.extensions import add_paired_extension, remove_paired_extension
from hirocli.runtime.app_pictures import handle_sites_picture, refresh
from hirocli.runtime.request_handler import EXTENSIONS_ONLY, RequestRefused
from hirocli.runtime.request_methods import _REGISTERED_HANDLERS
from hirocli.runtime.sign_in_for_extensions import app_entry, list_sites

FIRST = AppPicture.of(b"\x89PNG\r\n\x1a\n" + b"first")
SECOND = AppPicture.of(b"\x89PNG\r\n\x1a\n" + b"second")


class FakeManager:
    def __init__(self, answer: dict[str, Any] | Exception) -> None:
        self.answer = answer
        self.asked: list[tuple[str, str]] = []

    async def request(self, extension_id: str, method: str) -> dict[str, Any]:
        self.asked.append((extension_id, method))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def _info(picture: AppPicture | None) -> dict[str, Any]:
    site = {"kind": "site", "title": "Home", "icon": "house", "url": "http://home.hiro.local", "roles": []}
    return {"name": "home", "version": "1", "picture": picture.hash if picture else "", "offers": {"shows": [site]}}


@pytest.fixture
def home(tmp_path: Path) -> str:
    return add_paired_extension(tmp_path, name="home", public_key="k", info=_info(FIRST)).extension_id


def _ask(workspace: Path, name: str) -> dict[str, Any]:
    ctx = SimpleNamespace(server_ctx=SimpleNamespace(workspace_path=workspace))
    return asyncio.run(handle_sites_picture({"extension": name}, ctx))


def test_a_new_picture_is_asked_once_and_replaces_the_one_before(tmp_path: Path, home: str) -> None:
    manager = FakeManager(FIRST.wire())
    for _ in range(2):  # it connects again with the same picture: nothing is asked
        asyncio.run(refresh(manager, tmp_path, home, _info(FIRST)))
    assert manager.asked == [(home, METHOD_EXTENSION_PICTURE)]
    assert _ask(tmp_path, "home") == FIRST.wire()  # kept: the app itself may be away
    assert app_entry(list_sites(None, tmp_path)[0])["picture"] == FIRST.hash

    manager.answer = SECOND.wire()
    asyncio.run(refresh(manager, tmp_path, home, _info(SECOND)))
    assert _ask(tmp_path, "home") == SECOND.wire()
    asyncio.run(refresh(manager, tmp_path, home, _info(None)))  # it ships none any more
    assert app_entry(list_sites(None, tmp_path)[0])["picture"] == ""


def test_a_picture_that_cant_be_read_leaves_the_one_before(tmp_path: Path, home: str, caplog) -> None:
    app_pictures.keep(tmp_path, home, FIRST)
    for answer in (ExtensionRequestError("timeout", "no answer"), {"data": "PHN2Zz4="}):
        caplog.clear()
        asyncio.run(refresh(FakeManager(answer), tmp_path, home, _info(SECOND)))
        assert [r.levelname for r in caplog.records if "picture couldn't be read" in r.getMessage()] == ["WARNING"]
        assert app_pictures.read(tmp_path, home) == FIRST


def test_the_cores_own_and_an_app_without_one(tmp_path: Path, home: str) -> None:
    assert _ask(tmp_path, "hiroleague") == app_pictures.core_picture().wire()
    for name in ("home", "nobody"):
        with pytest.raises(RequestRefused):
            _ask(tmp_path, name)
    assert {m: who for m, _h, who in _REGISTERED_HANDLERS}[METHOD_SITES_PICTURE] == EXTENSIONS_ONLY


def test_it_goes_with_its_app(tmp_path: Path, home: str) -> None:
    app_pictures.keep(tmp_path, home, FIRST)
    assert remove_paired_extension(tmp_path, home)
    assert app_pictures.hashes(tmp_path) == {}
