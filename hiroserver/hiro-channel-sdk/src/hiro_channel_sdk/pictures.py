"""An app's own picture: the large image the grid of apps shows for it, shipped in the app's build beside its name and
description. The app declares it by its hash (`ExtensionInfo.picture`); the core asks for the image itself only when
that hash is new (`extension.picture`), keeps it, and hands it to every app's grid (`sites.picture`).

PNG or WebP alone, told by their first bytes: an SVG can carry a script, and this one is shown on every app's pages.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PICTURE_MAX_BYTES = 512 * 1024


class PictureError(ValueError):
    """Not a picture an app may have. The message is for people."""


def _kind(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@dataclass(frozen=True)
class AppPicture:
    """The image, its type and its hash (what says it changed)."""

    data: bytes = field(repr=False)
    type: str
    hash: str

    @classmethod
    def of(cls, data: bytes) -> AppPicture:
        kind = _kind(data)
        if kind is None:
            raise PictureError("An app's picture is a PNG or a WebP image.")
        if len(data) > PICTURE_MAX_BYTES:
            raise PictureError(f"An app's picture is at most {PICTURE_MAX_BYTES // 1024} KB; this one is "
                               f"{len(data) // 1024} KB.")
        return cls(data=data, type=kind, hash=hashlib.sha256(data).hexdigest()[:16])

    @classmethod
    def read(cls, path: Path) -> AppPicture:
        try:
            return cls.of(path.read_bytes())
        except OSError as exc:
            raise PictureError(f"The app's picture can't be read: {path.name}.") from exc

    @classmethod
    def from_wire(cls, answer: dict[str, Any]) -> AppPicture:
        """The image in an `extension.picture` or `sites.picture` answer; its type and hash are worked out here."""
        try:
            return cls.of(base64.b64decode(str(answer["data"]), validate=True))
        except (KeyError, binascii.Error) as exc:
            raise PictureError("The answer holds no picture.") from exc

    def wire(self) -> dict[str, Any]:
        return {"type": self.type, "hash": self.hash, "data": base64.b64encode(self.data).decode("ascii")}

    def headers(self, asked: str) -> dict[str, str]:
        """For the page that shows it: an address that names this very image (`?v=<hash>`) is kept a year, any other is
        asked again each time."""
        keep = "private, max-age=31536000, immutable" if asked == self.hash else "no-cache"
        return {"Cache-Control": keep, "X-Content-Type-Options": "nosniff"}


def picture_path(extension: str, picture_hash: str) -> str:
    """Where a page finds an app's picture, under its own backend's /api/: the core and every app answer it alike."""
    return f"apps/{extension}/picture?v={picture_hash}" if picture_hash else ""
