"""For tests whose subject isn't approvals (Permissions phase 8): an app paired for real starts approved for nothing,
so a test about what it asks approves it for every permission first. Ground B phase 11: an app approved for nothing
known (None) is refused, so this names each permission, and each method another paired app offers."""

from __future__ import annotations

from pathlib import Path

from hiro_channel_sdk.approvals import APPS_ASK, ASKABLE, ApprovedItem

from hirocli.domain import approvals
from hirocli.domain.extensions import list_paired_extensions
from hirocli.runtime.asks_between_extensions import offered_methods


def approve_every_app(workspace: Path) -> None:
    apps = list_paired_extensions(workspace)
    offered = sorted({m for app in apps for m in offered_methods(app.info)})
    every = [ApprovedItem(permission=p) for p in sorted(ASKABLE) if p != APPS_ASK]
    every += [ApprovedItem(permission=APPS_ASK, subject=m) for m in offered]
    for app in apps:
        approvals.write(workspace, app.extension_id, every)
