"""Each person's photo: one square picture, kept by the core for the whole family list.

A file per person, ``data/people_photos/<person_id>.webp``; no file means no photo, so a copy of the database without
the folder shows initials rather than broken pictures. It goes with its person, and is replaced, never kept in versions.
"""

from __future__ import annotations

import io
from pathlib import Path

from hiro_commons import files
from hiro_commons.constants.storage import PEOPLE_PHOTOS_DIR
from hiro_commons.log import Logger
from PIL import Image

from .conversation_channel_photo import square_webp
from .data_store import data_dir
from .people import PeopleError, Person, get_person, list_people, people_changed

log = Logger.get("PEOPLE")

PHOTO_MAX_BYTES = 20 * 1024 * 1024
_KINDS = ("JPEG", "PNG", "WEBP", "GIF")


def _photo_file(workspace_path: Path, person_id: str) -> Path:
    return data_dir(workspace_path) / PEOPLE_PHOTOS_DIR / f"{person_id}.webp"


def _known(workspace_path: Path, person_id: str) -> Person:
    """The person: a photo's file is named only after an id the family list holds."""
    person = get_person(workspace_path, person_id)
    if person is None:
        raise PeopleError("That person isn't in the family list.")
    return person


def photo_version(workspace_path: Path, person_id: str) -> str:
    """Which photo they have now, for its address (a new photo has a new one); "" = none."""
    try:
        return format(_photo_file(workspace_path, person_id).stat().st_mtime_ns, "x")
    except FileNotFoundError:
        return ""


def photo_path(workspace_path: Path, person_id: str) -> Path | None:
    """Their photo's file, None with no photo or no such person."""
    if get_person(workspace_path, person_id) is None:
        return None
    path = _photo_file(workspace_path, person_id)
    return path if path.is_file() else None


def photos(workspace_path: Path, have: dict[str, str]) -> dict[str, tuple[str, bytes | None]]:
    """Everyone's who has one: its version, and the picture itself where ``have`` holds another version or none."""
    out: dict[str, tuple[str, bytes | None]] = {}
    for person in list_people(workspace_path):
        version = photo_version(workspace_path, person.person_id)
        if not version:
            continue
        try:
            known = have.get(person.person_id) == version
            out[person.person_id] = (version, None if known else _photo_file(workspace_path, person.person_id).read_bytes())
        except FileNotFoundError:  # removed just now: they have none
            continue
    return out


def set_photo(workspace_path: Path, person_id: str, image: bytes) -> str:
    """Keep ``image`` as their photo, its middle cut square; answers its version."""
    person = _known(workspace_path, person_id)
    if len(image) > PHOTO_MAX_BYTES:
        raise PeopleError(f"The photo is bigger than {PHOTO_MAX_BYTES // (1024 * 1024)} MB.")
    try:
        # Opened as one of these kinds only: Pillow reads many more, some of them through other programs
        with Image.open(io.BytesIO(image), formats=_KINDS):
            pass
        square = square_webp(image)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        log.warning(f"⚠️ {person.name}'s photo can't be read", person_id=person_id, size=len(image), error=str(exc))
        raise PeopleError("That file can't be read as a photo. Use a JPG, PNG or WebP picture.") from exc
    files.write_bytes(_photo_file(workspace_path, person_id), square, keep_previous=False)
    log.info(f"✅ {person.name} has a new photo", person_id=person_id)
    people_changed(workspace_path, "person_photo", person_id=person_id)
    return photo_version(workspace_path, person_id)


def remove_photo(workspace_path: Path, person_id: str) -> None:
    person = _known(workspace_path, person_id)
    path = _photo_file(workspace_path, person_id)
    if not path.is_file():
        return
    path.unlink(missing_ok=True)
    log.info(f"✅ {person.name}'s photo is removed", person_id=person_id)
    people_changed(workspace_path, "person_photo", person_id=person_id)


def forget_photo(workspace_path: Path, person: Person) -> None:
    """The photo of a person just taken out of the family list. They are gone either way: a file that can't be deleted
    is only logged."""
    try:
        _photo_file(workspace_path, person.person_id).unlink(missing_ok=True)
    except OSError as exc:
        log.warning(f"⚠️ {person.name}'s photo is still on the disk", person_id=person.person_id, error=str(exc))
