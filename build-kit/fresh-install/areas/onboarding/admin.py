"""The admin, asked as its own page asks it, through the front door at the core's name: what the sign-in page asks,
the owner's sign-in, and a button a person presses.

    python admin.py <core name> nobody               nobody can sign in yet (what the sign-in page asks first)
    python admin.py <core name> sign-in <name>       the owner signs in as <name>
    python admin.py <core name> scan-env <name>      signs in, then presses Providers' "Scan environment"

The password is read from LAB_PASSWORD (never a command's argument). Runs inside the throwaway machine
(areas/onboarding/*), with the standard library only. Prints each answer (never the password or the session), and
exits 1 when the admin didn't answer as a person's page needs.
"""

from __future__ import annotations

import http.client
import json
import os
import sys

TIMEOUT_S = 60
FRONT_DOOR = ("127.0.0.1", 80)  # Caddy, as the core set it up


def ask(core: str, method: str, path: str, body: dict | None = None, cookie: str = "") -> tuple[int, dict, str]:
    """One request to the front door (Caddy on port 80) for ``<core>.local``: its status, its JSON, its cookie."""
    headers = {"Host": f"{core}.local", "Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    if cookie:
        headers["Cookie"] = cookie
    conn = http.client.HTTPConnection(*FRONT_DOOR, timeout=TIMEOUT_S)
    try:
        conn.request(method, path, body=data, headers=headers)
        answer = conn.getresponse()
        text = answer.read().decode("utf-8", "replace")
        session = (answer.getheader("Set-Cookie") or "").split(";", 1)[0]
    finally:
        conn.close()
    try:
        found = json.loads(text) if text else {}
    except json.JSONDecodeError:
        found = {"text": text[:500]}
    print(f"{method} {path}: HTTP {answer.status} {json.dumps(found)[:1000]}")
    return answer.status, found, session


def sign_in(core: str, name: str) -> str:
    """The owner's session cookie, or exits."""
    password = os.environ.get("LAB_PASSWORD", "")
    if not password:
        raise SystemExit("LAB_PASSWORD isn't set")
    status, found, session = ask(core, "POST", "/api/auth/sign-in", {"sign_in": name, "password": password})
    if status != 200 or not session:
        raise SystemExit(f"the owner couldn't sign in (HTTP {status})")
    print(f"signed in as {found.get('person', {}).get('name')}")
    return session


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[1] not in ("nobody", "sign-in", "scan-env") or (argv[1] != "nobody" and len(argv) < 3):
        print(__doc__)
        return 2
    core, what = argv[0], argv[1]
    if what == "nobody":
        status, found, _ = ask(core, "GET", "/api/auth/me")
        return 0 if status == 200 and found.get("anyone_signs_in") is False else 1
    session = sign_in(core, argv[2])
    if what == "sign-in":
        status, found, _ = ask(core, "GET", "/api/auth/me", cookie=session)
        return 0 if status == 200 and found.get("signed_in") and found.get("owner") else 1
    status, _, _ = ask(core, "POST", "/api/providers/scan-env", {}, cookie=session)
    return 0 if status == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
