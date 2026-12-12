"""Whose phone a person may pair, move or remove in the admin (Ground B, Michel's call).

A phone belongs to a person, and the core treats what it sends as that person: a phone that is the owner's reads the
owner's chats and memory. So a phone is paired only by its own person, signed in as themself; only an owner pairs one
for someone else. The Devices right keeps the safe parts (seeing and removing phones), never an owner's phone.

The device tools (``tools/device.py``) apply these rules to every call's caller, on every way in (Ground B phase 11):
the owner at this machine (the control port, the `hiro` command) and the owner before setup are owner-grade.
"""

from __future__ import annotations


class DeviceRefused(ValueError):
    """An expected "no", in words for the person (a ``ValueError``: the control port answers it as the tool's no)."""


def pairing_person(asker_id: str, asker_owner: bool, wanted: str | None) -> str:
    """Whose the phone paired with a new code will be: an owner names anyone (themself by default); anyone else only
    themself."""
    if asker_owner:
        return wanted or asker_id
    if wanted and wanted != asker_id:
        raise DeviceRefused("Only an owner pairs a phone for someone else: each person pairs their own, signed in as themself.")
    return asker_id


def check_move(asker_id: str, asker_owner: bool, *, phone_is_an_owners: bool, to_person: str) -> None:
    """Giving a paired phone to a person: an owner moves any; anyone else takes a phone only for themself, never an
    owner's phone."""
    if asker_owner:
        return
    if phone_is_an_owners:
        raise DeviceRefused("Only an owner can change an owner's phone.")
    if to_person != asker_id:
        raise DeviceRefused("Only an owner gives a phone to someone else.")


def check_remove(asker_owner: bool, *, phone_is_an_owners: bool) -> None:
    """Removing a paired phone: anyone with the Devices right, except an owner's phone."""
    if phone_is_an_owners and not asker_owner:
        raise DeviceRefused("Only an owner can remove an owner's phone.")
