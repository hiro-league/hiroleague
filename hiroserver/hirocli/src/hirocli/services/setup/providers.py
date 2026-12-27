"""The AI providers the person uses, as the welcome wizard sets them (Onboarding, phase 4): the Catalog's own store
(``CredentialStore``, one key per provider), the keys the install found, and each key checked before it is kept.

- **One scan, at install.** With the person's yes, the install looks in its own terminal (the only place their keys
  are: the service never sees them) for the catalog's ``credential_env_keys`` (``found_in``), and the core holds what
  it found (``domain/found_keys.py``). The wizard only shows that: a found key is kept once the person picks it, and the
  rest are deleted once the picks are kept.
- **Nothing is kept until every provider passes its check:** a cloud key with its provider's free model list
  (``key_check``), a local server's address with its probe. A refusal names the provider and what to do.
- **One key per provider** (the store's rule today): a key added for a provider whose key was found replaces it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from hiro_commons.log import Logger

from ...domain import found_keys
from ...domain.credential_store import CredentialStore
from ...domain.found_keys import FoundKey
from ...domain.model_catalog import get_model_catalog
from ...domain.service_keys import KeyNotKept
from .core_items import Context
from .key_check import check_key

log = Logger.get("SETUP.PROVIDERS")

# The kinds of model the wizard picks: a provider is worth offering when it has one of them.
WIZARD_KINDS = ("chat", "stt", "embedding")


@dataclass(frozen=True)
class Found:
    """A provider whose key the install found: its id, its name, and the variable it was in (never the key)."""

    provider_id: str
    name: str
    env: str


@dataclass(frozen=True)
class Added:
    """A provider the person adds here: its key (a cloud one) or its address (a local server)."""

    provider_id: str
    api_key: str = ""
    account_id: str = ""
    base_url: str = ""


@dataclass
class ProvidersSaved:
    saved: bool
    # What is wrong, by provider (nothing kept then); empty when saved.
    refused: dict[str, str] = field(default_factory=dict)
    # The providers kept, in the order the person put them (the first one that does a job gets it by default).
    kept: list[str] = field(default_factory=list)


def found_in(environ: Mapping[str, str]) -> list[FoundKey]:
    """The providers' keys an environment holds (the install's terminal's), for the providers worth offering: the
    install's one scan. The keys are handed to the core to hold, never shown."""
    out: list[FoundKey] = []
    for prov in get_model_catalog().list_providers():
        if prov.hidden or not prov.credential_env_keys or not _does_a_job(prov.id):
            continue
        env = next((name for name in prov.credential_env_keys if environ.get(name, "").strip()), None)
        if env is not None:
            out.append(FoundKey(provider_id=prov.id, env=env, key=environ[env].strip()))
    return out


def check_found(keys: list[FoundKey]) -> str | None:
    """None when each entry names a provider worth offering and one of its own variables; else what is wrong."""
    catalog = get_model_catalog()
    for k in keys:
        prov = catalog.get_provider(k.provider_id)
        if prov is None or k.env not in (prov.credential_env_keys or []) or not _does_a_job(k.provider_id):
            return f"{k.provider_id} isn't a provider whose key setup takes from {k.env}."
        if not k.key.strip():
            return f"{k.env} holds no key."
    return None


def found(ctx: Context) -> list[Found]:
    """What the install found and the core holds: the provider, its name and where the key was (never the key)."""
    catalog = get_model_catalog()
    out: list[Found] = []
    for k in found_keys.held(ctx.path):
        prov = catalog.get_provider(k.provider_id)
        out.append(Found(provider_id=k.provider_id, name=prov.display_name if prov else k.provider_id, env=k.env))
    return out


def _does_a_job(provider_id: str) -> bool:
    catalog = get_model_catalog()
    return any(catalog.list_models(provider_id=provider_id, model_kind=kind) for kind in WIZARD_KINDS)


def _check(provider_id: str, key: str, base_url: str, account_id: str = "") -> str | None:
    """None when the provider takes the key (or answers at the address); else what to do, in words."""
    prov = get_model_catalog().get_provider(provider_id)
    if prov is None:
        return "Hiro's catalog has no such provider."
    if prov.hosting == "local":
        from ...tools.provider import ProviderCheckEndpointTool  # the Catalog page's own probe

        from ...domain.callers import CORE_ITSELF, acting

        with acting(CORE_ITSELF):  # Ground B phase 11: a setup check is the core's own work
            probed = ProviderCheckEndpointTool().execute(provider_id=provider_id, base_url=base_url or None)
        return None if probed.online else f"{prov.display_name} doesn't answer at {probed.base_url}. Start it, then try again."
    if not key:
        return f"Paste the {prov.display_name} API key."
    return check_key(provider_id, prov.display_name, key, account_id)


def save(ctx: Context, found: list[str], added: list[Added]) -> ProvidersSaved:
    """Check every provider picked, then keep them all; one that fails keeps nothing, and each refusal says why."""
    store = CredentialStore(ctx.path, ctx.workspace_id)
    held = {k.provider_id: k.key for k in found_keys.held(ctx.path)}
    by_id = {a.provider_id: a for a in added}
    order = [*[a.provider_id for a in added], *[pid for pid in found if pid not in by_id]]
    refused: dict[str, str] = {}
    for pid in order:
        if pid in by_id:
            a = by_id[pid]
            fix = _check(pid, a.api_key.strip(), a.base_url.strip(), a.account_id.strip())
        elif pid in held:
            fix = _check(pid, held[pid], "")
        else:
            fix = "Hiro holds no key found for it: add it with its key."
        if fix is not None:
            refused[pid] = fix
    if refused:
        log.info(f"⚠️ AI providers not saved — {len(refused)} of {len(order)} refused", providers=sorted(refused))
        return ProvidersSaved(saved=False, refused=refused)
    for pid in order:
        try:
            if pid in by_id:
                a = by_id[pid]
                if a.base_url.strip() and get_model_catalog().get_provider(pid).hosting == "local":
                    store.set_local_endpoint(pid, a.base_url.strip())
                else:
                    store.set_api_key(pid, a.api_key.strip(), account_id=a.account_id.strip() or None)
            else:
                store.set_api_key(pid, held[pid])
        except KeyNotKept as exc:  # its words are for people; the next one would be refused the same way
            return ProvidersSaved(saved=False, refused={pid: str(exc)})
    found_keys.drop(ctx.path)  # the picks are kept: the keys found and not picked go
    log.info(f"✅ AI providers saved — {', '.join(order)}", providers=order)
    return ProvidersSaved(saved=True, kept=order)


def configured(ctx: Context) -> list[str]:
    """The providers already kept, in the store's order: a wizard opened again shows them."""
    return [m.provider_id for m in CredentialStore(ctx.path, ctx.workspace_id).list_configured()
            if m.auth_method in ("api_key", "local_endpoint")]
