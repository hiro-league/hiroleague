"""What the outside services share: how one says it can't, and what a search finds (Hiro Harness, "The web")."""

from __future__ import annotations

from dataclasses import dataclass


class ServiceFailed(Exception):
    """An outside service didn't do its work: ``why`` is for the log, and never holds the words or an address."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


@dataclass(frozen=True)
class Found:
    """One page a search found."""

    title: str
    address: str
    lines: str


def refusal(status: int) -> str:
    """Why a service that answered with an error status didn't do its work."""
    if status in (401, 403):
        return f"it refused the key or the request ({status})"
    if status in (429, 432, 433):
        return f"its limit is used up ({status})"
    return f"it answered {status}"
