"""The core's own version, as it says it (the Versioning design, "The core's version"): one version and build for the
core, the SDK, the channels and both kits, and the release in which the kits last changed (``kits``: HIRO_KITS from
``hiro-work up``, else stamped in a release's packages; None when nothing says it: versions.kits). The welcome,
core.info and the admin say it.
"""

from __future__ import annotations

from typing import Any

from hiro_commons import versions

from .. import __version__


def said() -> dict[str, Any]:
    """What the welcome and core.info carry of the core's version: ``version``, ``build`` and ``kits``."""
    kits = versions.kits()
    return {"version": __version__, "build": versions.parse(__version__).build,
            "kits": kits.release if kits is not None else None}


def answer() -> dict[str, Any]:
    """The core's version answer for its admin's version line and About: the shape an app's health answer has
    (the UI kit's ``PieceVersion``), with no ``built_with``, ``behind`` or ``core``: it is the core."""
    v = versions.parse(__version__)
    kits = versions.kits()
    return {"version": __version__, "build": v.build, "dev": v.dev, "edited": v.edited, "built_with": None,
            "behind": None, "needs_core": None, "core": None, "kits": kits.release if kits is not None else None}


def of_extension(info: dict[str, Any]) -> dict[str, Any]:
    """What the Extensions page shows of an extension's version, from what it said at sign-in: its version and build,
    the Hiro League release it is built with ("" for a channel: it carries the core's version), whether it is behind
    (the kits changed after that release; None when either isn't known), and the release it needs when it is built
    with a newer core than this one."""
    version = str(info.get("version") or "")
    build = info.get("build")
    built_with = str(info.get("built_with") or "")
    kits = versions.kits()
    return {
        "version": version,
        "build": build if isinstance(build, int) else versions.parse(version).build,
        "built_with": built_with,
        "behind": versions.behind(built_with, kits.release if kits is not None else None),
        "needs_core": versions.needs_newer_core(built_with, __version__),
    }
