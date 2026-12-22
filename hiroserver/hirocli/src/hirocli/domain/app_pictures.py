"""The pictures the grid of apps shows: each app's own, as it ships in its build, and the core's.

An app declares its picture by its hash; the core asks for the image when the hash is new (runtime/app_pictures.py) and
keeps it here, so the grid shows it in every app also while that app is away. It goes with the app's record
(extensions.remove_paired_extension).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from hiro_channel_sdk.pictures import AppPicture
from hiro_commons.sqlite import opened

from .db import db_path, ensure_db

_CORE_PICTURE = Path(__file__).resolve().parents[1] / "core-picture.webp"


@lru_cache(maxsize=1)
def core_picture() -> AppPicture:
    """Hiro Core's own, from its package."""
    return AppPicture.read(_CORE_PICTURE)


def hashes(workspace_path: Path) -> dict[str, str]:
    """Each app's picture kept, as {extension id: its hash}."""
    ensure_db(workspace_path)
    with opened(db_path(workspace_path)) as conn:
        return {str(eid): str(h) for eid, h in conn.execute("SELECT extension_id, hash FROM app_pictures")}


def read(workspace_path: Path, extension_id: str) -> AppPicture | None:
    ensure_db(workspace_path)
    with opened(db_path(workspace_path)) as conn:
        row = conn.execute("SELECT data FROM app_pictures WHERE extension_id = ?", (extension_id,)).fetchone()
    return AppPicture.of(bytes(row[0])) if row is not None else None


def keep(workspace_path: Path, extension_id: str, picture: AppPicture | None) -> None:
    """Keep an app's picture in place of the one before; None: it has none any more."""
    ensure_db(workspace_path)
    with opened(db_path(workspace_path)) as conn:
        if picture is None:
            conn.execute("DELETE FROM app_pictures WHERE extension_id = ?", (extension_id,))
        else:
            conn.execute(
                "INSERT INTO app_pictures (extension_id, hash, data) VALUES (?, ?, ?) "
                "ON CONFLICT (extension_id) DO UPDATE SET hash = excluded.hash, data = excluded.data",
                (extension_id, picture.hash, picture.data),
            )
        conn.commit()
