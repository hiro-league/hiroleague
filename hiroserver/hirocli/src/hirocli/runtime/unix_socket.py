"""Connecting to a unix socket on every system: how the core reaches the front door's admin API (Caddy).

Linux and macOS have it in Python's socket module. Windows has had unix sockets since Windows 10 (1803), and Caddy
listens on one there, but Python on Windows has no ``socket.AF_UNIX``: its socket module makes the socket, and only
the connect, whose address it can't write, is Winsock's own ``connect`` through ctypes. Windows checks the socket
file's permissions at the connect (write access, as on Linux), so the socket's folder is what keeps others out.
"""

from __future__ import annotations

import ctypes
import socket
import sys

# AF_UNIX's number on Windows (winsock2.h), which Python's socket module doesn't name there
AF_UNIX_WINDOWS = 1
# sockaddr_un's path: 108 bytes, its terminating NUL included (afunix.h; the same on Linux)
SUN_PATH_MAX = 108


class _SockaddrUn(ctypes.Structure):
    _fields_ = [("sun_family", ctypes.c_ushort), ("sun_path", ctypes.c_char * SUN_PATH_MAX)]


def too_long(path: str) -> bool:
    """Whether ``path`` is too long for a unix socket (its bytes and the NUL past 108)."""
    return len(path.encode("utf-8")) >= SUN_PATH_MAX


def connect(path: str, timeout: float) -> socket.socket:
    """A socket connected to the unix socket at ``path``, with ``timeout`` on its reads and writes; OSError when
    nothing listens there or this account may not open it."""
    if too_long(path):
        raise OSError(f"The socket path is longer than {SUN_PATH_MAX - 1} bytes: {path}")
    if sys.platform != "win32":
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(timeout)
            sock.connect(path)
        except OSError:
            sock.close()
            raise
        return sock
    return _connect_windows(path, timeout)


def _connect_windows(path: str, timeout: float) -> socket.socket:
    sock = socket.socket(AF_UNIX_WINDOWS, socket.SOCK_STREAM, 0)
    try:
        ws2 = ctypes.WinDLL("ws2_32", use_last_error=True)  # type: ignore[attr-defined]  # Windows only
        ws2.connect.argtypes = [ctypes.c_size_t, ctypes.c_void_p, ctypes.c_int]
        ws2.connect.restype = ctypes.c_int
        address = _SockaddrUn(AF_UNIX_WINDOWS, path.encode("utf-8"))
        # Blocking, before the timeout: a timeout makes the socket non-blocking, and a local connect answers at once
        if ws2.connect(sock.fileno(), ctypes.byref(address), ctypes.sizeof(address)) != 0:
            code = ctypes.get_last_error()  # type: ignore[attr-defined]  # Windows only
            raise OSError(code, f"{ctypes.FormatError(code).strip()} ({path})")  # type: ignore[attr-defined]
        sock.settimeout(timeout)
    except OSError:
        sock.close()
        raise
    return sock
