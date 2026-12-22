"""The bundled default prompts load, are non-empty, and back the preference defaults."""

from __future__ import annotations

import pytest

from hirocli.domain import preferences as p
from hirocli.domain.prompts import load_prompt

_PROMPT_NAMES = (
    "memory_chat_retrieval_agent",
    "chat_instructions",
    "manners",
    "initiation",
    "reminder_look",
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
    assert p.DEFAULT_MANNERS_PROMPT == load_prompt("manners")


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


def test_the_memory_search_asks_for_its_last_answer_in_the_form_the_code_reads() -> None:
    """Michel's words, as the search's model reads them: the prompt goes through ``.format()``, so its form's braces
    are doubled in the file."""
    text = p.DEFAULT_MEMORY_CHAT_RETRIEVAL_AGENT_PROMPT.replace("\r\n", "\n").format(
        MAX_AGENT_TURNS=3, MAX_PARALLEL_SEARCHES=3, MAX_LIMIT=25, USER_NAME="Sara", AGENT_NAME="Hiro")
    assert (
        "If nothing relevant was found, name none\nand leave the note empty. Answer with this form only:\n\n"
        "{\n"
        '  "useful": [list of numbers: The items the reply needs: they answer the message, or change what the '
        "assistant would say to it. An item that is only about the same person or a nearby subject stays out. Empty "
        "when there is none],\n"
        '  "note":   "string: The grounding note. Empty when the items speak for themselves"\n'
        "}\n\n## Identities\n"
    ) in text
    assert "No relevant memory" not in text


def test_the_reply_instructions_keep_each_persons_chats_theirs_and_reply_under_replying() -> None:
    text = p.DEFAULT_CHAT_INSTRUCTIONS.replace("\r\n", "\n")
    assert "## Answering" not in text
    assert ("## Replying\n\n- **{name} leads:** when {name} asks something or chooses what to talk about, that is what "
            "matters to {name} now: reply to it.\n\n{manners}\n\n## Using what you are given\n") in text
    manners = p.DEFAULT_MANNERS_PROMPT.replace("\r\n", "\n")
    assert manners.startswith("## Manners\n\n") and manners.rstrip("\n").splitlines()[-1] == (
        "- **What each person tells you stays with that person:** you talk with the others in {name}'s house too, "
        "each in a conversation of their own. When {name} asks what one of them told you, say that it is theirs to "
        "tell, the way you keep what {name} tells you.")


def test_a_reply_and_a_wake_each_hold_one_place_for_the_manners_and_no_words_of_their_own() -> None:
    """One text of manners (Michel's, the harness plan's phase 4): a copy in either prompt could drift from it."""
    for prompt in (p.DEFAULT_CHAT_INSTRUCTIONS, p.DEFAULT_INITIATION_PROMPT):
        assert prompt.count("{manners}") == 1 and "## Manners" not in prompt
    assert p.PROMPT_DEFAULTS["chat.manners"] == p.DEFAULT_MANNERS_PROMPT == p.WorkspacePreferences().chat.manners


def test_prompt_defaults_registry_non_empty() -> None:
    assert p.PROMPT_DEFAULTS
    for path, text in p.PROMPT_DEFAULTS.items():
        assert text.strip(), f"PROMPT_DEFAULTS[{path}] is empty"
