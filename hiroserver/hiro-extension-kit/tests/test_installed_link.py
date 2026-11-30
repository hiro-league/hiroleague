"""An app the core installed (Installing apps, phase 5): it pairs from its install's environment, claims its name under
the core's own domain with its key's dashed form on the port it really listens on, derives the admin's address from
that domain, and answers `extension.setup` and `extension.setup_save` (hiroleague.py)."""

import asyncio
import dataclasses
import logging

import pytest
from hiro_channel_sdk import ExtensionClient, ExtensionCredentials, ExtensionRequestError
from hiro_channel_sdk.constants import (ENV_CORE_URL, ENV_PAIRING_CODE, SETUP_ERROR_FAILED, SETUP_ERROR_INVALID,
                                        SETUP_ERROR_ON_A_PAGE, SETUP_ERROR_UNKNOWN_ITEM, SITES_DOMAIN)
from sqlmodel import Session

from hiro_extension_kit import hiroleague, identity, settings
from hiro_extension_kit.db import engine
from hiro_extension_kit.extension import SetupInput, SetupProblem, SetupStep, ext
from hiro_extension_kit.testing import FakeCore


def claimed(params: dict) -> dict:
    return {"name": params["name"], "url": f"http://{params['name']}", "published": True, "proxied": True, "note": ""}


@pytest.fixture
def core(monkeypatch):
    """A fake core in place of the link's connection (as test_site_claim.py), the core named testpc."""
    fake = FakeCore()
    link = hiroleague.link
    monkeypatch.setattr(ExtensionClient, "connected", property(lambda _self: fake.connected))
    monkeypatch.setattr(link.client, "request", fake.request)
    monkeypatch.setattr(link.client, "set_url", lambda url: None)
    monkeypatch.setattr(link, "site_url_set", "")
    monkeypatch.setattr(link, "domain", "testpc.local")
    yield fake
    link.client.update_info(hiroleague.info_for(hiroleague.site_url_default()))


def published_key(monkeypatch, key: str) -> None:
    """The app's key as a publisher's (acme.weather): the kit's test app is otherwise `test`."""
    keyed = dataclasses.replace(ext(), name=key)
    monkeypatch.setattr(hiroleague, "ext", lambda: keyed)


def test_the_default_name_is_the_dashed_key_under_the_cores_domain_on_the_real_port(core, monkeypatch):
    published_key(monkeypatch, "acme.weather")
    monkeypatch.setenv(hiroleague.PORT_ENV, "7305")
    core.answers["sites.claim"] = claimed
    asyncio.run(hiroleague.link._claim_default())
    assert core.asked == [("sites.claim", {"name": "acme-weather.testpc.local", "port": 7305})]
    assert hiroleague.link.site_url() == "http://acme-weather.testpc.local"


def test_without_port_in_the_environment_the_declared_port_is_claimed(monkeypatch):
    monkeypatch.delenv(hiroleague.PORT_ENV, raising=False)
    assert hiroleague.listen_port() == ext().port
    monkeypatch.setenv(hiroleague.PORT_ENV, "not a port")
    assert hiroleague.listen_port() == ext().port


def test_the_cores_domain_comes_from_its_welcome() -> None:
    assert hiroleague.core_domain({"domain": "testpc.local"}) == "testpc.local"
    assert hiroleague.core_domain({"name": "hiroleague"}) == SITES_DOMAIN  # a core from before it said
    assert hiroleague.core_domain(None) == SITES_DOMAIN
    assert hiroleague.core_domain({"domain": "evil.example"}) == SITES_DOMAIN


def test_the_admin_on_the_same_machine_is_at_the_cores_own_name() -> None:
    assert hiroleague.derived_admin_url("ws://127.0.0.1:18082", 18080, "testpc.local") == "http://testpc.local"
    assert hiroleague.derived_admin_url("ws://192.168.1.10:18082", 18080, "testpc.local") == "http://192.168.1.10:18080"


def test_a_typed_subdomain_is_under_the_cores_domain(core):
    core.answers["sites.claim"] = claimed
    out = asyncio.run(hiroleague.link.claim_site_name("Home", "subdomain"))
    assert out["url"] == "http://home.testpc.local"
    assert (out["status"]["site_label"], out["status"]["site_kind"]) == ("home", "subdomain")


# --- pairing from the install's environment -----------------------------------------------------------------------


@pytest.fixture
def pairs(monkeypatch):
    """What the link's client was asked to pair with, its key folder empty, the client's URL as set."""
    asked: list[str] = []
    link = hiroleague.link
    monkeypatch.setattr(link.client, "pair", lambda code: asked.append(code))
    ExtensionCredentials(identity.app().data_dir / "hiroleague").forget()
    monkeypatch.setattr(link.client, "_url", "ws://127.0.0.1:18082")
    return asked


