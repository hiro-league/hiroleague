"""The fresh-install tools' own rules: the Sandbox's configuration, WSL's paths (fresh.py), what a log may hold (read_logs.py)."""

from __future__ import annotations

import json
import sys
import threading
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path, PureWindowsPath

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))

import fresh
import python_mirror
import pytest
import read_logs


def test_the_sandbox_maps_the_bundle_read_only_and_the_results_writable_and_runs_the_script() -> None:
    root = ET.fromstring(fresh.wsb(PureWindowsPath(r"C:\runs\a\bundle"), PureWindowsPath(r"C:\runs\a\results")))
    folders = {f.findtext("SandboxFolder"): (f.findtext("HostFolder"), f.findtext("ReadOnly"))
               for f in root.iter("MappedFolder")}
    assert folders == {fresh.SANDBOX_BUNDLE: (r"C:\runs\a\bundle", "true"),
                       fresh.SANDBOX_RESULTS: (r"C:\runs\a\results", "false")}
    command = root.findtext("LogonCommand/Command")
    assert f"{fresh.SANDBOX_BUNDLE}\\run-windows.ps1" in command and f"-Results {fresh.SANDBOX_RESULTS}" in command
    assert root.findtext("Networking") == "Enable"  # uv, Python, the packages, WinSW and Caddy come from the internet


def test_a_windows_path_is_where_wsl_mounts_it() -> None:
    assert fresh.to_linux(PureWindowsPath(r"C:\hiro\test-packages\fresh\runs\x")) == "/mnt/c/hiro/test-packages/fresh/runs/x"
    assert fresh.to_linux(PureWindowsPath(r"D:\a")) == "/mnt/d/a"



def _problems(*messages: str) -> str:
    return json.dumps({"groups": [{"level": "WARNING", "area": "X", "messages": list(messages)}]})


def test_the_problems_the_run_causes_on_purpose_pass_and_any_other_fails() -> None:
    on_purpose = _problems("⚠️ Upgrade refused — Hello stays on 0.1.0: Its trial step failed: RuntimeError: 0.1.2: this "
                           "migration fails on purpose.", "❌ No chat LLM configured — replies will be canned fallbacks")
    assert read_logs.problems(on_purpose) == []
    other = _problems("⚠️ Site names — avahi-publish isn't installed here, so names aren't announced on the LAN.")
    assert read_logs.problems(other) == [("WARNING X: ⚠️ Site names — avahi-publish isn't installed here, so names "
                                          "aren't announced on the LAN.")]


def test_a_traceback_passes_only_when_the_run_caused_it() -> None:
    expected = "hiro[9]: Traceback (most recent call last):\nhiro[9]:   File x\nhiro[9]: RuntimeError: 0.1.2: this migration fails on purpose"
    assert read_logs.service(expected) == []
    crash = "Traceback (most recent call last):\n  File x\nImportError: DLL load failed while importing _pydantic_core"
    assert len(read_logs.service(crash)) == 2  # the traceback and the failed load, each named


def _mirror(tmp_path: Path, monkeypatch) -> tuple[str, list[str]]:
    fetched: list[str] = []

    def fake_fetch(url: str, target: Path) -> None:  # stands in for GitHub
        fetched.append(url)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"python build")

    monkeypatch.setattr(python_mirror.Mirror, "_fetch", staticmethod(fake_fetch))
    python_mirror.Mirror.folder = tmp_path
    server = python_mirror.ThreadingHTTPServer(("127.0.0.1", 0), python_mirror.Mirror)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}", fetched


def test_the_python_mirror_downloads_a_build_once_then_serves_it_from_disk(tmp_path, monkeypatch) -> None:
    base, fetched = _mirror(tmp_path, monkeypatch)
    for _ in range(2):
        with urllib.request.urlopen(f"{base}/20260211/cpython-3.12.12.tar.gz") as r:
            assert r.read() == b"python build"
    assert fetched == [f"{python_mirror.UPSTREAM}/20260211/cpython-3.12.12.tar.gz"]


@pytest.mark.parametrize("path", ["/../secret/x", "/one-part", "/a/b/c", "/a/.."])
def test_the_python_mirror_refuses_any_other_path(tmp_path, monkeypatch, path) -> None:
    base, fetched = _mirror(tmp_path, monkeypatch)
    with pytest.raises(urllib.error.HTTPError) as refused:
        urllib.request.urlopen(base + path)
    assert refused.value.code == 404 and fetched == []


