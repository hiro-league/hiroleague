"""The channels' connections for a test's stand-in of the core: the extension manager reads them at its start."""

from __future__ import annotations

from pathlib import Path

from hirocli.runtime.channel_links import ChannelLinks
from hirocli.runtime.part_health import PartHealth
from hirocli.runtime.state_file import StateFile


def links_of(workspace: Path) -> ChannelLinks:
    return ChannelLinks(workspace, StateFile(workspace), PartHealth(workspace))
