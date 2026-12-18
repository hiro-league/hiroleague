"""The face's browser, downloaded by the core itself: what Playwright's installer printed decides "downloaded", and a
failure says why. Playwright's installer is stood in for by a small Python (nothing is downloaded in the check)."""

from __future__ import annotations

import logging

import pytest

from hirocli.services.face import browser


def _installer_says(monkeypatch: pytest.MonkeyPatch, script: str) -> None:
    monkeypatch.setattr(browser, "INSTALL", ("-c", script))


def test_a_download_is_told_from_a_build_already_there() -> None:
    assert browser.downloaded(
        "Chrome Headless Shell 160.0.8195.19 (playwright chromium-headless-shell v1259) downloaded to "
        "/opt/hiroleague/data/.cache/ms-playwright/chromium_headless_shell-1259")
    assert not browser.downloaded("")


def test_the_last_words_name_the_failure() -> None:
    assert browser.last_words("Downloading...\n\nError: Download failure, code=1\n\n") == "Error: Download failure, code=1"
    assert browser.last_words("") == ""


@pytest.mark.asyncio
async def test_a_download_is_said(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    _installer_says(monkeypatch, "print('Chrome Headless Shell downloaded to /x')")
    caplog.set_level(logging.INFO, logger="FACE.BROWSER")
    assert await browser.fetch() is True
    assert any("downloaded the browser" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_a_browser_already_there_downloads_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    _installer_says(monkeypatch, "pass")
    assert await browser.fetch() is False


@pytest.mark.asyncio
async def test_a_failed_download_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    _installer_says(monkeypatch, "import sys; print('Error: Download failure, code=1'); sys.exit(1)")
    with pytest.raises(browser.BrowserNotFetched, match="Download failure"):
        await browser.fetch()


def test_the_install_says_when_the_libraries_are_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(browser, "LIBRARIES", ("-c", "pass"))
    assert browser.install_libraries() == "the system libraries for Hiro's face on WhatsApp are installed"


def test_the_install_goes_on_and_says_what_to_do_when_apt_fails(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(browser, "LIBRARIES", ("-c", "import sys; print('E: Unable to locate package'); sys.exit(100)"))
    caplog.set_level(logging.WARNING, logger="FACE.BROWSER")
    assert "`sudo hiro service install` again" in browser.install_libraries()
    warned = [r for r in caplog.records if "weren't installed" in r.getMessage()]
    assert len(warned) == 1
    assert warned[0].levelno == logging.WARNING
