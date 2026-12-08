"""The phone app's versions and the message format's: which the core reads, and which app it still talks to (Ground B
phase 3). Before, both sides took exactly "0.1" and the app never said its own version, so the first change to the
format would have cut every phone off with no word. Pure.
"""

from __future__ import annotations

import re

from hiro_commons import versions

from .constants import MESSAGE_FORMAT_VERSION, OLDEST_DEVICE_APP

_FORMAT = re.compile(r"(\d+)\.(\d+)")

# What an app that says no version is: the one before versions
APP_BEFORE_VERSIONS = "0.1.0"


def format_readable(version: object) -> bool:
    """Whether a message in this format can be read here: the same first number as MESSAGE_FORMAT_VERSION, any
    second."""
    m = _FORMAT.fullmatch(version) if isinstance(version, str) else None
    return m is not None and m[1] == MESSAGE_FORMAT_VERSION.split(".")[0]


def app_version_said(said: object) -> str:
    """The app's version as it said it at sign-in; APP_BEFORE_VERSIONS when it said none, or nothing readable."""
    if isinstance(said, str) and versions.parse(said) is not versions.UNKNOWN:
        return said.strip()
    return APP_BEFORE_VERSIONS


def app_too_old(said: object, oldest: str = OLDEST_DEVICE_APP) -> bool:
    """Whether an app that said this version is older than the oldest the core talks to (by its three numbers)."""
    return versions.parse(app_version_said(said)).numbers < versions.parse(oldest).numbers
