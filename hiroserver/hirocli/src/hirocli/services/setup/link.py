"""The setup link as the person opens it (Onboarding, phase 4): the install's last line, and ``hiro setup link``.

The address is the core's name on the network (``http://hiro.local``) when the front door serves this core there,
else this machine's own (``http://localhost:<admin port>``); then ``/welcome#<code>`` (``domain/setup_link.py``).
"""

from __future__ import annotations

from pathlib import Path

import httpx
from hiro_commons.log import Logger

from ...admin_address import lan_url, local_url
from ...domain.setup_link import link_url, new_code

log = Logger.get("SETUP.LINK")

_PROBE_TIMEOUT_S = 3.0


def _name_reaches_this_core(site_domain: str, code: str) -> bool:
    """Whether the front door's name leads to this core: asked through port 80, its answer about this very code
    says so (another core on the machine, a dev copy beside the service, answers otherwise)."""
    try:
        answer = httpx.post("http://127.0.0.1/api/auth/welcome/check", json={"code": code},
                            headers={"Host": site_domain}, timeout=_PROBE_TIMEOUT_S)
    except httpx.HTTPError:
        return False
    return answer.status_code == 200 and answer.json().get("state") == "good"


def make_link(workspace_path: Path, admin_port: int, site_domain: str, *, front_door: bool | None) -> str:
    """A new setup link, replacing any other (SetupLinkError once there is an owner: its words are for people).
    ``front_door`` None: whether the core's name reaches this core is asked of the front door itself."""
    code = new_code(workspace_path)
    if front_door is None:
        front_door = _name_reaches_this_core(site_domain, code)
    url = link_url(lan_url(site_domain, front_door=front_door) or local_url(admin_port), code)
    log.info("🔗 Setup link made — it makes its opener the owner, once", workspace=str(workspace_path))
    return url
