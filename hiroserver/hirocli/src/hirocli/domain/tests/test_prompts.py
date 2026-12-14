"""The bundled default prompts load, are non-empty, and back the preference defaults."""

from __future__ import annotations

import pytest

from hirocli.domain import preferences as p
from hirocli.domain.prompts import load_prompt

_PROMPT_NAMES = (
    "memory_chat_retrieval_agent",
    "chat_instructions",
)


@pytest.mark.parametrize("name", _PROMPT_NAMES)
def test_bundled_prompt_loads_non_empty(name: str) -> None:
    text = load_prompt(name)
    assert isinstance(text, str)
    assert text.strip(), f"{name}.md is empty"


def test_missing_prompt_fails_loudly() -> None:
    with pytest.raises(RuntimeError, match="does-not-exist.md"):
        load_prompt("does-not-exist")


def test_constants_are_backed_by_bundled_files() -> None:
    # The module constants must equal their bundled markdown so a future edit can't silently
    # diverge code from the .md source of truth.
    assert p.DEFAULT_MEMORY_CHAT_RETRIEVAL_AGENT_PROMPT == load_prompt(
        "memory_chat_retrieval_agent"
    )
    assert p.DEFAULT_CHAT_INSTRUCTIONS == load_prompt("chat_instructions")


def test_memory_extraction_counts_the_character_only_for_what_it_took_up() -> None:
    """Michel's words (the real-AI test's phase 3): a word on the way to something else is no day the character
    spoke of a thing, since a wake reads those days as what Hiro has already taken up."""
    section = p.DEFAULT_PERSON_MEMORY_PROMPT.replace("\r\n", "\n").split("## Who spoke of what\n")[1].split("\n## ")[0]
    assert section.rstrip("\n").splitlines()[-1] == (
        "- The character speaking of it means the character took it up with the person: asked about it, offered "
        "something for it (a reminder, help), or talked it through. A word about it on the way to something else (a "
        "joke, a greeting, a detail in another answer) is not: these days tell the character what it has already "
        "taken up, so a thing it only touched still reads as not taken up.")
    assert "An offer about a thing" not in p.DEFAULT_PERSON_MEMORY_PROMPT


def test_the_reply_instructions_keep_each_persons_chats_theirs_and_reply_under_replying() -> None:
    text = p.DEFAULT_CHAT_INSTRUCTIONS.replace("\r\n", "\n")
    assert "## Answering" not in text
    assert ("## Replying\n\n- **{name} leads:** when {name} asks something or chooses what to talk about, that is what "
            "matters to {name} now: reply to it.\n\n## Manners\n") in text
    manners = text.split("## Manners\n")[1].split("\n## ")[0]
    assert manners.rstrip("\n").splitlines()[-1] == (
        "- **What each person tells you stays with that person:** you talk with the others in {name}'s house too, "
        "each in a conversation of their own. When {name} asks what one of them told you, say that it is theirs to "
        "tell, the way you keep what {name} tells you.")


def test_prompt_defaults_registry_non_empty() -> None:
    assert p.PROMPT_DEFAULTS
    for path, text in p.PROMPT_DEFAULTS.items():
        assert text.strip(), f"PROMPT_DEFAULTS[{path}] is empty"
