"""The package cache's web app on Simone (cache-start.sh): proxpi, with each new file downloaded once and passed on.

proxpi alone sends a machine to PyPI when a new file takes longer than its wait, while it downloads its own copy: the
file came from the internet twice at the same time (torch's 126 MB held a Windows install for 49 minutes). Here the
first machine that asks starts the one download, and every machine gets the bytes from Simone as they arrive: none is
left without an answer long enough for its uv to give up (30 s, for the uv that Hiro's own service runs). A kept file
and the index are proxpi's own answers, unchanged.

    gunicorn --pythonpath ~/hiro-fresh --threads <many> "pypi_cache:app()"

``Downloads`` is standard library only (test_pypi_cache.py); ``app`` alone needs proxpi, whose version cache-start.sh
pins: it reads proxpi's internals.
"""

from __future__ import annotations

import logging
import os
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path

log = logging.getLogger("pypi_cache")

PART = ".proxpi-partial"  # proxpi's own name for an unfinished file: it deletes those when it starts
_CHUNK = 256 * 1024
_UPSTREAM_S = 60  # PyPI silent for this long: the download failed


class DownloadError(Exception):
    """A file that didn't come from PyPI. ``status`` is PyPI's own answer, None when it gave none."""

    def __init__(self, words: str, status: int | None = None) -> None:
        super().__init__(words)
        self.status = status


class Download:
    """One file on its way from the internet to the disk, read by any number of machines as it arrives."""

    def __init__(self, url: str, target: Path) -> None:
        self.url, self.target = url, target
        self._path = target.with_name(target.name + PART)
        self._changed = threading.Condition()
        self._started = self._done = False
        self._size: int | None = None
        self._got = 0
        self._error: DownloadError | None = None

    def size(self) -> int | None:
        """The whole file's size, once PyPI has answered (None: it didn't say). Raises DownloadError."""
        with self._changed:
            self._changed.wait_for(lambda: self._started or self._error)
            if self._error:
                raise self._error
            return self._size

    def chunks(self) -> Iterator[bytes]:
        """The file from its start, each part as soon as it is here. Raises DownloadError when the rest won't come: the
        machine's answer is then cut, never ended as if it were whole."""
        at = 0
        while True:
            with self._changed:
                self._changed.wait_for(lambda at=at: self._got > at or self._done or self._error)
                if self._error:
                    raise self._error
                if self._got == at:
                    return
                # Opened for each part, under the lock the rename takes: the file can then be renamed at any time
                with self._path.open("rb") as f:
                    f.seek(at)
                    part = f.read(min(_CHUNK, self._got - at))
            at += len(part)
            yield part

    def run(self) -> None:
        """Download it; the file is under its own name only when it is whole. Raises DownloadError."""
        self.target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with urllib.request.urlopen(self.url, timeout=_UPSTREAM_S) as answer, self._path.open("wb") as out:  # noqa: S310 — the index's own address
                size = answer.headers.get("Content-Length")
                with self._changed:
                    self._size = int(size) if size else None
                    self._started = True
                    self._changed.notify_all()
                while part := answer.read1(_CHUNK):
                    out.write(part)
                    out.flush()
                    with self._changed:
                        self._got += len(part)
                        self._changed.notify_all()
            if self._size is not None and self._got != self._size:
                raise DownloadError(f"cut after {self._got} of {self._size} bytes")
            with self._changed:
                self._path.replace(self.target)
                self._path = self.target
        except urllib.error.HTTPError as e:
            raise DownloadError(f"PyPI answered {e.code}", e.code) from e
        except OSError as e:
            raise DownloadError(f"{type(e).__name__}: {e}") from e

    def end(self, error: DownloadError | None) -> None:
        """Tell the machines that read it: the file is whole, or the rest won't come."""
        with self._changed:
            self._error, self._done = error, error is None
            if error:
                self._path.unlink(missing_ok=True)
            self._changed.notify_all()


class Downloads:
    """The files on their way, one download each however many machines ask."""

    def __init__(self, keep: Callable[[Path], None]) -> None:
        self._keep = keep  # told of each new file, whole and under its own name
        self._lock = threading.Lock()
        self._on_the_way: dict[Path, Download] = {}

    def get(self, url: str, target: Path) -> Download | None:
        """The file's download, started when nobody asked for it before; None when the file is kept already."""
        with self._lock:
            download = self._on_the_way.get(target)
            if download is None and not target.is_file():
                download = self._on_the_way[target] = Download(url, target)
                threading.Thread(target=self._run, args=(download,), name=f"download-{target.name}", daemon=True).start()
            return download

    def _run(self, download: Download) -> None:
        error: DownloadError | None = None
        try:
            download.run()
            self._keep(download.target)
        except DownloadError as e:
            error = e
            # A wheel without a metadata file of its own is normal: uv then reads the wheel
            log.log(logging.INFO if e.status == 404 else logging.WARNING, "%s didn't come: %s", download.target.name, e)
        except Exception as e:  # whatever it is, the machines that wait are told
            error = DownloadError(f"{type(e).__name__}: {e}")
            log.exception("%s didn't come", download.target.name)
        # Ended before it leaves the list: the next try of a failed file writes under the same unfinished name, which the
        # end deletes
        download.end(error)
        with self._lock:
            del self._on_the_way[download.target]


def app():  # noqa: ANN201 — Flask's type, which only Simone has
    """proxpi's app, answering a file it doesn't keep yet from that file's one download."""
    import flask
    from proxpi import _cache, server

    files = server.cache.file_cache
    kept_file = server.app.view_functions["get_file"]

    def keep(path: Path) -> None:
        """proxpi knows the file from here on, with one hit (the machine it came for). Past the cache's size the files
        asked for least go, as proxpi's own ``_evict_lfu`` does, which asks PyPI for a file's size first."""
        with files._evict_lock:
            key = path.relative_to(files.cache_dir).as_posix()
            files._files[key] = _cache._CachedFile(str(path), path.stat().st_size, 1)
            total = sum(f.size for f in files._files.values())
            for other, f in sorted(files._files.items(), key=lambda item: (item[1].n_hits, item[1].size)):
                if total <= files.max_size:
                    break
                if other != key:
                    del files._files[other]
                    os.unlink(f.path)
                    total -= f.size

    downloads = Downloads(keep)

    def get_file(package_name: str, file_name: str):  # noqa: ANN202
        try:
            url = server.cache.root_cache.get_file_url(package_name, file_name)
        except _cache.NotFound:
            flask.abort(404)
        download = downloads.get(url, Path(files.cache_dir, *files._get_key(url).split("/")))
        if download is None:
            return kept_file(package_name, file_name)
        try:
            size = download.size()
        except DownloadError as e:
            flask.abort(404 if e.status == 404 else 502)
        answer = flask.Response(download.chunks(), mimetype="application/octet-stream")
        answer.content_length = size
        return answer

    server.app.view_functions["get_file"] = get_file
    # What this cache runs, so that cache-start.sh sees one started from other files
    server.app.add_url_rule("/made-of", "made_of", lambda: os.environ.get("CACHE_MADE_OF", ""))
    return server.app
