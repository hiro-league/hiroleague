"""The household the upgrade area made on the release, read through the core's own commands, before and after the
upgrade: the same workspace (its id), the same machine (its device id), its character and its AI key.

    python household.py record <file>     on the release: what it holds, written to <file>
    python household.py same <file>       after the upgrade: the same as <file> says

Runs inside the throwaway machine (areas/upgrade/*), with the standard library only, on whichever `hiro` is on the
PATH. Prints what each command said, and exits 1 when something is missing or changed.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

CHARACTER = "lab-friend"  # the character the area makes on the release
PROVIDER = "openai"  # the provider whose key it stores


def said(*args: str) -> str:
    """What one `hiro` command printed; its exit code must be 0."""
    done = subprocess.run(["hiro", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          check=False)
    text = done.stdout + done.stderr
    print(f"$ hiro {' '.join(args)}  (exit {done.returncode})\n{text}")
    if done.returncode != 0:
        raise SystemExit(f"`hiro {' '.join(args)}` failed (exit {done.returncode})")
    return text


def row(text: str, key: str) -> str:
    """A value of `hiro workspaces show`'s table (a row ``<key>   <value>``)."""
    found = re.search(rf"(?m)^\s*{re.escape(key)}\s{{2,}}(\S+)", text)
    return found.group(1) if found else ""


def household() -> dict:
    show = said("workspaces", "show")
    characters = said("character", "list")
    providers = said("provider", "list")
    return {
        "workspace_id": row(show, "ID"),
        "device_id": row(show, "Device ID"),
        "character": CHARACTER in characters,
        "provider": re.search(rf"(?m)^\W*{PROVIDER}\b", providers) is not None,
    }


def missing(found: dict, *, provider: bool) -> list[str]:
    """What the household lacks; the provider only when the release stored one (0.2.0 can't without a keyring)."""
    out = []
    if not found["workspace_id"]:
        out.append("no workspace id in `hiro workspaces show`")
    if not found["device_id"] or found["device_id"] == "—":
        out.append("no device id in `hiro workspaces show`")
    if not found["character"]:
        out.append(f"the character {CHARACTER} isn't in `hiro character list`")
    if provider and not found["provider"]:
        out.append(f"{PROVIDER} isn't in `hiro provider list`")
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in ("record", "same"):
        print(__doc__)
        return 2
    what, file = argv[0], Path(argv[1])
    now = household()
    print(f"now: {json.dumps(now)}")
    if what == "record":
        bad = missing(now, provider=False)
        if not now["provider"]:
            print(f"  no {PROVIDER} key: the release couldn't store one here (no keyring), so none is kept")
        if not bad:
            file.write_text(json.dumps(now, indent=2), encoding="utf-8")
    else:
        before = json.loads(file.read_text(encoding="utf-8"))
        print(f"before the upgrade: {json.dumps(before)}")
        bad = missing(now, provider=before["provider"])
        bad += [f"{k} was {before[k]!r}, now {now[k]!r}" for k in ("workspace_id", "device_id") if now[k] != before[k]]
    for line in bad:
        print(f"  {line}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
