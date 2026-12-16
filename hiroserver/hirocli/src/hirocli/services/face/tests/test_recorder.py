"""The face recorder's own rules. Drawing itself needs the browser:
it is seen on the PC (the task's pictures), not in the check."""

from __future__ import annotations

from hirocli.services.face import recorder


def test_the_page_is_the_cores_own_admin() -> None:
    assert recorder.page_address(7383) == "http://127.0.0.1:7383/face-bare"


def test_the_page_is_where_the_admins_pages_are_served_when_elsewhere() -> None:
    assert recorder.page_address(7300, "http://127.0.0.1:7302/") == "http://127.0.0.1:7302/face-bare"


def test_the_picture_is_taken_before_the_first_blink() -> None:
    # The face's first blink starts 1.2 s after its start; the first step only draws.
    steps = recorder.picture_steps()
    assert (steps - 1) * recorder.STEP_S < 1.2
    assert (steps - 1) * recorder.STEP_S >= 1.0  # the pose has settled

