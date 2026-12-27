"""The bundled default prompts load, are non-empty, and back the preference defaults."""

from __future__ import annotations

import pytest

from hirocli.domain import preferences as p
from hirocli.domain.person_memory import AskEdit, Edits, ItemEdit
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


def _lines_of(section: str) -> list[str]:
    text = p.DEFAULT_PERSON_MEMORY_PROMPT.replace("\r\n", "\n")
    return text.split(f"## {section}\n")[1].split("\n## ")[0].strip().splitlines()


def test_memory_extraction_notes_a_question_left_open_or_refused_and_no_other() -> None:
    """Michel's words (the real-AI tests before step 5): told to give every question, those answered on the spot too, it
    gave none, so a refusal in the next reading had nothing to close."""
    assert (
        "- A question about themselves that the character asked in the new exchanges and that isn't listed: give it when "
        "it still waits for an answer at their end, or when they refused or dodged it. Give it with no id, in a few "
        'words ("their age"), with the skill it was asked for, or About you when it was for none, as `waiting` or '
        "`refused`. The character is shown these, so that it doesn't ask them again.") in _lines_of("Questions asked")
    assert Edits.model_fields["asks"].description == (
        "Questions the character asked the person about themselves: listed ones they answered or refused, and new ones "
        "that wait for an answer or that they refused")
    assert AskEdit.model_fields["ended"].description == (
        "answered or refused for a question listed; waiting or refused for one with no id")
    # The form's own words go to the model too
    assert "however it stands" not in str(Edits.model_json_schema())


def test_memory_extraction_keeps_how_an_item_went_and_closes_only_what_is_called_off() -> None:
    """Michel's words: an exam whose outcome the person told was closed, and nothing of it was kept."""
    lines = _lines_of("Items")
    at = lines.index("- When they tell how an item went, change that item, by its id, to how it went (`happened`), so that "
                     "the character can still speak of it.")
    assert lines[at + 1:at + 4] == [
        '- An item marked "outcome not known" has passed its own day. When they give it a new day, change its day. When '
        "they speak of it without saying how it went, leave it as it is.",
        '- An item marked "over" is no longer on their mind. When they say more about it, change it like any other, by '
        "its id.",
        "- An item that is called off or no longer matters to them: close it, by its id."]
    assert Edits.model_fields["closed_items"].description == (
        "The ids of the items that are called off or no longer matter to the person")


def test_memory_extraction_says_what_lasts_and_what_fades() -> None:
    """Michel's words (the real-AI tests' step 5): told only "lasting facts", it kept a cake planned for the week as
    one."""
    text = p.DEFAULT_PERSON_MEMORY_PROMPT.replace("\r\n", "\n")
    assert (
        "The two notes:\n- **About them:** lasting facts: what a friend would still know them by months from now (their "
        "work, their family, what they love, how they live). Each is under a skill and a heading, and has an id.\n"
        "- **On their mind:** things that fade: once they are done or past, a friend stops thinking of them (a visit, a "
        "cold, this week's task). Each item has an id, a kind (`happened`, `coming` or `going_on`), a weight, its own day "
        "when it has one, and the day it stops mattering.\n") in text


def test_memory_extraction_writes_real_dates_in_both_notes() -> None:
    """Michel's words: "Has to lock up the shop tomorrow" was kept, and read the same on every day after. The rule
    stands above Facts and Items, since it is for both."""
    text = p.DEFAULT_PERSON_MEMORY_PROMPT.replace("\r\n", "\n")
    assert (
        "\n\nReturn edits only. Nothing new means no edits.\n\nWrite real dates in a fact or an item, so that it reads "
        "right on any later day. Anything that counts from the day it is said (a day, a length of time, an age) is "
        "worked out from the day of its line and written as a date, or as a year when that is as close as it gets: "
        '"the meeting tomorrow", said on March 3, is "the meeting on March 4".\n\n## Facts\n') in text
    assert "Work each one out" not in text
    assert ItemEdit.model_fields["what"].description == "The item, in one short line"


def test_the_reminder_agent_is_told_what_a_next_look_is_for() -> None:
    """Michel's words (the real-AI tests' mixes): a reminder Hiro was to follow up was kept with no next look."""
    text = load_prompt("reminder_agent").replace("\r\n", "\n")
    assert text.rstrip().splitlines()[-1] == (
        "- **next_look:** when it is worth reading again, at one of the moments given, where a new look could change "
        "something: the day before a deadline, the morning after an exam, a few weeks on for \"someday\". This is when "
        "Hiro follows up. Empty for a plain reminder.")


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
            "matters to {name} now: reply to it.\n"
            "- **An emoji on {name}'s message:** you can put one there, the way friends do when a message touches them, "
            "beside your reply or in its place. In its place fits a message that only closes the talk, for example a "
            "thanks, an okay or a laugh: more words would open it again. What {name} asks, tells you or feels gets your "
            "words. Most messages get no emoji, so one means something. The conversation shows the ones you put."
            "\n\n{manners}\n\n## Using what you are given\n") in text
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
