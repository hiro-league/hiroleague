"""The version reader: which version and build a piece runs (the Versioning design, §4 and §8).

One string carries both, as the build kit's version rule makes it (build-kit/work/version_rule.py): ``0.3.14+b87`` for
a release, ``0.3.15.dev4+g1a2b3c4d5`` for a dev build (``.dirty`` with uncommitted edits). Where a piece finds it:

1. **Handed to the process:** ``HIRO_VERSION`` (the piece's own) and ``HIRO_BUILT_WITH`` (an app's: the Hiro League
   release whose kits and SDK it took), set by an app's image and by ``hiro-work up``.
2. **Else stamped in its package:** the version a real package was built with (the core's packages, a packaged app's
   wheel, the kits' wheels beside it). An app's ``built_with`` is then its backend kit's version.

The core also reads where the kits last changed (the version rule's ``kits_of``): ``HIRO_KITS``, handed by
``hiro-work up``, else stamped in the core's packages (``_kits.py``). An app built with an older release is **behind**
(``behind``); with neither, nobody is said to be behind.

The reader never runs git: the version rule does, at build. A process the core starts for a channel inherits the
core's ``HIRO_VERSION``, which is the channel's too (one number for the core repo); the core takes both out of the
environment of anything it installs or starts for an app (``without_handed``).
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _metadata_version

HANDED_VERSION = "HIRO_VERSION"
HANDED_BUILT_WITH = "HIRO_BUILT_WITH"
HANDED_KITS = "HIRO_KITS"  # the core's: the release in which the kits last changed
HANDED = (HANDED_VERSION, HANDED_BUILT_WITH, HANDED_KITS)
KIT = "hiro-extension-kit"  # its stamped version is the Hiro League release an app is built with

log = logging.getLogger(__name__)

_CARRIED = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:\.dev(\d+))?(?:\+(.*))?")


@dataclass(frozen=True)
class Version:
    """A version as a piece runs it. ``build`` is a release's; any other build (a dev build, a version file's line
    read from an editable install) has none."""

    carried: str
    numbers: tuple[int, int, int]
    build: int | None = None
    edited: bool = False

    @property
    def release(self) -> str:
        """The three numbers people read and comparisons use: a dev build counts as the patch it leads to."""
        return ".".join(map(str, self.numbers))

    @property
    def dev(self) -> bool:
        return self.build is None

    def __str__(self) -> str:
        return self.carried


UNKNOWN = Version("0.0.0+unknown", (0, 0, 0))


def parse(carried: str) -> Version:
    """The version a carried string says; UNKNOWN for one that isn't major.minor.patch. Pure."""
    m = _CARRIED.fullmatch(carried.strip())
    if not m:
        return UNKNOWN
    local = (m[5] or "").split(".")
    build = next((int(part[1:]) for part in local if re.fullmatch(r"b\d+", part)), None)
    return Version(carried.strip(), (int(m[1]), int(m[2]), int(m[3])), build if m[4] is None else None,
                   edited="dirty" in local)


def order(carried: str) -> tuple[tuple[int, ...], int, int, int]:
    """A sort key for which of two builds of one piece is newer (an upgrade goes only forward): the numbers, then a
    dev build before the release it leads to and by its commits since the last tag, then the build. A version that
    isn't the rule's (0.1.523+g1a2b3c4d5, written by an older deploy) sorts by its numbers. Pure."""
    m = re.match(r"(\d+(?:\.\d+)*)(?:\.dev(\d+))?", carried.strip())
    if not m:
        return ((), 0, 0, 0)
    numbers = tuple(int(n) for n in m[1].split("."))
    numbers += (0,) * (3 - len(numbers))
    return numbers, 0 if m[2] is not None else 1, int(m[2] or 0), parse(carried).build or 0


def stamped(package: str) -> Version | None:
    """The version stamped in an installed package's metadata; None when it isn't installed."""
    try:
        return parse(_metadata_version(package))
    except PackageNotFoundError:
        return None


def of(package: str) -> Version:
    """The version of the piece this process runs, ``package`` its own package: handed, else stamped."""
    handed = os.environ.get(HANDED_VERSION, "").strip()
    if handed:
        return parse(handed)
    found = stamped(package)
    if found is None:
        log.warning("Versions: %s isn't installed, so its version is unknown", package)
        return UNKNOWN
    return found


def built_with() -> Version | None:
    """The Hiro League release an app is built with: handed, else its backend kit's stamped version; None outside an
    app (no kit installed)."""
    handed = os.environ.get(HANDED_BUILT_WITH, "").strip()
    return parse(handed) if handed else stamped(KIT)


def without_handed(env: dict[str, str]) -> dict[str, str]:
    """An environment for a process that is another piece (an app the core installs or upgrades): the core's own
    versions taken out, so that piece reads its own."""
    return {k: v for k, v in env.items() if k not in HANDED}


def kits() -> Version | None:
    """The release in which the kits last changed: handed to the core (``hiro-work up``), else stamped in the core's
    packages (``hiro_commons/_kits.py``, written by the packager into its build copy only: a checkout has none);
    None when nothing says it."""
    handed = os.environ.get(HANDED_KITS, "").strip()
    if handed:
        return parse(handed)
    try:
        from hiro_commons._kits import KITS  # type: ignore[import-not-found]  # only in a release's packages
    except ImportError:  # a checkout, or a build before the first release: nobody is said to be behind
        return None
    return parse(KITS) if str(KITS).strip() else None


def _known(carried: str | None) -> Version | None:
    found = parse(carried) if carried else None
    return None if found is None or found is UNKNOWN else found


def behind(built_with: str | None, kits_release: str | None) -> bool | None:
    """Whether an app built with ``built_with`` is behind: the kits changed in a later release (``kits_release``).
    None when either isn't known. Compares the three numbers only. Pure."""
    built, changed = _known(built_with), _known(kits_release)
    if built is None or changed is None:
        return None
    return built.numbers < changed.numbers


def needs_newer_core(built_with: str | None, core: str | None) -> str | None:
    """The release an app needs when it is built with a newer Hiro League than ``core``, else None (also when either
    isn't known). A dev build counts as the patch it leads to. Pure."""
    built, running = _known(built_with), _known(core)
    if built is None or running is None or built.numbers <= running.numbers:
        return None
    return built.release
