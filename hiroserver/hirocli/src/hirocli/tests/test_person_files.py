"""What a `hiro` run through sudo leaves in the person's own folders goes back to them (person_files). The owners are
faked: no check runs as root, and Windows has none."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from hirocli import person_files
from hirocli import release_install as rel

PERSON = 1000


class Owners:
    """Who owns each path: the person, but for the ones named as root's; ``os.chown`` changes it."""

    def __init__(self, monkeypatch, *roots: Path) -> None:
        self.roots = set(roots)
        self.linked: set[Path] = set()
        self.refused: set[Path] = set()
        real = os.lstat

        def lstat(path, **kw):
            st, p = real(path, **kw), Path(path)
            return SimpleNamespace(st_uid=0 if p in self.roots else PERSON, st_gid=0 if p in self.roots else PERSON,
                                   st_mode=st.st_mode, st_nlink=2 if p in self.linked else 1)

        monkeypatch.setattr(person_files, "os", SimpleNamespace(
            lstat=lstat, chown=self.chown, walk=os.walk, environ=os.environ))
        monkeypatch.setattr(person_files.Path, "lstat", lambda p: lstat(p))

    def chown(self, path, uid, gid, *, follow_symlinks=True) -> None:
        assert not follow_symlinks
        if Path(path) in self.refused:
            raise PermissionError(13, "Operation not permitted", str(path))
        assert (uid, gid) == (PERSON, PERSON)
        self.roots.discard(Path(path))


def _program(tmp_path: Path) -> tuple[Path, Path, Path]:
    cache = tmp_path / "tools" / "hiroleague" / "lib" / "typer" / "__pycache__"
    cache.mkdir(parents=True)
    compiled = cache / "main.cpython-312.pyc"
    compiled.write_bytes(b"")
    (cache.parent / "main.py").write_text("")
    return tmp_path / "tools" / "hiroleague", cache, compiled


def test_roots_compiled_files_go_back_to_the_person(tmp_path, monkeypatch) -> None:
    program, cache, compiled = _program(tmp_path)
    owners = Owners(monkeypatch, cache, compiled)
    monkeypatch.setattr(person_files.sys, "prefix", str(program))
    assert person_files.give_back_program() == 2  # only root's: the person's own files aren't touched
    assert owners.roots == set()


def test_a_program_of_roots_stays_roots(tmp_path, monkeypatch) -> None:
    """The service's release: the core's account must never own the program it runs."""
    program, cache, compiled = _program(tmp_path)
    owners = Owners(monkeypatch, program, cache, compiled)
    monkeypatch.setattr(person_files.sys, "prefix", str(program))
    assert person_files.give_back_program() == 0
    assert owners.roots == {program, cache, compiled}


def test_a_file_with_another_name_elsewhere_stays_roots(tmp_path, monkeypatch) -> None:
    program, cache, compiled = _program(tmp_path)
    owners = Owners(monkeypatch, cache, compiled)
    owners.linked.add(compiled)
    assert person_files.give_back(program, PERSON, PERSON) == 1
    assert owners.roots == {compiled}


def test_one_file_refused_doesnt_keep_the_rest(tmp_path, monkeypatch, caplog) -> None:
    program, cache, compiled = _program(tmp_path)
    owners = Owners(monkeypatch, cache, compiled)
    owners.refused.add(cache)
    with caplog.at_level("WARNING"):
        assert person_files.give_back(program, PERSON, PERSON) == 1
    assert owners.roots == {cache}
    assert [r.levelname for r in caplog.records] == ["WARNING"]
    assert "stay root's" in caplog.text


def test_only_root_gives_back_at_exit(monkeypatch) -> None:
    asked: list[object] = []
    monkeypatch.setattr(person_files.atexit, "register", asked.append)
    monkeypatch.setattr(person_files, "is_root", lambda: False)
    person_files.give_back_at_exit()
    assert asked == []
    monkeypatch.setattr(person_files, "is_root", lambda: True)
    person_files.give_back_at_exit()
    assert len(asked) == 1


def _uv_cache(home: Path, monkeypatch) -> Path:
    cache = home / ".cache" / "uv"
    (cache / "wheels").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("UV_CACHE_DIR", raising=False)
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    return cache


def test_the_persons_uv_cache_goes_back_to_them(tmp_path, monkeypatch) -> None:
    """The Mac's sudo keeps HOME: root's uv made ~/.cache/uv, and ~/.cache when there was none."""
    home = tmp_path / "person"
    cache = _uv_cache(home, monkeypatch)
    owners = Owners(monkeypatch, cache.parent, cache, cache / "wheels")
    monkeypatch.setattr(person_files.Path, "stat", lambda p, **kw: SimpleNamespace(st_uid=PERSON, st_gid=PERSON)
                        if p == home else os.stat(p, **kw))
    assert person_files.give_back_uv_cache() == 3
    assert owners.roots == set()


def test_roots_own_uv_cache_stays_roots(tmp_path, monkeypatch) -> None:
    home = tmp_path / "root"
    cache = _uv_cache(home, monkeypatch)
    owners = Owners(monkeypatch, cache)
    monkeypatch.setattr(person_files.Path, "stat", lambda p, **kw: SimpleNamespace(st_uid=0, st_gid=0)
                        if p == home else os.stat(p, **kw))
    assert person_files.give_back_uv_cache() == 0
    assert owners.roots == {cache}


@pytest.mark.parametrize("root", [True, False])
def test_the_service_install_gives_the_uv_cache_back(tmp_path, monkeypatch, root) -> None:
    """Even when uv failed: what it wrote before is in the person's cache."""
    asked: list[bool] = []
    monkeypatch.setattr(rel, "is_root", lambda: root)
    monkeypatch.setattr(rel, "give_back_uv_cache", lambda: asked.append(True))
    monkeypatch.setattr(rel, "find_uv", lambda home, system: "/usr/bin/uv")
    monkeypatch.setattr(rel.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 2, b"", b""))
    lay = rel.Layout(home=tmp_path / "home", data_dir=tmp_path / "home" / "data", system="linux")
    with pytest.raises(rel.ServiceError):
        rel.install_release(lay, "hiroleague==0.0.1")
    assert asked == ([True] if root else [])
