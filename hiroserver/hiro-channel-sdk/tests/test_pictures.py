"""An app's own picture (pictures.py): what may be one, and that it comes over the wire as it was."""

from pathlib import Path

import pytest

from hiro_channel_sdk.pictures import PICTURE_MAX_BYTES, AppPicture, PictureError, picture_path

PNG = b"\x89PNG\r\n\x1a\n" + b"dots"
WEBP = b"RIFF\x10\x00\x00\x00WEBP" + b"dots"


def test_a_png_or_a_webp_told_by_its_first_bytes() -> None:
    assert AppPicture.of(PNG).type == "image/png" and AppPicture.of(WEBP).type == "image/webp"
    for data in (b"", b"<svg onload='x'/>", b"GIF89a"):
        with pytest.raises(PictureError, match="PNG or a WebP"):
            AppPicture.of(data)
    with pytest.raises(PictureError, match="at most 512 KB"):
        AppPicture.of(PNG + b"0" * PICTURE_MAX_BYTES)


def test_over_the_wire_and_back() -> None:
    picture = AppPicture.of(WEBP)
    assert AppPicture.from_wire(picture.wire()) == picture
    for answer in ({}, {"data": "not base64!"}, {"data": "PHN2Zz4="}):
        with pytest.raises(PictureError):
            AppPicture.from_wire(answer)


def test_a_file_that_isnt_there_is_named(tmp_path: Path) -> None:
    with pytest.raises(PictureError, match="app-picture.webp"):
        AppPicture.read(tmp_path / "app-picture.webp")


def test_no_picture_has_no_address() -> None:
    assert picture_path("net", "abc") == "apps/net/picture?v=abc" and picture_path("net", "") == ""
