"""The owner's own LangSmith account: its key, kept with the AI providers' (``CredentialStore``) and checked before it
is saved, and the switch that sends each AI call's trace there.

LangSmith's library is told to send or not by this module alone (``send``): its environment variables
(LANGSMITH_TRACING, LANGCHAIN_TRACING_V2) decide nothing here, so what the switch in Settings shows is what happens.
"""

from __future__ import annotations

import contextvars

from ..domain.credential_store import CredentialStore
from .setup.key_check import KeyCheck, run_check

PROVIDER_ID = "langsmith"
NAME = "LangSmith"
# The account's projects, one of them: free, and only a key that works answers it
_CHECK = KeyCheck("https://api.smith.langchain.com/sessions?limit=1", "x-api-key")


def kept_key(store: CredentialStore | None) -> str | None:
    """The key saved in Settings, else the one the environment gives (a service's hiro.env, a test environment's)."""
    if store is None:
        return None
    return store.get_api_key(PROVIDER_ID) or store.api_key_from_env(PROVIDER_ID)


def check_key(api_key: str) -> str | None:
    """None when LangSmith accepts the key; else what to do, in words for the person."""
    return run_check(_CHECK, NAME, api_key)


def send(api_key: str | None) -> None:
    """Send the traces of the AI calls from now on, with this key; None: send none."""
    import langsmith

    def configure() -> None:
        if api_key:
            # The library keeps the first client it makes, with that day's key: a new key needs a new one
            langsmith.configure(client=langsmith.Client(api_key=api_key), enabled=True)
        else:
            langsmith.configure(enabled=False)

    # In a context of its own: `configure` also sets the choice in the caller's context, which every task started from
    # there would keep over a later change
    contextvars.Context().run(configure)