def test_an_unpaired_install_pairs_with_its_code_and_never_logs_it(pairs, monkeypatch, caplog):
    monkeypatch.setenv(ENV_PAIRING_CODE, " 482913 ")
    caplog.set_level(logging.INFO, logger=hiroleague.log.name)
    hiroleague.link._pair_from_install()
    assert pairs == ["482913"]
    assert "pairs with the code its install gave it" in caplog.text and "482913" not in caplog.text


def test_a_paired_app_or_one_without_a_core_never_uses_the_code(pairs, monkeypatch):
    monkeypatch.setenv(ENV_PAIRING_CODE, "482913")
    monkeypatch.setattr(ExtensionCredentials, "extension_id", lambda _self: "ext-1")
    hiroleague.link._pair_from_install()
    monkeypatch.undo()
    monkeypatch.setenv(ENV_PAIRING_CODE, "482913")
    monkeypatch.setattr(hiroleague.link.client, "_url", "")
    monkeypatch.setattr(hiroleague.link.client, "pair", lambda code: pairs.append(code))
    hiroleague.link._pair_from_install()
    assert pairs == []


def test_the_installs_core_address_is_taken_while_none_is_set(monkeypatch):
    link = hiroleague.link
    monkeypatch.setenv(ENV_CORE_URL, "ws://127.0.0.1:18082")
    monkeypatch.delenv(ENV_PAIRING_CODE, raising=False)

    async def no_run() -> None:
        return None

    monkeypatch.setattr(link.client, "run", no_run)
    monkeypatch.setattr(link.client, "set_url", lambda url: None)
    asyncio.run(link._connect())
    with Session(engine) as s:
        assert settings.get(s, hiroleague.URL_KEY) == "ws://127.0.0.1:18082"
        settings.put(s, hiroleague.URL_KEY, None)
        s.commit()


# --- extension.setup ---------------------------------------------------------------------------------------------


def test_setup_answers_each_step_with_its_check(monkeypatch, caplog):
    def broken() -> bool:
        raise RuntimeError("the database is away")

    steps = (SetupStep("ha", "Home Assistant's address", "/settings/ha", lambda: True),
             SetupStep("token", "Home Assistant's token", "/settings/ha", broken, level="optional"))
    with_steps(monkeypatch, *steps)
    answer = asyncio.run(hiroleague.link._setup({}))
    page = {"app": "test", "path": "/settings/ha"}
    assert answer == {"items": [
        {"id": "ha", "title": "Home Assistant's address", "level": "needed", "group": "", "done": True, "fields": [],
         "link": page, "next": None},
        {"id": "token", "title": "Home Assistant's token", "level": "optional", "group": "", "done": False,
         "fields": [], "link": page, "next": None},
    ]}
    assert "checking whether \"Home Assistant's token\" is set" in caplog.text


def test_an_app_with_nothing_to_set_answers_no_items() -> None:
    assert asyncio.run(hiroleague.link._setup({})) == {"items": []}


# --- extension.setup_save --------------------------------------------------------------------------------------------

GOOD_TOKEN = "good-token"
SECRET_TYPO = "typo-in-a-token"


def with_steps(monkeypatch, *steps: SetupStep) -> None:
    keyed = dataclasses.replace(ext(), setup=steps)
    monkeypatch.setattr(hiroleague, "ext", lambda: keyed)


@pytest.fixture
def ha_step(monkeypatch):
    """A step that takes Home Assistant's address and token, its check a fake HA that knows one token, and what it
    saved."""
    stored: dict[str, str] = {}

    def check(values: dict[str, str]) -> None:
        if values["token"] != GOOD_TOKEN:
            raise SetupProblem("token", "Home Assistant refused this token: make a new one in your HA profile.")

    step = SetupStep(
        "ha", "Home Assistant", "/settings/ha", lambda: bool(stored), group="Reach Home Assistant",
        fields=(SetupInput("url", "Its address", "address"), SetupInput("token", "Its token", "secret"),
                SetupInput("area", "Area", "choice", required=False, options=lambda: [("home", "Home")])),
        values=lambda: {"url": stored.get("url", ""), "token": stored.get("token", "")},
        check=check, save=stored.update, next_words="Open your rooms", next_path="/rooms")
    with_steps(monkeypatch, step)
    return stored


def save(id_: str, values: dict) -> dict:
    return asyncio.run(hiroleague.link._setup_save({"id": id_, "values": values}))


