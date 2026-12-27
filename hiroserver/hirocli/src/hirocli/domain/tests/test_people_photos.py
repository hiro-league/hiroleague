"""Each person's photo: kept square and upright, one a person, gone with them."""

from __future__ import annotations

import io
import logging
from pathlib import Path

import pytest
from PIL import Image

from hirocli.domain.events import DomainEventType, get_domain_event_bus
from hirocli.domain.people import PeopleError, Person, add_person, remove_person
from hirocli.domain.people_photos import PHOTO_MAX_BYTES, photo_path, photo_version, remove_photo, set_photo

RED, BLUE = (220, 20, 20), (20, 20, 220)


@pytest.fixture
def mia(tmp_path: Path) -> Person:
    add_person(tmp_path, name="Sam", role_id="owner")
    return add_person(tmp_path, name="Mia", role_id="kid")


def _picture(kind: str = "JPEG", *, turned: bool = False) -> bytes:
    """Red above, blue below, taller than wide; ``turned``: as a phone held on its side keeps it."""
    im = Image.new("RGB", (60, 100), RED)
    im.paste(BLUE, (0, 50, 60, 100))
    out = io.BytesIO()
    if turned:
        exif = Image.Exif()
        exif[0x0112] = 6  # turn it a quarter clockwise to see it upright
        im.rotate(90, expand=True).save(out, format=kind, exif=exif, quality=95)
    else:
        im.save(out, format=kind)
    return out.getvalue()


def _colours(path: Path) -> tuple[bool, bool]:
    """Whether the middle of the top is red, and of the bottom blue."""
    with Image.open(path) as im:
        assert (im.format, im.size) == ("WEBP", (512, 512))
        top, bottom = im.convert("RGB").getpixel((256, 60)), im.convert("RGB").getpixel((256, 450))
    return top[0] > 150 > top[2], bottom[2] > 150 > bottom[0]


@pytest.mark.parametrize("image", [_picture(), _picture("PNG"), _picture(turned=True)], ids=["jpg", "png", "turned"])
def test_a_photo_is_kept_square_and_upright(tmp_path: Path, mia: Person, image: bytes) -> None:
    assert (photo_version(tmp_path, mia.person_id), photo_path(tmp_path, mia.person_id)) == ("", None)
    version = set_photo(tmp_path, mia.person_id, image)
    path = photo_path(tmp_path, mia.person_id)
    assert version and path is not None
    assert _colours(path) == (True, True)


def test_a_new_photo_takes_the_old_ones_place(tmp_path: Path, mia: Person) -> None:
    set_photo(tmp_path, mia.person_id, _picture())
    set_photo(tmp_path, mia.person_id, _picture("PNG"))
    path = photo_path(tmp_path, mia.person_id)
    assert path is not None and [p.name for p in path.parent.iterdir()] == [path.name]


@pytest.mark.parametrize("image", [b"", b"not a picture", b"%!PS-Adobe-3.0 EPSF-3.0\n", _picture()[:300]],
                         ids=["empty", "words", "another kind", "cut short"])
def test_a_file_that_is_no_photo_is_refused_and_the_old_one_stays(
    tmp_path: Path, mia: Person, image: bytes, caplog: pytest.LogCaptureFixture
) -> None:
    version = set_photo(tmp_path, mia.person_id, _picture())
    with caplog.at_level(logging.WARNING), pytest.raises(PeopleError, match="can't be read as a photo"):
        set_photo(tmp_path, mia.person_id, image)
    assert photo_version(tmp_path, mia.person_id) == version


def test_a_photo_too_big_and_one_for_nobody_are_refused(tmp_path: Path, mia: Person) -> None:
    with pytest.raises(PeopleError, match="bigger than 20 MB"):
        set_photo(tmp_path, mia.person_id, b"x" * (PHOTO_MAX_BYTES + 1))
    for call in (lambda: set_photo(tmp_path, "../../nobody", _picture()), lambda: remove_photo(tmp_path, "nobody")):
        with pytest.raises(PeopleError, match="isn't in the family list"):
            call()
    assert photo_path(tmp_path, "../../nobody") is None


def test_it_goes_when_taken_away_and_with_its_person(tmp_path: Path, mia: Person) -> None:
    set_photo(tmp_path, mia.person_id, _picture())
    path = photo_path(tmp_path, mia.person_id)
    remove_photo(tmp_path, mia.person_id)
    remove_photo(tmp_path, mia.person_id)  # nothing to take away: no error
    assert path is not None and not path.exists()
    set_photo(tmp_path, mia.person_id, _picture())
    remove_person(tmp_path, mia.person_id)
    assert not path.exists()


def test_everyone_who_keeps_the_family_list_is_told(tmp_path: Path, mia: Person, monkeypatch: pytest.MonkeyPatch) -> None:
    told = []
    monkeypatch.setattr(get_domain_event_bus(), "publish", told.append)
    set_photo(tmp_path, mia.person_id, _picture())
    assert [(e.type, e.payload) for e in told] == [
        (DomainEventType.PEOPLE_CHANGED, {"what": "person_photo", "person_id": mia.person_id})]
