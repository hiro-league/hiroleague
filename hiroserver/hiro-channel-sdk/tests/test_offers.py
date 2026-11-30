"""What an extension offers, typed, and the one form for a link to a page (offers.py)."""

import pytest
from pydantic import ValidationError

from hiro_channel_sdk import (ExtensionInfo, MethodEntry, PageLink, SetupChoice, SetupField, SetupItem, SiteEntry,
                              TellsEntry)
from hiro_channel_sdk.offers import check_values, options_for, recommended

# Each entry as the apps on the build kit write it today (HomeHiro's extension.py, the kit's site entry).
HOME_KNOWS = {"method": "home.devices", "name": "Home's devices", "says": "The home's devices"}
SITE = {"kind": "site", "title": "Home", "icon": "house", "url": "http://homehiro.local", "roles": []}


def test_todays_descriptions_fit_their_types() -> None:
    info = ExtensionInfo.model_validate({
        "name": "home",
        "offers": {
            "knows": [HOME_KNOWS],
            "can_do": [{"method": "home.speak", "name": "Say it", "says": "On a camera speaker"}],
            "tells": [{"resource": "presence", "name": "Who is home"}],
            "shows": [SITE],
        },
    })
    assert isinstance(info.offers.knows[0], MethodEntry)
    assert isinstance(info.offers.can_do[0], MethodEntry)
    assert isinstance(info.offers.tells[0], TellsEntry)
    assert isinstance(info.offers.shows[0], SiteEntry)
    # Stored and read back as plain JSON, as the core keeps it.
    dumped = info.model_dump(mode="json")["offers"]
    assert dumped["shows"][0] == SITE


@pytest.mark.parametrize(
    ("slot", "entry"),
    [
        ("knows", {"name": "No method"}),  # a method entry without its method
        ("knows", {**HOME_KNOWS, "colour": "red"}),  # a field no type has
        ("can_do", {"kind": "sign_in", "id": "home_assistant", "label": "Home Assistant"}),  # no app offers a sign-in
        ("tells", {"name": "No resource"}),
        ("shows", {**SITE, "kind": "page"}),  # a kind the slot doesn't know
    ],
)
def test_an_entry_that_fits_no_type_is_refused_naming_it(slot: str, entry: dict) -> None:
    with pytest.raises(ValidationError) as refused:
        ExtensionInfo.model_validate({"name": "home", "offers": {slot: [entry]}})
    assert f"offers.{slot}.0" in str(refused.value)


def test_a_link_names_an_app_or_the_admin_and_a_page() -> None:
    assert PageLink(app="home", path="/streams?cam=cam3").app == "home"
    assert PageLink(path="/people").app is None  # the core's admin


@pytest.mark.parametrize("path", ["streams", "//evil.example/x", "https://evil.example", "/\\evil"])
def test_a_link_never_leaves_its_site(path: str) -> None:
    with pytest.raises(ValidationError):
        PageLink(app="home", path=path)


# --- setup items (Onboarding, phase 3) ------------------------------------------------------------------------------

HA_FIELDS = [
    SetupField(key="url", label="Home Assistant's address", kind="address"),
    SetupField(key="token", label="Its token", kind="secret"),
    SetupField(key="area", label="Area", kind="choice", required=False,
               options=[SetupChoice(value="home", label="Home")]),
]


def test_an_item_from_before_its_fields_reads_as_a_needed_item_set_on_its_page() -> None:
    item = SetupItem.model_validate({"id": "ha", "title": "HA", "done": False, "link": {"app": "home", "path": "/"}})
    assert (item.level, item.group, item.fields, item.next) == ("needed", "", [], None)


def test_a_secrets_value_is_never_sent() -> None:
    with pytest.raises(ValidationError, match="never sent"):
        SetupField(key="token", label="Token", kind="secret", value="abc")
    assert SetupField(key="url", label="Address", kind="address", value="http://ha.local").value == "http://ha.local"


def test_values_that_follow_the_rules_pass() -> None:
    assert check_values(HA_FIELDS, {"url": "http://homeassistant.local", "token": "t"}) is None
    assert check_values(HA_FIELDS, {"url": "http://homeassistant.local", "token": "t", "area": "home"}) is None


@pytest.mark.parametrize(
    ("values", "field", "fix"),
    [
        ({"token": "t"}, "url", "is needed"),  # a required value missing
        ({"url": "  ", "token": "t"}, "url", "is needed"),  # blank is missing
        ({"url": "homeassistant.local", "token": "t"}, "url", "starts with http://"),
        ({"url": "http://ha", "token": "t", "area": "garden"}, "area", "Pick one of the options"),
        ({"url": "http://ha", "token": "t", "colour": "red"}, "colour", "takes no value"),
    ],
)
def test_values_that_break_a_rule_name_the_field_and_the_fix(values: dict, field: str, fix: str) -> None:
    answer = check_values(HA_FIELDS, values)
    assert answer is not None and not answer.saved
    assert answer.field == field and fix in answer.fix
    assert "t" not in answer.model_dump().values()  # no value comes back


# A model field narrowed by the provider picked before it: what a key picks is shown, and another can be picked.
AI_FIELDS = [
    SetupField(key="provider", label="Its provider", kind="choice",
               options=[SetupChoice(value="openai", label="OpenAI"), SetupChoice(value="anthropic", label="Anthropic")]),
    SetupField(key="chat_model", label="Hiro chats with", kind="ai", required=False, depends_on="provider",
               options=[SetupChoice(value="openai:big", label="Big", when="openai", recommended=True),
                        SetupChoice(value="openai:small", label="Small", when="openai"),
                        SetupChoice(value="anthropic:one", label="One", when="anthropic", recommended=True)]),
]


def test_a_depending_fields_options_follow_the_value_it_depends_on() -> None:
    chat = AI_FIELDS[1]
    assert [o.value for o in options_for(chat, {"provider": "openai"})] == ["openai:big", "openai:small"]
    assert recommended(chat, {"provider": "anthropic"}) == "anthropic:one"
    assert options_for(chat, {}) == []  # nothing picked yet: nothing applies
    assert check_values(AI_FIELDS, {"provider": "openai", "chat_model": "openai:small"}) is None
    wrong = check_values(AI_FIELDS, {"provider": "openai", "chat_model": "anthropic:one"})  # another provider's
    assert wrong is not None and wrong.field == "chat_model"


def test_a_field_depends_only_on_one_asked_before_it() -> None:
    with pytest.raises(ValidationError, match="isn't a field before it"):
        SetupItem(id="ai", title="AI", done=False, link=PageLink(path="/catalog"), fields=list(reversed(AI_FIELDS)))
