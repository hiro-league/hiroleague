"""No code makes an AI call outside the gate (the plan "Hiro Row 1 - Ground", phase 12).

Each way to reach a provider is listed with the modules allowed to use it. Every allowed module other than the gate
itself goes through it (it imports ``ai_ask.gate``) or is the ask runner's own provider, which the runner counts. A
new caller fails here, by name, until it goes through the gate.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]  # src/hirocli

# What reaches a provider, and the modules that may use it (paths under src/hirocli).
DOORS: dict[str, tuple[str, set[str]]] = {
    "a model from model_factory": (
        r"\b(create_chat_model|build_chat_model_from_tuning|create_embedding_model|create_reranker)\s*\(",
        {
            "domain/model_factory.py",  # where they are defined
            "services/ai_ask/gate.py",
            "services/ai_ask/providers.py",  # the ask runner's provider: runner.py counts each ask
            "services/knowledge/embedder.py",  # hands its build to GatedEmbedder
            "services/knowledge/reranker.py",  # hands its build to GatedReranker (resolve_reranker)
        },
    ),
    "Google's speech": (r"\bgemini_speech\.(speak|design)\s*\(", {"services/voice/providers.py", "tools/voice.py"}),
    "ElevenLabs' speech": (r"\belevenlabs_speech\.speak\s*\(", {"services/voice/providers.py"}),
    "a home server's speech": (r"\baudio_cpp_speech\.speak\s*\(", {"services/voice/providers.py"}),
    # A provider's own call skips the gate: only the engine, which asks it first, makes one
    "a voice provider": (r"\bPROVIDERS\[[^\]]+\]\.speak\s*\(|\bspeaker\.speak\s*\(", {"services/voice/engine.py"}),
    "a speech-to-text provider": (r"\bprovider\.transcribe\s*\(", {"services/stt/service.py"}),
    "the image service": (r"\bcreate_image_gen_service\s*\(", {"services/image_gen/__init__.py", "tools/image_gen.py"}),
    # Decision models: one client, which checks and counts each call through the gate itself
    "a decision model": (r"/v1/decisions|/v1/systemone|v1beta/decisions|/ai/run/@cf/cloudflare/", {"services/ai_ask/decisions.py"}),
}

# Allowed modules that don't import the gate, and why.
NOT_THE_GATE = {
    "domain/model_factory.py": "defines the builders",
    "services/ai_ask/providers.py": "the ask runner counts each ask (runner.py, count_async)",
    "services/voice/providers.py": "the registry over the clients; engine.py asks the gate before it speaks with one",
    "services/image_gen/__init__.py": "defines the image service's factory",
    "services/knowledge/reranker.py": "its callers pass a Payer; resolve_reranker wraps the client in GatedReranker",
}


def _sources() -> list[tuple[str, str]]:
    found = []
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT).as_posix()
        if "/tests/" in f"/{rel}" or path.name.startswith("test_") or path.name == "conftest.py":
            continue
        found.append((rel, path.read_text(encoding="utf-8")))
    return found


def test_only_the_listed_modules_reach_a_provider() -> None:
    outside: list[str] = []
    for rel, text in _sources():
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        for door, (pattern, allowed) in DOORS.items():
            if rel not in allowed and re.search(pattern, code):
                outside.append(f"{rel}: {door}")
    assert outside == [], "AI calls outside the gate (go through services/ai_ask/gate.py):\n" + "\n".join(outside)


def test_every_allowed_module_goes_through_the_gate() -> None:
    sources = dict(_sources())
    allowed = {rel for _pattern, mods in DOORS.values() for rel in mods} - {"services/ai_ask/gate.py"}
    missing = [
        rel
        for rel in sorted(allowed)
        if rel not in NOT_THE_GATE and not re.search(r"ai_ask\.gate\b|from \.gate import|from \.\.ai_ask\.gate", sources[rel])
    ]
    assert missing == [], f"Allowed callers that don't use the gate: {missing}"
