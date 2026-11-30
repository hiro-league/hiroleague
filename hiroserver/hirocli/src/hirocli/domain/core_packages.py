"""The folder of the core's own packages, when the core was installed from them (the Versioning design, §4).

The build kit builds the core into real packages (build-kit/package.py --core): every wheel of the core repo (the core,
the SDK, commons, the channels, both kits) stamped with one release, beside ``hiro-constraints.txt`` (uv.lock's
versions and those packages at the release) and ``VERSION``. Simone's deploy and the fresh-install test install the
core from that folder, and whatever installs a piece of the same release again (a channel, the Windows service's own
copy of the core) takes it from there too: those wheels' versions are on no index.

``uv tool install`` of the hiroleague wheel records its file (PEP 610's ``direct_url.json``); its folder is the one.
"""

from __future__ import annotations

import importlib.metadata
import json
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

CONSTRAINTS = "hiro-constraints.txt"  # build-kit/package.py writes them by these names
RELEASE = "hiro-release.txt"
VERSION = "VERSION"


def folder_of(direct_url: str | None) -> Path | None:
    """The packages' folder an install record names: a wheel file (``archive_info``) in a folder that says its
    release (``VERSION``). None for an install from an index (PyPI) or a checkout. Pure but for the folder's check."""
    try:
        record = json.loads(direct_url or "")
    except ValueError:
        return None
    url = urlparse(record.get("url", "")) if isinstance(record, dict) else None
    if url is None or url.scheme != "file" or "archive_info" not in record:
        return None
    folder = Path(url2pathname(unquote(url.path))).parent
    return folder if (folder / VERSION).is_file() else None


def folder_of_wheel(path: Path) -> Path | None:
    """The packages' folder when ``path`` is one of its wheels (``hiro service install --from <the hiroleague
    wheel>``); None for anything else."""
    return path.parent if path.suffix == ".whl" and (path.parent / VERSION).is_file() else None


def installed_from() -> Path | None:
    """The folder of the core's packages this core was installed from; None when it wasn't (a checkout, PyPI)."""
    try:
        return folder_of(importlib.metadata.distribution("hiroleague").read_text("direct_url.json"))
    except importlib.metadata.PackageNotFoundError:
        return None


def wheel(folder: Path, package: str) -> Path | None:
    """``package``'s wheel in the folder (``hiro-channel-whatsapp`` → ``hiro_channel_whatsapp-<release>-....whl``)."""
    return next(iter(sorted(folder.glob(f"{package.replace('-', '_')}-*.whl"))), None)


def install_args(folder: Path, *, core: bool = True) -> list[str]:
    """What ``uv tool install`` of one of those wheels needs: the others beside it, and the versions to install with.
    The core takes every version its lock tested; a channel's own tool (``core=False``) only the core's packages at
    the release, since it may need other versions (WhatsApp's neonize, a newer protobuf than the core's). Both name
    the core's packages: a dev build's version is a pre-release to uv, which takes one only where a requirement or a
    constraint names it."""
    return ["--find-links", str(folder), "--constraints", str(folder / (CONSTRAINTS if core else RELEASE))]
