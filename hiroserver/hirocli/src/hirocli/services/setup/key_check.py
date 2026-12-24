"""Checking an AI key before it is saved (Onboarding, phase 3): the provider's list of models, a call that costs
nothing. A key is saved only when its provider answered that list.

Each provider the setup's AI item offers has its check here: its model-list address and how the key rides with it (a
header, never the address, so no log or proxy holds it). The key is never logged; the lines say the provider, the
answer's status and how long it took.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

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
    """How one provider's key is checked: GET `url` with the key in `header` (`prefix` before it)."""

    url: str
    header: str
    prefix: str = ""
    extra: tuple[tuple[str, str], ...] = ()


# The cloud providers whose key the setup's AI item takes: each recommends a chat model in the catalog.
CHECKS: dict[str, KeyCheck] = {
    "openai": KeyCheck("https://api.openai.com/v1/models", "Authorization", "Bearer "),
    "anthropic": KeyCheck("https://api.anthropic.com/v1/models", "x-api-key",
                          extra=(("anthropic-version", _ANTHROPIC_VERSION),)),
    "google": KeyCheck("https://generativelanguage.googleapis.com/v1beta/models", "x-goog-api-key"),
    "deepseek": KeyCheck("https://api.deepseek.com/models", "Authorization", "Bearer "),
}


def _get(url: str, headers: dict[str, str]) -> httpx.Response:
    """The one call out (tests replace it with a fake provider)."""
    return httpx.get(url, headers=headers, timeout=CHECK_TIMEOUT_S)


def check_key(provider_id: str, provider_name: str, api_key: str) -> str | None:
    """None when the provider accepts `api_key`; else what to do, in words for the person. Never raises for an
    answer the provider gives or for a provider that can't be reached: both are the person's to fix."""
    check = CHECKS.get(provider_id)
    if check is None:
        return f"{provider_name}'s key can't be checked here yet: add it on the AI Models & Profiles page."
    return run_check(check, provider_name, api_key)


def run_check(check: KeyCheck, provider_name: str, api_key: str) -> str | None:
    """`check_key` for a key that is no AI provider's too (LangSmith's): the same answers, in the same words."""
    try:
        mode = switchboard.check("ai", fakes=True)  # a test environment never calls a provider unasked
    except switchboard.Refused as refused:
        return str(refused)
    if mode == switchboard.FAKE:
        # The stand-in: any key passes, unchecked, and the line says so (the switchboard's fakes).
        log.info(f"✅ AI key taken unchecked — {provider_name} · AI is fake here")
        return None
    headers = {check.header: f"{check.prefix}{api_key}", **dict(check.extra)}
    started = time.perf_counter()
    try:
        response = _get(check.url, headers)
    except httpx.HTTPError as exc:
        log.warning(f"⚠️ AI key not checked — {provider_name} · unreachable", error=type(exc).__name__,
                    elapsed_ms=int((time.perf_counter() - started) * 1000))
        return f"{provider_name} couldn't be reached. Check this machine's internet connection, then try again."
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    status = response.status_code
    if status == 200:
        log.info(f"✅ AI key checked — {provider_name} · accepted", elapsed_ms=elapsed_ms)
        return None
    log.warning(f"⚠️ AI key not accepted — {provider_name} · {status}", status=status, elapsed_ms=elapsed_ms)
    if status in (401, 403):
        return f"{provider_name} refused this key. Copy it again from your {provider_name} account and paste it whole."
    if status == 429:
        return f"{provider_name} says this key is over its limit or has no credit left. Check your {provider_name} account."
    return f"{provider_name} answered {status} when asked about this key. Try again in a moment."
