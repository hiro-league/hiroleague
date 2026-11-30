from hirocli.domain.release_notes import between, parse

APP = """# Changelog

Every release of CodeHiro, newest first.

## CodeHiro 0.3.0 · build 1 - Mon, Dec 14, 2026, 7:30 PM

Needs Hiro League 0.3.0 or newer.

### Added

- **Nightly report:** Every project, ready each morning.
- Reviews say how long each took,
  and what it cost.

### Fixed

- A token is kept after a restart.

## CodeHiro 0.2.1 · build 2 - Thu, Dec 3, 2026, 10:05 AM [FAILED]

### Fixed

- Never ran.

## CodeHiro 0.2.0 · build 1 - Mon, Nov 30, 2026, 7:30 PM

### Added

- `Work › Releases`.
"""

CORE = """# Changelog

## Hiro League 0.3.0 · build 2 - Mon, Nov 30, 2026, 7:30 PM

### Core

#### Added

- The menu shows the version.

### UI kit

#### Added

- `AppShell` takes `version`.

## Hiro League 0.2.0 · build 1 - Sun, Nov 1, 2026, 9:00 AM

### UI kit

#### Fixed

- Only the kit changed.
"""


def test_an_apps_releases_are_read_with_their_kinds_and_lines():
    releases = parse(APP)
    assert [r.version for r in releases] == ["0.3.0+b1", "0.2.1+b2", "0.2.0+b1"]
    newest = releases[0]
    assert newest.when == "Mon, Dec 14, 2026, 7:30 PM"
    assert [(c.kind, c.items) for c in newest.changes] == [
        ("Added", ["Nightly report: Every project, ready each morning.", "Reviews say how long each took, and what it cost."]),
        ("Fixed", ["A token is kept after a restart."]),
    ]
    assert releases[1].failed
    assert releases[2].changes[0].items == ["Work › Releases."]


def test_the_core_keeps_one_components_changes():
    releases = parse(CORE, component="Core")
    assert [(c.kind, c.items) for c in releases[0].changes] == [("Added", ["The menu shows the version."])]
    assert releases[1].changes == []


def test_between_takes_the_releases_since_the_running_one():
    releases = parse(APP)
    # The failed one never ran live: left out
    assert [r.version for r in between(releases, "0.2.0+b1", "0.3.0+b1")] == ["0.3.0+b1"]
    assert between(releases, "0.3.0+b1", "0.3.0+b1") == []
    # A dev build of the next patch is newer than the release before it
    assert [r.version for r in between(releases, "0.1.9", "0.2.0.dev5")] == []
    assert [r.version for r in between(releases, "0.1.9", "0.2.0+b1")] == ["0.2.0+b1"]


def test_a_release_with_nothing_for_this_reader_is_left_out():
    assert [r.version for r in between(parse(CORE, component="Core"), "0.1.0", "0.3.0+b2")] == ["0.3.0+b2"]


def test_text_with_no_release_reads_as_none():
    assert parse("# Changelog\n\nNothing yet.\n") == []
