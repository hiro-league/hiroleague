"""Phase 6: the family list, its roles, and the admin's own sign-in."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest

from hirocli.domain.admin_sign_in import (
    check_password,
    end_session,
    give_sign_in,
    hash_password,
    password_matches,
    session_person,
    start_session,
)
from hiro_commons.sqlite import opened

from hirocli.domain import db
from hirocli.domain.db import db_path, ensure_db
from hirocli.domain.people import (
    DEFAULT_ROLES,
    PeopleError,
    add_person,
    add_role,
    anyone_signs_in,
    clear_sign_in,
    find_by_number,
    list_people,
    list_roles,
    remove_person,
    remove_role,
    rename_role,
    update_person,
)


def test_owner_adult_and_kid_are_there_from_the_start(tmp_path: Path) -> None:
    roles = list_roles(tmp_path)
    assert [(r.role_id, r.name, r.built_in) for r in roles] == [
        ("owner", "Owner", True),
        ("adult", "Adult", False),
        ("kid", "Kid", False),
    ]


def test_two_first_reads_at_once_seed_the_roles_once(tmp_path: Path) -> None:
    # The other first read has found no roles and is inserting them, not committed yet, when this one looks
    ensure_db(tmp_path)
    other = sqlite3.connect(str(db_path(tmp_path)), check_same_thread=False)
    other.execute("BEGIN IMMEDIATE")
    other.executemany("INSERT INTO roles (role_id, name, built_in, position, admin) VALUES (?, ?, ?, ?, ?)",
                      [(rid, name, int(built_in), pos, int(rid == "owner"))
                       for pos, (rid, name, built_in) in enumerate(DEFAULT_ROLES)])
    commit = threading.Timer(0.3, other.commit)
    commit.start()
    try:
        roles = list_roles(tmp_path)  # failed on roles.role_id: both inserted
    finally:
        commit.join()
        other.close()
    assert [r.role_id for r in roles] == ["owner", "adult", "kid"]


def test_people_are_listed_by_role_then_name(tmp_path: Path) -> None:
    add_person(tmp_path, name="Nour", role_id="kid")
    add_person(tmp_path, name="Mona", role_id="adult", whatsapp="+20 100 000 0002")
    add_person(tmp_path, name="Michel", role_id="owner")
    people = list_people(tmp_path)
    assert [p.name for p in people] == ["Michel", "Mona", "Nour"]
    assert people[1].whatsapp == "201000000002"


def test_a_number_belongs_to_one_person_and_needs_the_country_code(tmp_path: Path) -> None:
    add_person(tmp_path, name="Mona", role_id="adult", whatsapp="201000000002")
    with pytest.raises(PeopleError, match="already has that WhatsApp number"):
        add_person(tmp_path, name="Sara", role_id="adult", whatsapp="+20 100 000 0002")
    with pytest.raises(PeopleError, match="country code"):
        add_person(tmp_path, name="Sara", role_id="adult", whatsapp="1234")
    assert find_by_number(tmp_path, "+20-100-000-0002").name == "Mona"


def test_reminders_reach_a_person_on_whatsapp_until_they_choose_otherwise(tmp_path: Path) -> None:
    mona = add_person(tmp_path, name="Mona", role_id="adult", whatsapp="201000000002")
    assert mona.whatsapp_reminders is True
    update_person(tmp_path, mona.person_id, whatsapp_reminders=False)
    assert list_people(tmp_path)[-1].whatsapp_reminders is False
    sara = add_person(tmp_path, name="Sara", role_id="adult", whatsapp_reminders=False)
    assert sara.public()["whatsapp_reminders"] is False


def test_hiro_writes_first_to_an_owner_and_to_nobody_else_until_the_owner_chooses(tmp_path: Path) -> None:
    michel = add_person(tmp_path, name="Michel", role_id="owner")
    maro = add_person(tmp_path, name="Maro", role_id="kid")
    assert michel.hiro_writes_first is True and maro.hiro_writes_first is False
    assert {p.name: p.hiro_writes_first for p in list_people(tmp_path)} == {"Michel": True, "Maro": False}
    # The owner switches, person by person
    assert update_person(tmp_path, maro.person_id, hiro_writes_first=True).public()["hiro_writes_first"] is True
    update_person(tmp_path, michel.person_id, hiro_writes_first=False)
    assert {p.name: p.hiro_writes_first for p in list_people(tmp_path)} == {"Michel": False, "Maro": True}
    # A switch the owner chose stays through a change of roles and of anything else
    assert update_person(tmp_path, maro.person_id, role_ids=["adult"], name="Maro").hiro_writes_first is True
    add_person(tmp_path, name="Second owner", role_id="owner")
    assert update_person(tmp_path, michel.person_id, role_ids=["adult"]).hiro_writes_first is False
    # One never chosen follows their roles
    sara = add_person(tmp_path, name="Sara", role_id="adult")
    assert update_person(tmp_path, sara.person_id, role_ids=["owner", "adult"]).hiro_writes_first is True
    assert add_person(tmp_path, name="Nour", role_id="kid", hiro_writes_first=True).hiro_writes_first is True


def test_a_family_list_from_before_the_switch_gains_it_unchosen(tmp_path: Path) -> None:
    michel = add_person(tmp_path, name="Michel", role_id="owner")
    maro = add_person(tmp_path, name="Maro", role_id="kid")
    update_person(tmp_path, maro.person_id, hiro_writes_first=True)
    with opened(db_path(tmp_path)) as conn:
        conn.execute("ALTER TABLE people DROP COLUMN hiro_writes_first")  # the table as an older release left it
        db._add_missing_columns(conn)  # what the next start does
    assert {p.name: p.hiro_writes_first for p in list_people(tmp_path)} == {"Michel": True, "Maro": False}
    assert michel.person_id in {p.person_id for p in list_people(tmp_path)}  # every row is kept


def test_an_unknown_role_is_refused(tmp_path: Path) -> None:
    with pytest.raises(PeopleError, match="no role"):
        add_person(tmp_path, name="Sara", role_id="guest")


def test_the_only_owner_stays_owner(tmp_path: Path) -> None:
    michel = add_person(tmp_path, name="Michel", role_id="owner")
    with pytest.raises(PeopleError, match="only Owner"):
        update_person(tmp_path, michel.person_id, role_id="adult")
    with pytest.raises(PeopleError, match="only Owner"):
        remove_person(tmp_path, michel.person_id)
    add_person(tmp_path, name="Mona", role_id="owner")
    assert update_person(tmp_path, michel.person_id, role_id="adult").role_id == "adult"


def test_roles_can_be_added_renamed_and_removed_but_not_owner_or_one_in_use(tmp_path: Path) -> None:
    guest = add_role(tmp_path, "Guest")
    assert guest.role_id == "guest"
    assert add_role(tmp_path, "Guest!").role_id == "guest-2"
    with pytest.raises(PeopleError, match="already a role"):
        add_role(tmp_path, "guest")
    assert rename_role(tmp_path, "guest", "Visitor").name == "Visitor"
    with pytest.raises(PeopleError, match="built in"):
        rename_role(tmp_path, "owner", "Boss")
    sara = add_person(tmp_path, name="Sara", role_id="guest")
    with pytest.raises(PeopleError, match="still given to Sara"):
        remove_role(tmp_path, "guest")
    update_person(tmp_path, sara.person_id, role_id="adult")
    remove_role(tmp_path, "guest")
    with pytest.raises(PeopleError, match="built in"):
        remove_role(tmp_path, "owner")


def test_passwords_are_hashed_and_checked() -> None:
    stored = hash_password("correct horse")
    assert stored.startswith("scrypt$") and "correct horse" not in stored
    assert password_matches("correct horse", stored)
    assert not password_matches("wrong horse", stored)
    with pytest.raises(PeopleError, match="at least 8"):
        hash_password("short")


def test_sign_in_and_sessions(tmp_path: Path) -> None:
    assert not anyone_signs_in(tmp_path)
    michel = add_person(tmp_path, name="Michel", role_id="owner")
    give_sign_in(tmp_path, michel.person_id, sign_in="michel", password="correct horse")
    assert anyone_signs_in(tmp_path)
    assert check_password(tmp_path, "MICHEL", "correct horse").person_id == michel.person_id
    assert check_password(tmp_path, "michel", "wrong horse") is None
    assert check_password(tmp_path, "nobody", "correct horse") is None

    token, _ = start_session(tmp_path, michel.person_id)
    assert session_person(tmp_path, token).name == "Michel"
    assert session_person(tmp_path, "made-up") is None
    end_session(tmp_path, token)
    assert session_person(tmp_path, token) is None


def test_someone_signed_in_by_an_offered_way_has_a_session_without_a_password(tmp_path: Path) -> None:
    """Home Assistant's login (an extension's offered way) gives a person a session though they have no name and
    password of their own; removing them still ends it."""
    mark = add_person(tmp_path, name="Mark", role_id="adult")
    assert mark.sign_in is None
    token, _ = start_session(tmp_path, mark.person_id)
    assert session_person(tmp_path, token).name == "Mark"
    remove_person(tmp_path, mark.person_id)
    assert session_person(tmp_path, token) is None


def test_a_new_password_ends_the_old_sessions(tmp_path: Path) -> None:
    michel = add_person(tmp_path, name="Michel", role_id="owner")
    give_sign_in(tmp_path, michel.person_id, sign_in="michel", password="correct horse")
    token, _ = start_session(tmp_path, michel.person_id)
    give_sign_in(tmp_path, michel.person_id, sign_in="michel", password="battery staple")
    assert session_person(tmp_path, token) is None


def test_the_last_sign_in_is_kept_and_names_are_unique(tmp_path: Path) -> None:
    michel = add_person(tmp_path, name="Michel", role_id="owner")
    mona = add_person(tmp_path, name="Mona", role_id="adult")
    give_sign_in(tmp_path, michel.person_id, sign_in="michel", password="correct horse")
    with pytest.raises(PeopleError, match="already signs in as"):
        give_sign_in(tmp_path, mona.person_id, sign_in="Michel", password="correct horse")
    with pytest.raises(PeopleError, match="only one who can sign in"):
        clear_sign_in(tmp_path, michel.person_id)
    give_sign_in(tmp_path, mona.person_id, sign_in="mona", password="correct horse")
    token, _ = start_session(tmp_path, mona.person_id)
    clear_sign_in(tmp_path, mona.person_id)
    assert session_person(tmp_path, token) is None
    with pytest.raises(PeopleError, match="spaces"):
        give_sign_in(tmp_path, mona.person_id, sign_in="mona h", password="correct horse")


def test_how_hiro_replies_to_a_person_is_theirs_and_starts_as_the_houses(tmp_path: Path) -> None:
    mona = add_person(tmp_path, name="Mona", role_id="adult")
    assert mona.replies_with == "" == mona.public()["replies_with"]
    assert update_person(tmp_path, mona.person_id, replies_with="voice").replies_with == "voice"
    assert update_person(tmp_path, mona.person_id, name="Mona H").replies_with == "voice"  # not named: left as it is
    assert list_people(tmp_path)[-1].replies_with == "voice"
    assert update_person(tmp_path, mona.person_id, replies_with="").replies_with == ""
    assert add_person(tmp_path, name="Sara", role_id="adult", replies_with="both").replies_with == "both"
    with pytest.raises(PeopleError, match="same, text, voice, both, random"):
        update_person(tmp_path, mona.person_id, replies_with="song")


def test_a_family_list_from_before_the_reply_setting_keeps_everyone(tmp_path: Path) -> None:
    mona = add_person(tmp_path, name="Mona", role_id="adult", whatsapp="+201112223334")
    with opened(db_path(tmp_path)) as conn:
        conn.execute("ALTER TABLE people DROP COLUMN replies_with")
        conn.commit()
    db._initialized.discard(str(tmp_path.resolve()))  # as a new process opens it
    assert list_people(tmp_path) == [mona]
