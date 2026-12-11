"""Ground B phase 11: ending sign-ins (a person's, a phone's, an app's), the proofs an app still holds, and the one
caller every call names, with its one rights check."""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_channel_sdk.approvals import OWNER_ONLY

from hirocli.domain import callers, pairing, people, person_tokens, sign_ins
from hirocli.domain.access import set_rights
from hirocli.domain.admin_sign_in import give_sign_in, session_hash, session_person, start_session
from hirocli.domain.db import db_path
from hirocli.domain.events import DomainEventType
from hirocli.domain.extensions import add_paired_extension
from hirocli.domain.pairing import ApprovedDevice, load_approved_devices, upsert_approved_device
from hirocli.domain.people import add_person
from hirocli.runtime.request_handler import RequestRefused
from hirocli.runtime.sign_in_for_extensions import handle_sign_in_held


class _Bus:
    def __init__(self) -> None:
        self.events: list[Any] = []

    def publish(self, event: Any) -> None:
        self.events.append(event)

    def types(self) -> set[DomainEventType]:
        return {e.type for e in self.events}


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """The owner (Misho) and an Adult (Mona), each with a password, an admin session, a proof given to HomeHiro and to
    NetHiro, and a phone."""
    bus = _Bus()
    for module in (people, pairing, sign_ins):
        monkeypatch.setattr(module, "get_domain_event_bus", lambda: bus)
    misho = add_person(tmp_path, name="Misho", role_ids=["owner"])
    mona = add_person(tmp_path, name="Mona", role_ids=["adult"])
    homehiro = add_paired_extension(tmp_path, name="home", public_key="k1", info={"name": "home"})
    nethiro = add_paired_extension(tmp_path, name="net", public_key="k2", info={"name": "net"})
    out = SimpleNamespace(path=tmp_path, bus=bus, misho=misho, mona=mona, home=homehiro.extension_id,
                          net=nethiro.extension_id, sessions={}, proofs={})
    for person in (misho, mona):
        give_sign_in(tmp_path, person.person_id, sign_in=person.name.lower(), password="correct horse")
        out.sessions[person.person_id] = [start_session(tmp_path, person.person_id)[0] for _ in range(2)]
        out.proofs[person.person_id] = {app: person_tokens.issue(tmp_path, person.person_id, app)
                                        for app in (out.home, out.net)}
        upsert_approved_device(tmp_path, ApprovedDevice(device_id=f"phone-{person.name}", device_public_key="pk",
                                                        paired_at="2026-12-01T10:00:00Z", person_id=person.person_id))
    bus.events.clear()
    return out


def _signed_in(home: SimpleNamespace, person: Any) -> tuple[int, int, bool]:
    """How many of the person's admin sessions and proofs still work, and whether their phone is still paired."""
    sessions = sum(session_person(home.path, t) is not None for t in home.sessions[person.person_id])
    proofs = sum(person_tokens.person_of(home.path, t, app) is not None
                 for app, t in home.proofs[person.person_id].items())
    phone = any(d.device_id == f"phone-{person.name}" for d in load_approved_devices(home.path))
    return sessions, proofs, phone


# -- Ending sign-ins -------------------------------------------------------------------------------------------------


def test_removing_a_person_ends_their_sessions_proofs_and_phone_and_tells_the_gateway_and_the_apps(home) -> None:
    people.remove_person(home.path, home.mona.person_id)
    assert _signed_in(home, home.mona) == (0, 0, False)
    assert _signed_in(home, home.misho) == (2, 2, True)  # nobody else's
    assert {DomainEventType.DEVICES_CHANGED, DomainEventType.PEOPLE_CHANGED} <= home.bus.types()


def test_a_new_password_ticked_signs_them_out_but_this_browser_and_leaves_their_phone(home) -> None:
    keep = home.sessions[home.mona.person_id][0]
    give_sign_in(home.path, home.mona.person_id, sign_in="mona", password="battery staple",
                 sign_out_others=True, keep_session=session_hash(keep))
    assert _signed_in(home, home.mona) == (1, 0, True)
    assert session_person(home.path, keep) is not None
    assert DomainEventType.PEOPLE_CHANGED in home.bus.types()
    assert DomainEventType.DEVICES_CHANGED not in home.bus.types()


def test_a_new_password_unticked_ends_nothing(home) -> None:
    give_sign_in(home.path, home.mona.person_id, sign_in="mona", password="battery staple", sign_out_others=False)
    assert _signed_in(home, home.mona) == (2, 2, True)


def test_taking_a_sign_in_away_ends_their_sessions_and_proofs_but_not_their_phone(home) -> None:
    people.clear_sign_in(home.path, home.mona.person_id)
    assert _signed_in(home, home.mona) == (0, 0, True)


def test_removing_a_phone_ends_only_that_phone(home) -> None:
    ended = sign_ins.end(home.path, device_id="phone-Mona")
    assert ended == sign_ins.Ended(phones=1)
    assert _signed_in(home, home.mona) == (2, 2, False)
    assert home.bus.types() == {DomainEventType.DEVICES_CHANGED}


def test_removing_an_app_ends_every_proof_it_held_and_no_other(home) -> None:
    assert sign_ins.end(home.path, extension_id=home.home) == sign_ins.Ended(proofs=2)
    for person in (home.misho, home.mona):
        assert person_tokens.person_of(home.path, home.proofs[person.person_id][home.home], home.home) is None
        assert person_tokens.person_of(home.path, home.proofs[person.person_id][home.net], home.net) is not None


