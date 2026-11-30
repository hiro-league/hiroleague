"""What's new in the core (Onboarding, phase 6): the Core part of the releases the owner hasn't seen, once."""

from __future__ import annotations

from pathlib import Path

from hirocli.domain import whats_new

CHANGELOG = """# Changelog

## Hiro League 0.4.0 · build 1 - Mon, Dec 21, 2026, 7:30 PM

### Core

#### Added

- Hiro knows the time where you are.

### UI kit

#### Added

- For people building apps.

## Hiro League 0.3.0 · build 2 - Mon, Nov 30, 2026, 7:30 PM

### Core

#### Fixed

- Already seen.
"""


def test_nothing_is_new_the_first_time_it_is_asked(tmp_path: Path) -> None:
    assert whats_new.unseen(tmp_path, "0.4.0+b1", CHANGELOG) == []
    assert whats_new.seen(tmp_path) == "0.4.0+b1"


def test_after_an_upgrade_the_cores_new_notes_show_until_seen(tmp_path: Path) -> None:
    whats_new.mark_seen(tmp_path, "0.3.0+b2")
    (release,) = whats_new.unseen(tmp_path, "0.4.0+b1", CHANGELOG)
    assert release.version == "0.4.0+b1"
    assert [(c.kind, c.items) for c in release.changes] == [("Added", ["Hiro knows the time where you are."])]
    whats_new.mark_seen(tmp_path, "0.4.0+b1")
    assert whats_new.unseen(tmp_path, "0.4.0+b1", CHANGELOG) == []


def test_a_checkout_reads_the_repos_changelog_and_a_package_its_own(tmp_path: Path) -> None:
    package = tmp_path / "site-packages" / "hirocli"
    package.mkdir(parents=True)
    assert whats_new.changelog_text(package) == ""
    (package / whats_new.PACKAGED).write_text(CHANGELOG, encoding="utf-8")
    assert whats_new.changelog_text(package) == CHANGELOG
    # This checkout's own: the repo's CHANGELOG.md
    assert whats_new.changelog_text().startswith("# Changelog")
