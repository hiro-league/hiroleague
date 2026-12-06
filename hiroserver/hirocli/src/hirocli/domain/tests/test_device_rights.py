"""Whose phone a person may pair, move or remove (Ground B): each person pairs their own; only an owner acts for
someone else, and an owner's phone is the owners' alone."""

from __future__ import annotations

import pytest

from hirocli.domain.device_rights import DeviceRefused, check_move, check_remove, pairing_person


def test_a_code_with_no_person_is_the_askers_own() -> None:
    assert pairing_person("p-kid", False, None) == "p-kid"
    assert pairing_person("p-owner", True, None) == "p-owner"  # never an empty "the owner" default


def test_only_an_owner_pairs_a_phone_for_someone_else() -> None:
    assert pairing_person("p-owner", True, "p-kid") == "p-kid"
    assert pairing_person("p-mum", False, "p-mum") == "p-mum"
    with pytest.raises(DeviceRefused, match="Only an owner"):
        pairing_person("p-mum", False, "p-owner")  # the Devices right can't pair a phone as the owner
    with pytest.raises(DeviceRefused):
        pairing_person("p-mum", False, "p-kid")


def test_moving_a_phone() -> None:
    check_move("p-owner", True, phone_is_an_owners=True, to_person="p-kid")
    check_move("p-mum", False, phone_is_an_owners=False, to_person="p-mum")
    with pytest.raises(DeviceRefused, match="someone else"):
        check_move("p-mum", False, phone_is_an_owners=False, to_person="p-owner")  # can't make a phone the owner's
    with pytest.raises(DeviceRefused, match="owner's phone"):
        check_move("p-mum", False, phone_is_an_owners=True, to_person="p-mum")  # can't take the owner's phone


def test_removing_a_phone() -> None:
    check_remove(False, phone_is_an_owners=False)
    check_remove(True, phone_is_an_owners=True)
    with pytest.raises(DeviceRefused, match="owner's phone"):
        check_remove(False, phone_is_an_owners=True)
