"""What one test leaves process-wide doesn't reach the next (conftest.py, `_process_wide_choices_stay_with_their_test`).
The two tests run in order in one process; under xdist the second may run alone, and passes the same."""

from __future__ import annotations

import os
from pathlib import Path

from hiro_commons import switchboard

from hirocli.constants import ENV_DATA_DIR
from hirocli.domain import workspace


def test_a_test_that_leaves_a_board_a_service_pin_and_a_switchboard_file() -> None:
    os.environ[switchboard.ENV] = "C:/nowhere/switchboard.json"
    switchboard._board = switchboard.Switchboard(live=False, place="env9")
    workspace._FIND_THE_SERVICE = True
    workspace._PINNED_SERVICE = Path("C:/nowhere/service-data")
    os.environ[ENV_DATA_DIR] = str(workspace._PINNED_SERVICE)


def test_the_next_test_starts_on_the_real_board_and_its_own_folder() -> None:
    assert switchboard.ENV not in os.environ and switchboard.board().live
    assert not workspace._FIND_THE_SERVICE and workspace._PINNED_SERVICE is None
    assert ENV_DATA_DIR not in os.environ
