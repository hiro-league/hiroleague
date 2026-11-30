"""The AI keys the install found (Onboarding, phase 4), held for the welcome wizard to pick.

Only the install can see the person's own keys: it runs in their terminal, while Hiro runs as a service under its own
account, which never sees them. With the person's yes, the install looks in its terminal's environment and hands what
it found to the running core, which holds it here until the wizard's providers screen keeps the picked ones; then the
whole hold is deleted. Nothing held is used before it is picked.

- One file in the workspace, ``setup/found_keys.json``: a place's own secrets, never copied (the core's data.toml),
  written atomically and, on Linux and macOS, readable by the service's account alone.
- Each entry is a catalog provider and the variable its key was found in; the key itself is answered to nobody.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

FOLDER = "setup"
FILENAME = "found_keys.json"


@dataclass(frozen=True)
class FoundKey:
    provider_id: str
    env: str  # the variable it was found in (OPENAI_API_KEY)
    key: str


def _path(workspace_path: Path) -> Path:
    return workspace_path / FOLDER / FILENAME


def hold(workspace_path: Path, keys: list[FoundKey]) -> None:
    """Hold what the install found, replacing anything held before."""
    path = _path(workspace_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps([asdict(k) for k in keys]), encoding="utf-8")
    if sys.platform != "win32":
        os.chmod(temp, 0o600)  # the service's account alone (a Windows workspace's folder is the service's own)
    temp.replace(path)


def held(workspace_path: Path) -> list[FoundKey]:
    """What is held, in the order the install found it (nothing when nothing is)."""
    try:
        raw = json.loads(_path(workspace_path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    return [FoundKey(**entry) for entry in raw]


def drop(workspace_path: Path) -> None:
    """The wizard kept its picks: nothing found stays held."""
    _path(workspace_path).unlink(missing_ok=True)
