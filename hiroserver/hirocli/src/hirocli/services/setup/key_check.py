"""Checking an AI key before it is saved: a call that only lists something (the provider's models, the key's own limits,
the account's files), so no model runs and nothing is billed.

Each cloud provider has its check here: its address and how the key rides with it (a header, never the address, so no
log or proxy holds it). The key is never logged; the lines say the provider, the answer's status and how long it took.

``ask_key`` says what the provider answered: it takes the key, it refuses it, it couldn't say (unreachable, busy), or
nobody asked (AI is fake here, or the provider has no check). ``check_key`` is the same in the setup's terms: words when
the key can't be kept, None when it can.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Literal
from urllib.parse import quote

import httpx
from hiro_commons import switchboard
from hiro_commons.log import Logger

log = Logger.get("SETUP.KEY_CHECK")

# A person waits on the answer: a provider that doesn't answer in this long is said to be unreachable.
CHECK_TIMEOUT_S = 15.0
# Anthropic's API version header, required on every call (docs.anthropic.com, "Versions").
_ANTHROPIC_VERSION = "2023-06-01"


@dataclass(frozen=True)
class KeyCheck:
    """How one provider's key is checked: GET `url` with the key in `header` (`prefix` before it). An `{account_id}` in
    the address is the account the key belongs to. A provider that refuses a key with a 400 or a 404 names what its
    answer then holds in `refusal` ("" when the status alone says it)."""

    url: str
    header: str
    prefix: str = ""
    extra: tuple[tuple[str, str], ...] = ()
    refusal: str | None = None


# What a provider answered about a key: "works"; "refused"; "unclear" (it couldn't be asked, or it didn't say);
# "unchecked" (nobody asked it)
KeyState = Literal["works", "refused", "unclear", "unchecked"]


@dataclass(frozen=True)
class KeyAnswer:
    state: KeyState
    words: str = ""  # for the person; empty when the key works


def _bearer(url: str, refusal: str | None = None) -> KeyCheck:
    return KeyCheck(url, "Authorization", "Bearer ", refusal=refusal)


CHECKS: dict[str, KeyCheck] = {
    "openai": _bearer("https://api.openai.com/v1/models"),
    "anthropic": KeyCheck("https://api.anthropic.com/v1/models", "x-api-key",
                          extra=(("anthropic-version", _ANTHROPIC_VERSION),)),
    # A fix: Google answers a wrong key 400 with this reason, which read as "try again in a moment"
    "google": KeyCheck("https://generativelanguage.googleapis.com/v1beta/models", "x-goog-api-key",
                       refusal="API_KEY_INVALID"),
    "deepseek": _bearer("https://api.deepseek.com/models"),
    # The models the account's key may use (docs.cohere.com/reference/list-models)
    "cohere": _bearer("https://api.cohere.com/v1/models?page_size=1"),
    # The key's own limits (openrouter.ai/docs, "Get current API key")
    "openrouter": _bearer("https://openrouter.ai/api/v1/key"),
    # Voyage lists no models; its files are listed with the same key (docs.voyageai.com/reference)
    "voyage": _bearer("https://api.voyageai.com/v1/files?limit=1"),
    # The account's voices, which a key for speech must be able to read (elevenlabs.io/docs/api-reference/voices/search)
    "elevenlabs": KeyCheck("https://api.elevenlabs.io/v2/voices?page_size=1", "xi-api-key"),
    # Asked in the account, so the account id is checked too (developers.cloudflare.com/api, "Model Search")
    "cloudflare": _bearer("https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/models/search?per_page=1",
                          refusal=""),
}


def _get(url: str, headers: dict[str, str]) -> httpx.Response:
    """The one call out (tests replace it with a fake provider)."""
    return httpx.get(url, headers=headers, timeout=CHECK_TIMEOUT_S)


def ask_key(provider_id: str, provider_name: str, api_key: str, account_id: str = "") -> KeyAnswer:
    """What the provider says of `api_key`. Never raises for an answer it gives, or for one that can't be reached."""
    check = CHECKS.get(provider_id)
    if check is None:
        return KeyAnswer("unchecked", f"{provider_name} has no free way to check a key.")
    return _ask(check, provider_name, api_key, account_id)


def check_key(provider_id: str, provider_name: str, api_key: str, account_id: str = "") -> str | None:
    """None when the provider accepts `api_key`; else what to do, in words for the person."""
    if provider_id not in CHECKS:
        return f"{provider_name}'s key can't be checked here yet: add it on the AI Models & Profiles page."
    return _fix(ask_key(provider_id, provider_name, api_key, account_id))


def run_check(check: KeyCheck, provider_name: str, api_key: str) -> str | None:
    """`check_key` for a key that is no AI provider's too (LangSmith's): the same answers, in the same words."""
    return _fix(_ask(check, provider_name, api_key))


def _fix(answer: KeyAnswer) -> str | None:
    return answer.words if answer.state in ("refused", "unclear") else None


def _ask(check: KeyCheck, provider_name: str, api_key: str, account_id: str = "") -> KeyAnswer:
    try:
        mode = switchboard.check("ai", fakes=True)  # a test environment never calls a provider unasked
    except switchboard.Refused as refused:
        return KeyAnswer("unclear", str(refused))
    if mode == switchboard.FAKE:
        # The stand-in: any key passes, unchecked, and the line says so (the switchboard's fakes).
        log.info(f"✅ AI key taken unchecked — {provider_name} · AI is fake here")
        return KeyAnswer("unchecked", "AI is fake here, so the key wasn't checked.")
    headers = {check.header: f"{check.prefix}{api_key}", **dict(check.extra)}
    started = time.perf_counter()
    try:
        response = _get(check.url.replace("{account_id}", quote(account_id, safe="")), headers)
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeEncodeError) as exc:
        # UnicodeEncodeError: a key pasted with a letter no header can carry, which no provider ever gives
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        log.warning(f"⚠️ AI key not checked — {provider_name} · {type(exc).__name__}", error=type(exc).__name__,
                    elapsed_ms=elapsed_ms)
        if isinstance(exc, UnicodeEncodeError):
            return KeyAnswer("refused", _refused_words(check, provider_name))
        return KeyAnswer("unclear", f"{provider_name} couldn't be reached. Check this machine's internet connection, "
                                    "then try again.")
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    status = response.status_code
    if status == 200:
        log.info(f"✅ AI key checked — {provider_name} · accepted", elapsed_ms=elapsed_ms)
        return KeyAnswer("works")
    log.warning(f"⚠️ AI key not accepted — {provider_name} · {status}", status=status, elapsed_ms=elapsed_ms)
    if status in (401, 403) or (status in (400, 404) and check.refusal is not None and check.refusal in response.text):
        return KeyAnswer("refused", _refused_words(check, provider_name))
    if status == 429:
        return KeyAnswer("unclear", f"{provider_name} says this key is over its limit or has no credit left. Check your "
                                    f"{provider_name} account.")
    return KeyAnswer("unclear", f"{provider_name} answered {status} when asked about this key. Try again in a moment.")


def _refused_words(check: KeyCheck, provider_name: str) -> str:
    if "{account_id}" in check.url:
        return (f"{provider_name} refused this key for this account ID. Check both in your {provider_name} account: the "
                "key needs its Workers AI permission.")
    return f"{provider_name} refused this key. Copy it again from your {provider_name} account and paste it whole."