def test_a_good_value_is_checked_then_saved_and_the_item_is_done(ha_step):
    answer = save("ha", {"url": " http://homeassistant.local ", "token": GOOD_TOKEN})
    assert answer == {"saved": True, "done": True, "field": "", "fix": "", "said": ""}
    assert ha_step == {"url": "http://homeassistant.local", "token": GOOD_TOKEN}
    item = asyncio.run(hiroleague.link._setup({}))["items"][0]
    assert item["done"] and item["next"] == {"words": "Open your rooms", "link": {"app": "test", "path": "/rooms"}}
    by_key = {f["key"]: f for f in item["fields"]}
    assert by_key["url"]["value"] == "http://homeassistant.local"
    assert by_key["token"]["value"] is None  # a secret's value is never sent back
    assert by_key["area"]["options"] == [{"value": "home", "label": "Home", "when": "", "recommended": False}]


@pytest.mark.parametrize(
    ("values", "field"),
    [
        ({"url": "http://homeassistant.local", "token": SECRET_TYPO}, "token"),  # the app's own check says no
        ({"url": "homeassistant.local", "token": GOOD_TOKEN}, "url"),  # the SDK's rule: an address
        ({"token": GOOD_TOKEN}, "url"),  # a needed value missing
        ({"url": "http://ha", "token": GOOD_TOKEN, "area": "garden"}, "area"),  # not one of its options
    ],
)
def test_a_bad_value_is_refused_naming_its_field_and_nothing_is_saved(ha_step, values, field, caplog):
    caplog.set_level(logging.INFO, logger=hiroleague.log.name)
    answer = save("ha", values)
    assert answer["saved"] is False and answer["done"] is False
    assert answer["field"] == field and answer["fix"]
    assert ha_step == {}  # nothing saved
    assert SECRET_TYPO not in str(answer) and SECRET_TYPO not in caplog.text  # never echoed, never logged


def test_a_check_that_breaks_is_the_apps_failure_and_saves_nothing(ha_step, monkeypatch, caplog):
    step = hiroleague.ext().setup[0]

    def away(_values: dict[str, str]) -> None:
        raise ConnectionError("Home Assistant is away")

    with_steps(monkeypatch, dataclasses.replace(step, check=away))
    with pytest.raises(ExtensionRequestError) as refused:
        save("ha", {"url": "http://homeassistant.local", "token": GOOD_TOKEN})
    assert refused.value.code == SETUP_ERROR_FAILED and "its log says why" in refused.value.message
    assert ha_step == {} and "checking 'Home Assistant'" in caplog.text


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"id": "nope", "values": {}}, SETUP_ERROR_UNKNOWN_ITEM),
        ({"id": "page", "values": {}}, SETUP_ERROR_ON_A_PAGE),
        ({"id": "ha", "values": {"token": 5}}, SETUP_ERROR_INVALID),
        ({"values": {}}, SETUP_ERROR_INVALID),
    ],
)
def test_a_save_the_app_cant_take_is_refused(ha_step, monkeypatch, params, code):
    with_steps(monkeypatch, *hiroleague.ext().setup, SetupStep("page", "Its rooms", "/rooms", lambda: False))
    with pytest.raises(ExtensionRequestError) as refused:
        asyncio.run(hiroleague.link._setup_save(params))
    assert refused.value.code == code


@pytest.mark.parametrize(
    "bad",
    [
        {"level": "urgent"},
        {"fields": (SetupInput("x", "X", "colour"),), "save": print},
        {"fields": (SetupInput("x", "X"),)},  # values but no save
        {"fields": (SetupInput("x", "X", "text", use="review"),), "save": print},  # a use's pick is an AI pick
        {"next_words": "Try it"},  # words without a page
    ],
)
def test_a_declarations_mistake_is_caught_when_the_app_starts(bad):
    with pytest.raises(ValueError):
        SetupStep("s", "S", "/", lambda: False, **bad)


def test_an_ai_pick_of_a_use_is_the_cores_the_app_lists_and_takes_none_of_it(ha_step, monkeypatch):
    """Onboarding phase 5: a field naming a use is listed with no options and no value (the core fills both and keeps
    the pick); the app checks and saves its own fields without it, and a step of such picks alone needs no save."""
    picked = SetupStep("ai", "Review AI", "/settings", lambda: False, level="optional",
                       fields=(SetupInput("profile", "Reviews ask", "ai", required=False, hint="On your plan",
                                          use="review", options=lambda: [("x", "X")]),))
    mixed = dataclasses.replace(hiroleague.ext().setup[0], fields=(
        *hiroleague.ext().setup[0].fields, SetupInput("profile", "Reviews ask", "ai", use="review")))
    with_steps(monkeypatch, mixed, picked)
    items = {i["id"]: i for i in asyncio.run(hiroleague.link._setup({}))["items"]}
    ai = items["ai"]["fields"][0]
    assert (ai["use"], ai["options"], ai["value"], ai["hint"]) == ("review", [], None, "On your plan")
    answer = save("ha", {"url": "http://homeassistant.local", "token": GOOD_TOKEN})  # its required pick isn't sent
    assert answer["saved"] is True and ha_step == {"url": "http://homeassistant.local", "token": GOOD_TOKEN}
