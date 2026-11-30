"""An app's AI picks in its setup items (Onboarding, phase 5): the core lists and keeps them, and an app it installed
may have its AI read its own data folder."""

from __future__ import annotations

from pathlib import Path

from hiro_channel_sdk.offers import SetupField, SetupItem

from hirocli.domain import installs
from hirocli.runtime.ai_for_extensions import own_folder
from hirocli.services.setup.app_picks import (NEW, SignedInTool, new_profile, options_for, signed_in_tools,
                                              split_values, with_picks)

REVIEW = {"id": "review", "name": "Code reviews", "folder": True}
SUMMARY = {"id": "summary", "name": "Summaries"}
PROFILES = [
    {"id": "sonnet", "label": "Sonnet", "kind": "api", "provider": "anthropic", "ready": True},
    {"id": "cc", "label": "Claude Code", "kind": "plan", "provider": "claude_code", "ready": True},
    {"id": "broken", "label": "Old", "kind": "plan", "provider": "codex", "ready": False},
]
CLAUDE = SignedInTool("claude_code", "Claude Code", "sonnet")
CODEX = SignedInTool("codex", "Codex", "gpt-6")


def item(*fields: SetupField, done: bool = False) -> SetupItem:
    return SetupItem(id="ai", title="Review AI", done=done, fields=list(fields), link={"app": "code", "path": "/"})


def pick(use: str = "review", required: bool = False) -> SetupField:
    return SetupField(key="profile", label="Reviews ask", kind="ai", required=required, use=use)


def test_a_use_that_reads_a_folder_is_offered_plan_profiles_and_signed_in_tools_without_one() -> None:
    choices = options_for(REVIEW, PROFILES, [CLAUDE, CODEX])
    assert [(c.value, c.recommended) for c in choices] == [("cc", True), (NEW + "codex", False)]
    assert [c.value for c in options_for(SUMMARY, PROFILES, [CLAUDE])] == ["sonnet", "cc"]  # any ready profile


def test_an_item_of_picks_alone_is_done_once_each_use_has_a_profile() -> None:
    uses = {"review": REVIEW}
    shown = with_picks(item(pick()), uses, PROFILES, [], {})
    assert shown.fields[0].options[0].value == "cc" and shown.fields[0].value is None and not shown.done
    done = with_picks(item(pick()), uses, PROFILES, [], {"review": "cc"})
    assert done.fields[0].value == "cc" and done.done
    unknown = with_picks(item(pick("other")), uses, PROFILES, [], {})
    assert unknown.fields[0].options == []  # a use the app doesn't declare offers nothing


def test_the_app_gets_its_own_values_and_the_core_keeps_the_picks() -> None:
    repo = SetupField(key="url", label="Address", kind="address")
    own, picks = split_values(item(repo, pick()), {"url": "https://github.com/a/b", "profile": " cc "})
    assert own == {"url": "https://github.com/a/b"} and picks == {"review": "cc"}


def test_a_signed_in_tool_with_no_profile_gets_one_named_for_it() -> None:
    assert new_profile(CLAUDE) == ("claude-code", {"label": "Claude Code", "model": "claude_code:sonnet"})
    rows = [{"id": "claude_code", "name": "Claude Code", "signed_in": True, "models": [{"id": "sonnet"}]},
            {"id": "codex", "name": "Codex", "signed_in": False, "models": [{"id": "gpt-6"}]}]
    assert signed_in_tools(rows) == [CLAUDE]


def test_an_app_the_core_installed_may_name_its_own_data_folder_and_no_other_app_gets_one(tmp_path: Path) -> None:
    installs.add_install(tmp_path, key="code", kind="app", title="CodeHiro", version="0.2.0", port=8120,
                         service="hiro-code", account="hiro-code", home=str(tmp_path))
    assert own_folder(tmp_path, "code") == [str(tmp_path / "apps" / "code" / "data")]
    assert own_folder(tmp_path, "home") == []  # not installed by the core: the admin allows its folders
