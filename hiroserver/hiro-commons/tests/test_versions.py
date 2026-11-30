"""The version reader: what is handed comes before what is stamped; the carried strings read back."""

import pytest

from hiro_commons import versions


def test_a_release_reads_its_numbers_and_its_build():
    v = versions.parse("0.3.14+b87")
    assert (v.release, v.build, v.dev, v.edited) == ("0.3.14", 87, False, False)


def test_a_dev_build_has_no_build_and_says_its_edits():
    v = versions.parse("0.3.15.dev4+g1a2b3c4d5.dirty")
    assert (v.release, v.build, v.dev, v.edited) == ("0.3.15", None, True, True)
    assert versions.parse("0.3.0").dev  # a version file's line, read from an editable install


def test_a_dev_build_sorts_before_its_release_and_by_its_commits():
    ordered = ["0.1.523+g1a2b3c4d5", "0.2.0.dev600+gabc", "0.2.0.dev605+gdef", "0.2.0+b1", "0.2.1.dev1+g123",
               "0.2.1+b2", "0.10.0"]
    assert sorted(reversed(ordered), key=versions.order) == ordered


def test_a_string_that_isnt_a_version_is_unknown():
    assert versions.parse("next") is versions.UNKNOWN


def test_what_is_handed_comes_before_what_is_stamped(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(versions, "_metadata_version", lambda package: "0.3.0")
    monkeypatch.delenv(versions.HANDED_VERSION, raising=False)
    monkeypatch.delenv(versions.HANDED_BUILT_WITH, raising=False)
    assert versions.of("hirocli").carried == "0.3.0"
    assert versions.built_with().carried == "0.3.0"  # the kit's stamped version
    monkeypatch.setenv(versions.HANDED_VERSION, "0.1.8.dev2+gabc")
    monkeypatch.setenv(versions.HANDED_BUILT_WITH, "0.3.14+b87")
    assert versions.of("homehiro").carried == "0.1.8.dev2+gabc"
    assert versions.built_with().build == 87


def test_a_package_not_installed_is_unknown_and_said(monkeypatch: pytest.MonkeyPatch, caplog):
    monkeypatch.delenv(versions.HANDED_VERSION, raising=False)
    caplog.set_level("WARNING", logger=versions.__name__)
    assert versions.of("no-such-package-anywhere") is versions.UNKNOWN
    assert "isn't installed" in caplog.text


def test_another_pieces_environment_loses_the_handed_versions():
    env = {"PATH": "x", versions.HANDED_VERSION: "0.3.0+b1", versions.HANDED_BUILT_WITH: "0.3.0+b1"}
    assert versions.without_handed(env) == {"PATH": "x"}


def test_an_app_built_before_the_kits_last_changed_is_behind():
    assert versions.behind("0.3.14+b87", "0.3.15") is True
    assert versions.behind("0.3.15.dev2+gabc", "0.3.15") is False  # a dev build counts as the patch it leads to
    assert versions.behind("0.3.16+b90", "0.3.15") is False


def test_behind_is_unknown_without_both_releases():
    assert versions.behind("0.3.14+b87", None) is None
    assert versions.behind("", "0.3.15") is None
    assert versions.behind("next", "0.3.15") is None


def test_an_app_built_with_a_newer_core_names_the_release_it_needs():
    assert versions.needs_newer_core("0.3.17+b91", "0.3.16.dev4+gabc.dirty") == "0.3.17"
    assert versions.needs_newer_core("0.3.16+b90", "0.3.16.dev4+gabc") is None
    assert versions.needs_newer_core("0.3.17+b91", "") is None


def test_the_kits_release_is_handed_else_stamped_else_unknown(monkeypatch: pytest.MonkeyPatch):
    import sys
    import types

    monkeypatch.delenv(versions.HANDED_KITS, raising=False)
    monkeypatch.setitem(sys.modules, "hiro_commons._kits", None)  # a checkout: no stamped module
    assert versions.kits() is None
    monkeypatch.setitem(sys.modules, "hiro_commons._kits", types.SimpleNamespace(KITS="0.3.11"))
    assert versions.kits().release == "0.3.11"
    monkeypatch.setenv(versions.HANDED_KITS, "0.3.12")
    assert versions.kits().release == "0.3.12"
