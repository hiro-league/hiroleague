"""VisionService — image understanding via a LangChain multimodal vision model.

Model: the "Reading pictures" job's AI profile (``llm.vision_profile``, Phase 7b step 5 — it replaced
the ``IMAGE_VISION_MODEL`` env var and the hard-coded 0.7 / 4096 tuning). No profile → vision is off
(logged once). Default prompt: generic description (override with ``IMAGE_ANALYSIS_PROMPT`` env var).

The model is made by the AI gate from the resolved profile, with that profile's backups (``ai_ask.backups``): one that
fails, takes too long or is at its limit moves to the next. Each call is counted under the profile that ran it. It is
rebuilt when a profile of the chain changes.

Two interfaces:
  - async describe(source, prompt?)  — for the adapter pipeline and async callers
  - describe_sync(source, prompt?)   — for tools and other sync callers
"""

from __future__ import annotations

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_commons.log import Logger

if TYPE_CHECKING:
    from .ai_ask.usage import JobLimits

log = Logger.get("SVC.VISION")

_DEFAULT_PROMPT = (
    "Describe this image concisely. Focus on the main subject, key details, "
    "and anything that would be useful context for a text-based assistant."
)


class VisionService:
    """Describes an image from a URL, data URI, or raw base64 string.

    LangChain model resources are lazy-initialised on first use.
    """

    def __init__(self, workspace_path: Path | None = None) -> None:
        self._workspace_path = workspace_path
        self._model = None
        self._model_key: tuple[Any, ...] | None = None
        self._credential_store = None  # Lazily built when workspace_path is set (avoids repeated disk reads).
        self._off_logged = False

    def invalidate_workspace_credentials(self) -> None:
        """Drop cached credential store and vision model after the credentials index / keyring changes."""
        self._credential_store = None
        self._model = None
        self._model_key = None

    def _workspace_credential_store(self):
        """Return ``(store, workspace_id)`` or None if workspace is not registry-backed."""
        if self._workspace_path is None:
            return None
        from ..domain.credential_store import CredentialStore
        from ..domain.workspace import workspace_id_for_path

        wid = workspace_id_for_path(self._workspace_path)
        if wid is None:
            return None
        if self._credential_store is None:
            self._credential_store = CredentialStore(self._workspace_path, wid)
        return self._credential_store, wid

    def _resolved(self, limits: "JobLimits | None" = None):
        """The vision job's resolved model (``resolve_job_model(..., "vision")``), or None = off. With ``limits``, a
        profile at its limit is passed over for its fallback (as for an app's ask)."""
        if self._workspace_path is None:
            return None
        pair = self._workspace_credential_store()
        if pair is None:
            return None
        from ..domain.preferences import resolve_job_model
        from ..runtime.preferences_runtime import preferences_runtime_for

        store, wid = pair
        prefs = preferences_runtime_for(self._workspace_path).current
        resolved = resolve_job_model(
            prefs, self._workspace_path, "vision", workspace_id=wid, credential_store=store, limits=limits
        )
        if resolved is None and limits is not None and limits.stopped:
            pass  # not off: its AI limit is used, which JobLimits says when it starts and when it ends
        elif resolved is None and not self._off_logged:
            self._off_logged = True
            log.info("Reading pictures is off — no AI profile for it (llm.vision_profile) or its model isn't available")
        elif resolved is not None:
            self._off_logged = False
        return resolved

    def is_available(self) -> bool:
        """Return True when the vision job's AI profile resolves to a model that can run now, within its limit
        (reads AI usage when the profile has a limit: call it off the event loop)."""
        return self._resolved(self._limits()) is not None

    def _limits(self) -> "JobLimits | None":
        if self._workspace_path is None:
            return None
        from .ai_ask.usage import JobLimits

        return JobLimits(self._workspace_path, "vision")

    async def describe(self, source: str, prompt: str | None = None, *, allow_url: bool = False) -> str:
        """Describe the image and return a text description.

        ``source`` may be a URL, a data URI (``data:<mime>;base64,...``),
        or a raw base64-encoded image string (assumed JPEG).
        ``prompt`` overrides the default analysis prompt.
        """
        if not source:
            raise ValueError("Image source is empty")
        if source.startswith(("http://", "https://")) and not allow_url:
            # Ground B: a message carries its picture; an address in one is refused (only the describe command passes one)
            raise ValueError("A photo message carries its picture, not an address: an address isn't used.")

        log.info("Analysing image")
        # Off the loop: the walk reads AI usage for a profile's limits, and a rebuild sets a provider client up.
        model = await asyncio.to_thread(self._get_model)
        effective_prompt = (
            prompt
            or os.environ.get("IMAGE_ANALYSIS_PROMPT")
            or _DEFAULT_PROMPT
        )
        image_url = _resolve_image_url(source)

        from langchain_core.messages import HumanMessage

        message = HumanMessage(
            content=[
                {"type": "text", "text": effective_prompt},
                {"type": "image_url", "image_url": {"url": image_url}},
            ]
        )

        response = await model.ainvoke([message])
        description = response.content if isinstance(response.content, str) else str(response.content)
        log.info("Image analysis complete", chars=len(description))
        return description.strip()

    def describe_sync(self, source: str, prompt: str | None = None, *, allow_url: bool = False) -> str:
        """Synchronous wrapper — safe to call from a tool or non-async context.

        Runs the async describe() in a dedicated thread so an existing
        event loop in the calling thread is not affected.
        """
        with ThreadPoolExecutor(max_workers=1) as ex:
            future = ex.submit(asyncio.run, self.describe(source, prompt, allow_url=allow_url))
            return future.result()

    def _get_model(self):
        limits = self._limits()
        resolved = self._resolved(limits)
        if resolved is None and limits is not None and limits.stopped:
            raise RuntimeError(f"Reading pictures waits: its AI limit is used ({limits.words()}).")
        if resolved is None:
            raise RuntimeError(
                "Reading pictures is off: pick an AI profile for it (Preferences, llm.vision_profile) "
                "whose provider is set up."
            )
        from ..runtime.preferences_runtime import preferences_runtime_for
        from .ai_ask import backups

        prefs = preferences_runtime_for(self._workspace_path).current  # type: ignore[arg-type]
        key = backups.chain_key(prefs, resolved)
        if self._model is None or key != self._model_key:
            store, wid = self._workspace_credential_store()  # type: ignore[misc]  # _resolved checked it
            try:
                self._model = backups.for_job(
                    self._workspace_path,  # type: ignore[arg-type]
                    resolved,
                    "vision",
                    prefs=prefs,
                    what="reading pictures",
                    workspace_id=wid,
                    credential_store=store,
                )
            except ValueError as exc:
                raise RuntimeError(
                    f"Vision model {resolved.model_id!r} (AI profile {resolved.profile_id!r}) cannot be "
                    f"built for this workspace: {exc}"
                ) from exc
            self._model_key = key
        return self._model


def _resolve_image_url(source: str) -> str:
    """Return a URL or data URI suitable for the vision API."""
    if source.startswith("data:") or source.startswith("http"):
        return source
    return f"data:image/jpeg;base64,{source}"
