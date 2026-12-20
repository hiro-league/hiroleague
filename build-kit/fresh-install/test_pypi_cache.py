"""The package cache's one download per new file (pypi_cache.py), against a small PyPI on 127.0.0.1."""

from __future__ import annotations

import re
import sys
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import machines
import pypi_cache
import pytest

HALF = b"a" * 300_000
WHOLE = HALF + b"b" * 300_000


class PyPI(ThreadingHTTPServer):
    """Sends a file's first half, then waits for ``rest`` before the other; counts what it was asked for."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Answers)
        self.rest = threading.Event()
        self.cut = False
        self.asked: list[str] = []

    def url(self, name: str) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/{name}"


class _Answers(BaseHTTPRequestHandler):
    server: PyPI

    def log_message(self, *_: object) -> None: ...

    def do_GET(self) -> None:  # noqa: N802 — http.server's name
        self.server.asked.append(self.path)
        if self.path.endswith(".metadata"):
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(WHOLE)))
        self.end_headers()
        self.wfile.write(HALF)
        self.wfile.flush()
        assert self.server.rest.wait(30)
        if not self.server.cut:
            self.wfile.write(WHOLE[len(HALF):])


@pytest.fixture
def pypi() -> Iterator[PyPI]:
    server = PyPI()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.rest.set()
    server.shutdown()
    server.server_close()


def _first_half(chunks: Iterator[bytes]) -> bytes:
    got = b""
    while len(got) < len(HALF):
        got += next(chunks)
    return got


def _wait(done: threading.Event) -> None:
    assert done.wait(10), "the download never ended"


def test_a_new_file_is_downloaded_once_and_every_machine_gets_it_as_it_arrives(pypi: PyPI, tmp_path: Path) -> None:
    kept, done = [], threading.Event()
    downloads = pypi_cache.Downloads(lambda path: (kept.append(path), done.set()))
    target = tmp_path / "packages" / "torch.whl"
    machines_ = [downloads.get(pypi.url("torch.whl"), target) for _ in range(3)]
    assert [m.size() for m in machines_] == [len(WHOLE)] * 3
    readers = [m.chunks() for m in machines_]
    got = [_first_half(r) for r in readers]  # PyPI still holds the rest: what is here is passed on already
    assert got == [HALF] * 3
    assert not target.exists()  # never under its own name before it is whole
    pypi.rest.set()
    assert [g + b"".join(r) for g, r in zip(got, readers, strict=True)] == [WHOLE] * 3
    _wait(done)
    assert pypi.asked == ["/torch.whl"]
    assert kept == [target] and target.read_bytes() == WHOLE
    assert [p.name for p in target.parent.iterdir()] == ["torch.whl"]
    # The next machine gets the kept file, from proxpi
    deadline = time.monotonic() + 10
    while downloads.get(pypi.url("torch.whl"), target) is not None:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert pypi.asked == ["/torch.whl"]


def test_a_download_cut_halfway_is_said_not_kept_and_starts_again(pypi: PyPI, tmp_path: Path, caplog) -> None:
    downloads = pypi_cache.Downloads(lambda path: None)
    target = tmp_path / "torch.whl"
    pypi.cut = True
    reader = downloads.get(pypi.url("torch.whl"), target).chunks()
    _first_half(reader)
    pypi.rest.set()
    with pytest.raises(pypi_cache.DownloadError, match=f"cut after {len(HALF)} of {len(WHOLE)} bytes"):
        b"".join(reader)  # the machine's answer breaks off: uv never takes half a file for the whole
    assert list(tmp_path.iterdir()) == []
    (line,) = [r for r in caplog.records if r.name == "pypi_cache"]
    assert line.levelname == "WARNING" and "torch.whl didn't come: cut after" in line.getMessage()
    pypi.cut = False
    deadline = time.monotonic() + 10
    while downloads._on_the_way:  # until then uv's next try gets the same error, and tries again
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert b"".join(downloads.get(pypi.url("torch.whl"), target).chunks()) == WHOLE  # uv's next try
    assert pypi.asked == ["/torch.whl"] * 2


def test_a_file_pypi_doesnt_have_is_answered_as_pypi_does(pypi: PyPI, tmp_path: Path) -> None:
    downloads = pypi_cache.Downloads(lambda path: None)
    with pytest.raises(pypi_cache.DownloadError) as error:
        downloads.get(pypi.url("old.whl.metadata"), tmp_path / "old.whl.metadata").size()
    assert error.value.status == 404


def test_a_pypi_that_doesnt_answer_fails_the_file(tmp_path: Path) -> None:
    downloads = pypi_cache.Downloads(lambda path: None)
    with pytest.raises(pypi_cache.DownloadError) as error:
        downloads.get("http://127.0.0.1:1/torch.whl", tmp_path / "torch.whl").size()
    assert error.value.status is None


def test_the_cache_has_a_thread_for_every_download_of_every_machine_and_more_for_the_index() -> None:
    # A file on its way holds one thread; with 8 in all, uv waited past 30 s for the index and gave up
    script = (Path(__file__).resolve().parent / "cache-start.sh").read_text(encoding="utf-8")
    (threads,) = re.findall(r"--threads (\d+)", script)
    uv_at_once = 50  # uv's own concurrent-downloads
    assert int(threads) > uv_at_once * sum(m.lab for m in machines.MACHINES.values())
