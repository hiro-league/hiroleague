"""Where the admin is said to be (issue 448): its local address always, its LAN name when the front door serves it.
The install reading the service's own workspace is test_install_steps.py's."""

from __future__ import annotations

import io

from rich.console import Console

from hirocli.admin_address import lan_url, print_ready_panel
from hirocli.domain.front_door import ENV_FRONT_DOOR


def test_the_lan_name_shows_only_when_the_front_door_serves_it(monkeypatch) -> None:
    assert lan_url("hiro.local", front_door=True) == "http://hiro.local"
    assert lan_url("hiro.local", front_door=False) is None
    monkeypatch.delenv(ENV_FRONT_DOOR, raising=False)
    assert lan_url("home.local") is None
    monkeypatch.setenv(ENV_FRONT_DOOR, "127.0.0.1:18079")  # what the service gives its server
    assert lan_url("home.local") == "http://home.local"


def test_the_panel_names_both_addresses() -> None:
    out = io.StringIO()
    print_ready_panel(Console(file=out, width=100), 18087, "http://home.local")
    text = out.getvalue()
    assert "http://localhost:18087" in text and "http://home.local" in text and "Hiro is running" in text
