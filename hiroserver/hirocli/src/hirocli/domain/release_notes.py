"""A piece's release notes, read from its changelog (Onboarding, phase 6: an upgrade's What's new).

Each repo's ``CHANGELOG.md`` holds every release, newest first, in the layout the deploy writes (build-kit
``work/release.py``, ``changelog-guide.md``): a ``## <Name> <version> · build <n> - <when>`` heading per release, a
heading marked ``[FAILED]`` for one that never ran live, then its changes. An app's are ``### <Kind>`` (Added,
Changed, Fixed...) then ``- `` lines; the core repo's add a level, ``### <Component>`` (Core, UI kit...) over
``#### <Kind>``. An app's package carries its changelog beside its manifest; the core's packages carry the core's.

Pure but for nothing: the callers read the text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from hiro_commons.versions import order

# Keep a Changelog's kinds of change: a ``###`` heading that is one of them is a kind, any other a component
KINDS = ("Added", "Changed", "Deprecated", "Removed", "Fixed", "Security")

_HEADING = re.compile(r"## .+? (?P<numbers>\d+\.\d+\.\d+) · build (?P<build>\d+) - (?P<when>.+?)(?P<failed> \[FAILED\])?")
_MARKUP = re.compile(r"\*\*|`")


@dataclass(frozen=True)
class Change:
    kind: str
    items: list[str]


@dataclass(frozen=True)
class Release:
    version: str  # as the piece carries it: 0.3.0+b2
    when: str  # as the changelog says it, for people: "Mon, Nov 30, 2026, 7:30 PM"
    failed: bool
    changes: list[Change] = field(default_factory=list)


def _plain(line: str) -> str:
    """A line for people: the changelog's bold and code marks taken out (the page shows text, never markup)."""
    return _MARKUP.sub("", line).strip()


def parse(text: str, component: str | None = None) -> list[Release]:
    """Every release in a changelog, newest first, each with its changes in the changelog's order. ``component`` keeps
    one component's changes of the core repo's changelog (``Core``); an app's changelog has none, and keeps all."""
    releases: list[Release] = []
    kinds: dict[str, list[str]] = {}
    part: str | None = None
    kind = ""
    for raw in text.splitlines():
        line = raw.rstrip()
        heading = _HEADING.fullmatch(line)
        if heading:
            kinds = {}
            releases.append(Release(version=f"{heading['numbers']}+b{heading['build']}", when=heading["when"],
                                    failed=bool(heading["failed"]), changes=[]))
            part, kind = None, ""
            continue
        if not releases:
            continue
        if line.startswith("#### "):
            kind = line[5:].strip()
        elif line.startswith("### "):
            title = line[4:].strip()
            if title in KINDS:
                kind = title
            else:
                part, kind = title, ""
        elif line.startswith("- ") and kind and (component is None or part == component):
            items = kinds.get(kind)
            if items is None:
                items = kinds[kind] = []
                releases[-1].changes.append(Change(kind, items))
            items.append(_plain(line[2:]))
        elif line.startswith("  ") and kind and kinds.get(kind) and (component is None or part == component):
            kinds[kind][-1] = f"{kinds[kind][-1]} {_plain(line)}"  # a line's continuation
    return releases


def between(releases: list[Release], after: str, upto: str) -> list[Release]:
    """The releases newer than ``after`` and no newer than ``upto`` (by the version reader's order), newest first;
    those that never ran live, and those with nothing for this reader, left out."""
    low, high = order(after), order(upto)
    return [r for r in releases if low < order(r.version) <= high and not r.failed and r.changes]
