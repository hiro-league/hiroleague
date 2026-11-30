"""The setup link (Onboarding, phase 4): one link at a time, only its hash kept, good only while nobody is the owner,
spent when the owner is made."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from hirocli.domain.admin_sign_in import give_sign_in
from hirocli.domain.db import db_path
from hirocli.domain.people import add_person
from hirocli.domain.setup_link import SetupLinkError, link_url, new_code, spend, state_of


def test_a_link_works_until_a_new_one_replaces_it(tmp_path: Path) -> None:
    first = new_code(tmp_path)
    assert state_of(tmp_path, first) == "good"
    second = new_code(tmp_path)
    assert (state_of(tmp_path, first), state_of(tmp_path, second)) == ("used", "good")
    assert state_of(tmp_path, "") == "used"


def test_only_the_codes_hash_is_kept(tmp_path: Path) -> None:
    code = new_code(tmp_path)
    with sqlite3.connect(db_path(tmp_path)) as conn:
        rows = conn.execute("SELECT * FROM setup_link").fetchall()
    assert len(rows) == 1 and code not in repr(rows)


def test_spent_once_the_owner_is_made_and_refused_after(tmp_path: Path) -> None:
    code = new_code(tmp_path)
    owner = add_person(tmp_path, name="Sam", role_id="owner")
    give_sign_in(tmp_path, owner.person_id, sign_in="sam", password="correct horse")
    assert state_of(tmp_path, code) == "owner"
    spend(tmp_path)
    with pytest.raises(SetupLinkError, match="owner already"):
        new_code(tmp_path)


def test_the_code_rides_after_the_hash(tmp_path: Path) -> None:
    assert link_url("http://hiro.local/", "abc") == "http://hiro.local/welcome#abc"
