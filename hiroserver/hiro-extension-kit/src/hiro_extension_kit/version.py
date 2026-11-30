"""The version answer an app's health route adds (the Versioning design, "Someone opens an app"): its version and
build, whether it is a dev build and has uncommitted edits, the Hiro League release it is built with, the core it
talks to, whether it is behind (the kits changed in a later release than the one it is built with: it takes them at
its next deploy) and the release it needs when it is built with a newer core than the one it runs on. The UI kit's
menu footer and About read it from `GET /api/health`.

    class Health(VersionAnswer):
        status: str

    @router.get("/api/health")
    def health() -> Health:
        return Health.model_validate({"status": "ok", **answer()})
"""

from __future__ import annotations

from typing import Any

from hiro_commons import versions
from pydantic import BaseModel

from .extension import ext
from .hiroleague import link


class CoreRelease(BaseModel):
    """The core the app talks to: its version as carried, and its build (None for a dev build)."""

    version: str
    build: int | None


class VersionAnswer(BaseModel):
    version: str  # as carried: "0.1.7+b12", a dev build's "0.1.8.dev3+g1a2b3c4.dirty"
    build: int | None  # None for a dev build
    dev: bool
    edited: bool  # a dev build with uncommitted edits
    built_with: str | None  # the Hiro League release whose kits and SDK it took; None when not known
    behind: bool | None  # None when the core doesn't say where its kits last changed, or isn't reached yet
    needs_core: str | None  # the release it needs when the core it runs on is older, else None
    core: CoreRelease | None  # None until the core has welcomed it


def answer() -> dict[str, Any]:
    """The app's version answer now: its own version, and the core's as its welcome said it while the link is up."""
    own = versions.parse(ext().version)
    built = versions.built_with()
    built_with = built.carried if built is not None else None
    said = link.core_said if link.client.connected and link.core_said.get("version") else None
    core = CoreRelease(version=str(said["version"]),
                       build=said.get("build") if isinstance(said.get("build"), int) else None) if said else None
    return {
        "version": ext().version,
        "build": own.build,
        "dev": own.dev,
        "edited": own.edited,
        "built_with": built_with,
        "behind": versions.behind(built_with, said.get("kits")) if said else None,
        "needs_core": versions.needs_newer_core(built_with, core.version) if core else None,
        "core": core.model_dump() if core else None,
    }