def test_end_in_ends_one_kind_at_a_time(home) -> None:
    with pytest.raises(ValueError):
        sign_ins.end(home.path, person_id=home.mona.person_id, device_id="phone-Mona")


# -- The proofs an app still holds -----------------------------------------------------------------------------------


def test_held_answers_only_the_apps_own_proofs_and_moves_their_end_on(home) -> None:
    own = person_tokens._hash(home.proofs[home.mona.person_id][home.home])
    other_apps = person_tokens._hash(home.proofs[home.mona.person_id][home.net])
    old = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    with sqlite3.connect(str(db_path(home.path))) as conn:
        conn.execute("UPDATE person_tokens SET last_used = ? WHERE token_hash = ?", (old, own))
    assert person_tokens.held(home.path, [own, other_apps, "gone", own], home.home) == [own]
    with sqlite3.connect(str(db_path(home.path))) as conn:
        last_used = conn.execute("SELECT last_used FROM person_tokens WHERE token_hash = ?", (own,)).fetchone()[0]
    assert last_used != old  # asking counts as use


def test_sign_in_held_answers_the_asking_apps_own_and_refuses_a_bad_list(home) -> None:
    ctx = SimpleNamespace(server_ctx=SimpleNamespace(workspace_path=home.path),
                          msg=SimpleNamespace(routing=SimpleNamespace(sender_id=home.net)))
    hashes = [person_tokens._hash(t) for t in home.proofs[home.misho.person_id].values()]
    answer = asyncio.run(handle_sign_in_held({"hashes": hashes}, ctx))
    assert answer == {"held": [person_tokens._hash(home.proofs[home.misho.person_id][home.net])]}
    with pytest.raises(RequestRefused) as err:
        asyncio.run(handle_sign_in_held({"hashes": "not a list"}, ctx))
    assert err.value.code == "invalid_params"


# -- The one caller and its rights check -----------------------------------------------------------------------------


def test_the_owner_before_setup_exists_only_while_the_family_list_is_empty(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(people, "get_domain_event_bus", _Bus)
    first = callers.before_setup(tmp_path)
    assert first is not None and first.owner_grade
    add_person(tmp_path, name="Misho", role_ids=["owner"])
    assert callers.before_setup(tmp_path) is None


def test_a_call_that_names_nobody_is_refused() -> None:
    assert callers.current() is None
    with pytest.raises(callers.NoCaller):
        callers.require("Reading reminders")
    with callers.acting(callers.OWNER_AT_THIS_MACHINE):
        assert callers.require("Reading reminders") is callers.OWNER_AT_THIS_MACHINE
    assert callers.current() is None


def test_the_rights_check_for_each_kind_of_caller(home) -> None:
    owner = callers.of_person(home.path, home.misho)
    adult = callers.of_person(home.path, home.mona)
    app = callers.of_app(home.home)
    for caller in (owner, callers.OWNER_AT_THIS_MACHINE, callers.CORE_ITSELF):
        assert callers.reach(caller, home.path, *OWNER_ONLY) == "all"
    assert callers.reach(adult, home.path, *OWNER_ONLY) == "no"  # the owner's alone
    assert callers.reach(app, home.path, "devices", "see") == "no"  # an app on its own holds no person's right
    assert callers.allowed(adult, home.path, "assistant", "talk") is False  # no grant yet
    set_rights(home.path, "adult", "hiroleague", ["assistant.talk"])
    assert callers.allowed(callers.of_person(home.path, home.mona), home.path, "assistant", "talk") is True


def test_who_a_call_acts_for_when_it_names_nobody(home) -> None:
    assert callers.person_of(home.path, callers.OWNER_AT_THIS_MACHINE, "x") == home.misho.person_id
    assert callers.person_of(home.path, callers.of_person(home.path, home.mona), "x") == home.mona.person_id
    for nobody in (callers.CORE_ITSELF, callers.of_app(home.home)):
        with pytest.raises(callers.NoCaller):
            callers.person_of(home.path, nobody, "Sending a message")
    with callers.acting(callers.CORE_ITSELF), pytest.raises(callers.NoCaller):
        callers.chat_user_of(home.path, "Reading reminders")


# -- The phone tools, on every way in ------------------------------------------------------------------------------


def test_the_phone_tools_name_each_phones_person_and_hold_the_rules_for_the_caller(home, monkeypatch) -> None:
    from hirocli.domain.device_rights import DeviceRefused
    from hirocli.tools import device

    monkeypatch.setattr(device, "_resolve_path", lambda _w: home.path)
    with callers.acting(callers.OWNER_AT_THIS_MACHINE):
        listed = {d["device_id"]: d for d in device.DeviceListTool().execute().devices}
    assert {d["device_id"] for d in listed.values()} == {"phone-Misho", "phone-Mona"}
    assert "Mona" in str(listed["phone-Mona"])
    with callers.acting(callers.of_person(home.path, home.mona)), pytest.raises(DeviceRefused):
        device.DeviceRevokeTool().execute("phone-Misho")  # not the owner: an owner's phone stays
    with callers.acting(callers.OWNER_AT_THIS_MACHINE):
        assert device.DeviceRevokeTool().execute("phone-Mona").removed
    assert _signed_in(home, home.mona) == (2, 2, False)