# The pinned downloads: what the core downloads on a fresh machine, preloaded where it looks first


def test_the_preloaded_files_are_the_ones_the_core_pins() -> None:
    from hiro_commons.winsw_service import WINSW_SHA256, WINSW_URL

    from hirocli import caddy_release

    windows = dict(fresh.pinned_downloads("windows"))
    assert windows[WINSW_URL] == WINSW_SHA256
    archive, sha256 = caddy_release.ARCHIVES[("windows", "amd64")]
    assert windows[f"{caddy_release.RELEASE_URL}/{archive}"] == sha256
    (linux,) = fresh.pinned_downloads("linux")
    assert linux[0].endswith("_linux_amd64.tar.gz")


def test_the_bundle_gets_each_file_under_the_name_the_core_looks_for(tmp_path, monkeypatch) -> None:
    from hiro_commons import fetch

    from hirocli import cpp_runtime

    fetched = []

    def fake_fetch(url, dest, sha256):
        fetched.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"pinned")
        return True

    monkeypatch.setattr(fetch, "fetch_checked", fake_fetch)
    kept = tmp_path / "downloads"
    kept.mkdir()
    (kept / cpp_runtime.INSTALLER).write_bytes(b"kept from an earlier run")  # never downloaded again
    fresh.fill_downloads(kept, tmp_path / "bundle" / "downloads", "windows")
    names = sorted(p.name for p in (tmp_path / "bundle" / "downloads").iterdir())
    assert names == sorted([fetch.shared_name(url, sha) for url, sha in fresh.pinned_downloads("windows")]
                           + [cpp_runtime.INSTALLER])
    assert len(fetched) == 2


# One machine's part of a run (fresh.py's run_machine): held through the queue, its outcome in words


def _a_run(tmp_path: Path, monkeypatch, machine_run) -> tuple[fresh.Run, object]:
    import machines as m

    host = m.Host("the test host", str(tmp_path / "leases"), reserve_mb=0)
    machine = m.Machine("linux", "a test machine", host, 0, kind="wsl")
    monkeypatch.setattr(fresh, "run_linux", machine_run)
    run_dir = tmp_path / "runs" / "20261128-100000-linux"
    run_dir.mkdir(parents=True)
    return fresh.Run(run_dir.name, run_dir, tmp_path, run_dir / "bundle", None, False, 60, True), machine


def test_a_machine_that_passed_failed_or_stopped_says_so_and_gives_its_lease_back(tmp_path, monkeypatch) -> None:
    import lease

    def passes(root, run_id, machine_dir, bundle, results, *, keep):
        (results / "result.md").write_text("| PASS | uv |\n", encoding="utf-8")
        (results / "result.json").write_text(json.dumps({"passed": True}), encoding="utf-8")

    r, machine = _a_run(tmp_path, monkeypatch, passes)
    assert fresh.run_machine(r, machine) == "passed"
    assert "| PASS | uv |" in (r.dir / "linux" / "output.log").read_text(encoding="utf-8")  # its lines, in its log
    assert lease.leases(machine.host.leases)["leases"] == []

    def stops(*args, **kw):
        raise SystemExit("The run script stopped before its result")

    r, machine = _a_run(tmp_path / "2", monkeypatch, stops)
    assert fresh.run_machine(r, machine) == "failed: The run script stopped before its result"
    assert lease.leases(machine.host.leases)["leases"] == []


def test_a_machine_whose_turn_never_comes_is_skipped(tmp_path, monkeypatch) -> None:
    import lease
    import machines as m

    r, machine = _a_run(tmp_path, monkeypatch, lambda *a, **k: pytest.fail("it started"))
    lease.take(machine.host.leases, machine.lease(r.id), m.owner("another-run", machine))  # held by a live run: this one
    monkeypatch.setattr(m, "POLL_S", 0)
    r = fresh.Run(r.id, r.dir, r.root, r.bundle, None, False, 0, False)
    assert fresh.run_machine(r, machine).startswith("skipped: linux: wsl-20261128-100000-linux is held by run another-run")
