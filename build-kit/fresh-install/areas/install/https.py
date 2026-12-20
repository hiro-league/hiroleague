"""Https on the core's name, asked as a device set up for it asks: trusting Hiro's certificate and nothing else.

    python https.py <core name> serves           https://<core>.local answers as http does, its certificate checked
                                                 against the file Set up this device gives
    python https.py <core name> closed           https is removed: nothing listens on its port, and there is no file
    python https.py <core name> file <path>      the certificate a device downloads, saved there (the e2e area trusts it)
    python https.py <core name> same <path>      the certificate is still the one saved there
    python https.py <core name> goes-on <path>   https is off: the name's https sends a link on to http, for a device
                                                 that trusts the certificate saved there (off, there is none to give)

Runs inside the throwaway machine (areas/install, areas/e2e), with the standard library only. The name is asked on
this machine's own front door (FRONT_DOOR), as the other checks do. Exits 1 when it isn't so.
"""

from __future__ import annotations

import http.client
import socket
import ssl
import sys
from pathlib import Path

FRONT_DOOR = "127.0.0.1"
HTTP_PORT, HTTPS_PORT = 80, 443
TIMEOUT_S = 30
DEVICE_FILE = "/api/set-up-device/certificate"


class Https(http.client.HTTPSConnection):
    """A connection to this machine's front door that asks for, and checks, a house name."""

    def __init__(self, name: str, context: ssl.SSLContext) -> None:
        super().__init__(name, HTTPS_PORT, timeout=TIMEOUT_S, context=context)
        self._trust = context

    def connect(self) -> None:
        plain = socket.create_connection((FRONT_DOOR, HTTPS_PORT), timeout=TIMEOUT_S)
        self.sock = self._trust.wrap_socket(plain, server_hostname=self.host)


def ask(conn: http.client.HTTPConnection, name: str, path: str) -> tuple[int, bytes, str]:
    """(its status, its body, where it sends on to)"""
    try:
        conn.request("GET", path, headers={"Host": name})
        answer = conn.getresponse()
        return answer.status, answer.read(), answer.getheader("Location") or ""
    finally:
        conn.close()


def by_http(name: str, path: str) -> tuple[int, bytes, str]:
    return ask(http.client.HTTPConnection(FRONT_DOOR, HTTP_PORT, timeout=TIMEOUT_S), name, path)


def device_file(name: str) -> bytes | None:
    """The certificate a device downloads, from the core's page by http; None while there is none."""
    status, body, _ = by_http(name, DEVICE_FILE)
    print(f"http://{name}{DEVICE_FILE}: HTTP {status}, {len(body)} bytes")
    return body if status == 200 else None


def trusting(certificate: bytes) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # checks the name, and trusts nothing until told
    context.load_verify_locations(cadata=certificate)
    return context


def by_https(name: str, certificate: bytes, path: str = "/") -> tuple[int, bytes, str]:
    """What https answers a device that trusts this certificate."""
    found = ask(Https(name, trusting(certificate)), name, path)
    print(f"https://{name}{path}: HTTP {found[0]} {found[2]}, its certificate trusted")
    return found


def serves(name: str) -> bool:
    certificate = device_file(name)
    if certificate is None:
        return False
    found = by_https(name, certificate)
    return found[0] == 200 and found[0] == by_http(name, "/")[0]


def goes_on(name: str, kept: Path) -> bool:
    found = by_https(name, kept.read_bytes(), "/logs")
    return found[0] == 307 and found[2] == f"http://{name}/logs"


def closed(name: str) -> bool:
    try:
        socket.create_connection((FRONT_DOOR, HTTPS_PORT), timeout=TIMEOUT_S).close()
    except ConnectionRefusedError:
        print(f"nothing listens on port {HTTPS_PORT}")
        return device_file(name) is None
    print(f"port {HTTPS_PORT} still answers")
    return False


def save(name: str, path: Path) -> bool:
    certificate = device_file(name)
    if certificate is not None:
        path.write_bytes(certificate)
    return certificate is not None


def main(argv: list[str]) -> int:
    checks = {"serves": serves, "closed": closed}
    files = {"file": save, "goes-on": goes_on, "same": lambda name, path: device_file(name) == path.read_bytes()}
    if len(argv) == 2 and argv[1] in checks:
        held = checks[argv[1]]
        args: list = [f"{argv[0]}.local"]
    elif len(argv) == 3 and argv[1] in files:
        held = files[argv[1]]
        args = [f"{argv[0]}.local", Path(argv[2])]
    else:
        print(__doc__)
        return 2
    try:
        return 0 if held(*args) else 1
    except (OSError, http.client.HTTPException) as exc:  # a certificate refused is an OSError too (ssl.SSLError)
        print(f"FAILED: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
