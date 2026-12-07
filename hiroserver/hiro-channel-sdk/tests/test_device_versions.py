"""The phone app's versions and the message format's (Ground B phase 3)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from hiro_channel_sdk.constants import MESSAGE_FORMAT_VERSION, OLDEST_DEVICE_APP
from hiro_channel_sdk.device_versions import app_too_old, app_version_said, format_readable
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage


@pytest.mark.parametrize("version", ["0.1", "0.2", "0.10"])
def test_any_step_of_our_format_is_read(version: str) -> None:
    assert format_readable(version)


@pytest.mark.parametrize("version", ["1.0", "9.9", "0", "0.1.0", "", None, 1])
def test_another_format_is_not_read(version: object) -> None:
    assert not format_readable(version)


def test_a_message_one_step_ahead_is_read_and_one_of_another_format_refused() -> None:
    routing = MessageRouting(channel="devices", direction="inbound", sender_id="device-1")
    content = [ContentItem(content_type="text", body="hi")]

    assert UnifiedMessage(version="0.2", routing=routing, content=content).version == "0.2"
    assert UnifiedMessage(routing=routing, content=content).version == MESSAGE_FORMAT_VERSION
    with pytest.raises(ValidationError, match="unsupported message format"):
        UnifiedMessage(version="1.0", routing=routing, content=content)


def test_an_app_that_says_no_version_is_the_one_before_versions() -> None:
    assert app_version_said(None) == "0.1.0"
    assert app_version_said("not a version") == "0.1.0"
    assert app_version_said(" 0.2.0+3 ") == "0.2.0+3"


def test_an_app_below_the_oldest_is_too_old() -> None:
    assert not app_too_old(None, oldest="0.1.0")
    assert not app_too_old("0.1.0+1", oldest="0.1.0")
    assert not app_too_old("0.3.0", oldest="0.2.0")
    assert app_too_old("0.1.9+7", oldest="0.2.0")
    assert app_too_old(None, oldest="0.2.0")


def test_todays_installed_app_is_still_talked_to() -> None:
    # The phones in use say no version: raising OLDEST_DEVICE_APP past 0.1.0 cuts them off, on purpose only
    assert not app_too_old(None, oldest=OLDEST_DEVICE_APP)
