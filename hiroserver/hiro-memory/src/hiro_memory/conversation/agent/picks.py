"""What a memory search's last answer picked: the numbers of the items the reply needs, and a note on them.

A caller asks for this ending with ``pick_useful`` (the core's replies); its prompt then asks for the form read here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError, field_validator

# Numbers written as text: "1,2", "(1) (2)", "[1; 2]", or nothing
_NUMBERS_TEXT = re.compile(r"[\s\d,;()\[\]]*")


class UnreadablePicks(ValueError):
    """The search's last answer names no items that can be read: everything it found is handed over."""


@dataclass(frozen=True)
class Picks:
    useful: frozenset[int]  # the items' numbers; empty when nothing found is useful
    note: str  # what those items establish together; "" when they speak for themselves


def _numbers(value: Any) -> list[int]:
    """One number, or numbers written as text; ValueError for anything else."""
    if isinstance(value, int) and not isinstance(value, bool):
        return [value]
    if isinstance(value, str) and _NUMBERS_TEXT.fullmatch(value):
        return [int(digits) for digits in re.findall(r"\d+", value)]
    raise ValueError("not an item's number")


class _Answer(BaseModel):
    useful: list[int]
    note: str = ""

    @field_validator("useful", mode="before")
    @classmethod
    def _read_numbers(cls, value: Any) -> list[int]:
        # A model gives the list as asked, or its numbers as text ("1,2")
        return [number for each in (value if isinstance(value, list) else [value]) for number in _numbers(each)]

    @field_validator("note", mode="before")
    @classmethod
    def _no_note(cls, value: Any) -> Any:
        return "" if value is None else value


def read_picks(text: str, *, found: int) -> Picks:
    """The picks out of the search's last words: the JSON object in them (a model may put a code fence or a word of
    its own around it). ``found`` is how many items the search numbered, from 1; a number past them is left out.
    UnreadablePicks when there is no form to read, or when it names only numbers no item has. Pure."""
    first, last = text.find("{"), text.rfind("}")
    if first < 0 or last <= first:
        raise UnreadablePicks("the answer holds no JSON object")
    try:
        answer = _Answer.model_validate_json(text[first:last + 1])
    except ValidationError as exc:
        raise UnreadablePicks(f"the answer isn't in its form ({exc.error_count()} error(s))") from exc
    useful = frozenset(number for number in answer.useful if 1 <= number <= found)
    if answer.useful and not useful:
        raise UnreadablePicks("the answer names only numbers no item has")
    return Picks(useful=useful, note=answer.note.strip())


__all__ = ["Picks", "UnreadablePicks", "read_picks"]
