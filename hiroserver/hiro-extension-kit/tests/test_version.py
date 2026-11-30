"""The version answer an app's health route adds, and what the app declares of its version to the core."""

import dataclasses

import pytest
from hiro_channel_sdk import ExtensionClient
from hiro_commons import versions

from hiro_extension_kit import extension, hiroleague, version
from hiro_extension_kit.hiroleague import link


@pytest.fixture
def app_version(monkeypatch: pytest.MonkeyPatch):
    """The test app as a release built with 0.3.14, its link up or down as the test says."""

    def set_to(carried: str, *, connected: bool, core: dict | None = None) -> None:
        monkeypatch.setattr(extension, "_extension", dataclasses.replace(extension.ext(), version=carried))
        monkeypatch.setenv(versions.HANDED_BUILT_WITH, "0.3.14+b88")
        monkeypatch.setattr(ExtensionClient, "connected", property(lambda self: connected))
        monkeypatch.setattr(link, "core_said", core or {})

    return set_to


def test_a_release_built_before_the_kits_last_changed_is_behind(app_version):
    app_version("0.1.7+b12", connected=True, core={"version": "0.3.16+b90", "build": 90, "kits": "0.3.15"})
    assert version.answer() == {
        "version": "0.1.7+b12", "build": 12, "dev": False, "edited": False, "built_with": "0.3.14+b88",
        "behind": True, "needs_core": None, "core": {"version": "0.3.16+b90", "build": 90},
    }


def test_a_dev_build_with_edits_on_an_older_core_names_the_release_it_needs(app_version):
    app_version("0.1.8.dev3+g1a2b3c4.dirty", connected=True, core={"version": "0.3.13+b80", "build": 80, "kits": None})
    said = version.answer()
    assert (said["build"], said["dev"], said["edited"]) == (None, True, True)
    assert said["behind"] is None  # the core doesn't say where its kits last changed
    assert said["needs_core"] == "0.3.14"


def test_without_the_core_nothing_is_said_of_it(app_version):
    app_version("0.1.7+b12", connected=False, core={"version": "0.3.16+b90", "build": 90, "kits": "0.3.15"})
    said = version.answer()
    assert (said["core"], said["behind"], said["needs_core"]) == (None, None, None)
    version.VersionAnswer.model_validate(said)  # the health answer's shape


def test_the_app_declares_its_build_and_what_it_is_built_with(app_version):
    app_version("0.1.7+b12", connected=False)
    info = hiroleague.info_for("http://test.hiro.local")
    assert (info.version, info.build, info.built_with) == ("0.1.7+b12", 12, "0.3.14+b88")
