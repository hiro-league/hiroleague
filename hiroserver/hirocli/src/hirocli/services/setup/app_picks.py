"""An app's AI picks in its setup items (Onboarding, phase 5): a field that names one of the app's declared uses
(``SetupField.use``) is the core's to fill and keep. The app lists it with no options and never takes its value.

- **Its options** are the core's profiles that can serve the use: one that reads a folder (a code review) runs only on
  Claude Code or Codex, so only plan profiles; any other use, any ready profile. A plan tool signed in with no profile
  yet is offered too (``new:<tool>``): picking it makes its profile, so nobody goes to the Catalog first.
- **Its value** is the use's pick now, in ``ai.uses`` (``<app>:<use>``), the same key the Catalog's Uses tab and the
  app's own ``ai.uses.set`` write.
- **An item of such picks alone** is done when each of its uses has a profile.

Pure, beside two small readers: the caller hands in the profiles, the tools signed in and the picks.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from hiro_channel_sdk.offers import FIELD_AI, SetupChoice, SetupItem

NEW = "new:"  # a plan tool signed in that has no profile yet: picking it makes one
PLAN = "plan"  # a profile's kind when it runs on Claude Code or Codex


@dataclass(frozen=True)
class SignedInTool:
    """A plan tool signed in now: its catalog id (claude_code), its name, and the first model it offers."""

    id: str
    name: str
    model: str


def _fits(profile: Mapping[str, Any], reads_folder: bool) -> bool:
    return bool(profile.get("ready")) and (profile.get("kind") == PLAN or not reads_folder)


def options_for(use: Mapping[str, Any], profiles: Iterable[Mapping[str, Any]],
                tools: Iterable[SignedInTool]) -> list[SetupChoice]:
    """The choices for one use (an ``ExtensionUse`` dict): the profiles that fit, then, for a use that reads a folder,
    each signed-in plan tool no profile runs on yet. The first is the recommended one."""
    reads_folder = bool(use.get("folder"))
    fit = [p for p in profiles if _fits(p, reads_folder)]
    out = [SetupChoice(value=str(p["id"]), label=str(p.get("label") or p["id"])) for p in fit]
    if reads_folder:
        used = {str(p.get("provider") or "") for p in fit}
        out += [SetupChoice(value=NEW + t.id, label=f"{t.name}, on your plan") for t in tools if t.id not in used]
    if out:
        out[0] = out[0].model_copy(update={"recommended": True})
    return out


def with_picks(item: SetupItem, uses: Mapping[str, Mapping[str, Any]], profiles: list[Mapping[str, Any]],
               tools: list[SignedInTool], picks: Mapping[str, str | None]) -> SetupItem:
    """The item as the owner sees it: each of its use fields with its options and the use's pick now. An item of use
    fields alone is done when every use has a pick. A field naming a use the app doesn't declare gets no options."""
    fields = []
    for f in item.fields:
        if f.kind != FIELD_AI or not f.use:
            fields.append(f)
            continue
        use = uses.get(f.use)
        fields.append(f.model_copy(update={
            "options": options_for(use, profiles, tools) if use is not None else [],
            "value": picks.get(f.use) or None,
        }))
    picked_only = bool(fields) and all(f.kind == FIELD_AI and f.use for f in fields)
    done = all(picks.get(f.use) for f in fields) if picked_only else item.done
    return item.model_copy(update={"fields": fields, "done": done})


def split_values(item: SetupItem, values: Mapping[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """The values the app takes (its own fields), and the core's picks by use ({use: "" | profile id | new:<tool>})."""
    use_of = {f.key: f.use for f in item.fields if f.kind == FIELD_AI and f.use}
    own = {k: v for k, v in values.items() if k not in use_of}
    picks = {use_of[k]: v.strip() for k, v in values.items() if k in use_of}
    return own, picks


def new_profile(tool: SignedInTool) -> tuple[str, dict[str, Any]]:
    """The profile made for a plan tool picked before it had one: its id and its fields (``ai.profiles.<id>``)."""
    return tool.id.replace("_", "-"), {"label": tool.name, "model": f"{tool.id}:{tool.model}"}


def signed_in_tools(statuses: Iterable[Mapping[str, Any]]) -> list[SignedInTool]:
    """The plan tools signed in now, from ``plans.ops.all_status``'s rows, each with the first model it offers."""
    out = []
    for s in statuses:
        models = s.get("models") or []
        if s.get("signed_in") and models:
            out.append(SignedInTool(id=str(s["id"]), name=str(s.get("name") or s["id"]), model=str(models[0]["id"])))
    return out
