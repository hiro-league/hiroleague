"""The core's conversation-memory factory (Phase 3: mem0 → Graphiti re-point)."""

from __future__ import annotations

import logging

from hiro_memory.conversation.graphiti_conversation import GraphitiConversationMemory


class _FakeGraph:
    """Stands in for the graph service; the factory only wraps it."""

    async def close(self) -> None:
        pass


def test_create_memory_service_none_when_memory_disabled(tmp_path) -> None:
    from hirocli.domain.preferences import MemoryPreferences, WorkspacePreferences
    from hirocli.services.memory import create_memory_service

    prefs = WorkspacePreferences(memory=MemoryPreferences(enabled=False))
    assert create_memory_service(tmp_path, prefs) is None


def _warnings(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "SVC.MEMORY" and r.levelno >= logging.WARNING]


def test_a_fresh_install_starts_with_memory_off_and_says_why(tmp_path, caplog) -> None:
    """As shipped: memory on, no AI key yet, so nothing can run it. Memory is off and says why in one line, at INFO:
    a fresh install's first start logs no problem of its own making.

    Fixed: the line was a warning, so every new install had a problem in its logs (a fresh Ubuntu, Nov 30)."""
    from hirocli.domain.preferences import WorkspacePreferences
    from hirocli.services.memory import create_memory_service

    prefs = WorkspacePreferences()
    assert prefs.memory.enabled is True  # memory is on from the first install
    with caplog.at_level(logging.INFO, logger="SVC.MEMORY"):
        assert create_memory_service(tmp_path, prefs) is None
    assert _warnings(caplog) == []
    (line,) = [r for r in caplog.records if r.name == "SVC.MEMORY" and "Memory is off" in r.getMessage()]
    assert line.levelno == logging.INFO
    assert "add an AI key" in line.getMessage()


def _with_a_chat_model_and_no_memory_model(tmp_path):
    """A workspace after its AI key: Hiro's chat profile and the background jobs' picked from it, no embedding profile
    picked."""
    from hirocli.domain.credential_store import CredentialStore
    from hirocli.domain.model_catalog import get_model_catalog
    from hirocli.domain.preferences import WorkspacePreferences
    from hirocli.domain.preferences.jobs import preset_profile, set_background_profiles

    chat_model = get_model_catalog().suggested_defaults("openai")["chat"]
    prefs = WorkspacePreferences()
    prefs.ai.profiles["hiro-chat"] = preset_profile("chat", chat_model)
    prefs.llm.chat_profile = "hiro-chat"
    set_background_profiles(prefs, chat_model)
    prefs = WorkspacePreferences.model_validate(prefs.model_dump())
    store = CredentialStore(tmp_path, "wid", _test_secrets={("hiroleague:wid:openai", "api_key"): "k"})
    store.set_api_key("openai", "not-a-real-key")
    return prefs, store


def test_a_chat_model_with_no_memory_model_starts_with_memory_off_and_says_why(tmp_path, caplog) -> None:
    """The server's start builds memory with no catch around it (``AgentManager.serve``). With a chat model and
    no embedding profile, building the graph raises: the factory leaves memory off and says why, so the agent
    starts and Hiro answers. On the code before the fix this raised ``ValueError`` out of the start."""
    from hirocli.domain.preferences import resolve_graphiti_extraction_model
    from hirocli.services.memory import create_memory_service

    prefs, store = _with_a_chat_model_and_no_memory_model(tmp_path)
    # The case is real: a model to extract with resolves, and no embedding profile is picked
    assert resolve_graphiti_extraction_model(prefs, tmp_path, credential_store=store) is not None
    assert prefs.memory.enabled is True and prefs.graph.embedder_profile is None

    with caplog.at_level(logging.INFO, logger="SVC.MEMORY"):
        assert create_memory_service(tmp_path, prefs, credential_store=store) is None
    (line,) = _warnings(caplog)
    assert line.levelno == logging.WARNING
    assert "Memory is off" in line.getMessage() and "no embedding profile is picked" in line.getMessage()


def test_building_the_graph_with_no_memory_model_still_fails_in_words(tmp_path) -> None:
    """The knowledge graph's own actions show a build's words to a person: the same case still raises a
    ``ValueError`` there, with words that say what to pick."""
    import pytest

    from hirocli.services.knowledge.graph_factory import NoGraphEmbedder, build_graph_service

    prefs, store = _with_a_chat_model_and_no_memory_model(tmp_path)
    with pytest.raises(ValueError, match="No embedding profile picked") as raised:
        build_graph_service(prefs, tmp_path, credential_store=store, require_backend=False)
    assert isinstance(raised.value, NoGraphEmbedder)


def test_create_memory_service_builds_graphiti_conversation(tmp_path, monkeypatch) -> None:
    """When enabled and the engine builds, the factory wraps the GraphitiMemoryService in a
    GraphitiConversationMemory, building even when graph RETRIEVAL is off
    (``require_backend=False``)."""
    from hirocli.domain.preferences import MemoryPreferences, WorkspacePreferences
    from hirocli.services.knowledge import graph_factory
    from hirocli.services.memory import create_memory_service

    captured: dict = {}

    def _fake_from_prefs(prefs, workspace_path, **kwargs):
        captured["require_backend"] = kwargs.get("require_backend")
        captured["on_usage"] = kwargs.get("on_usage", "unset")
        return _FakeGraph()

    monkeypatch.setattr(graph_factory, "build_graph_service", _fake_from_prefs)

    prefs = WorkspacePreferences(memory=MemoryPreferences(enabled=True))
    service = create_memory_service(tmp_path, prefs)

    assert isinstance(service, GraphitiConversationMemory)
    assert captured["require_backend"] is False  # builds even when graph retrieval is off
    # No on_usage override passed: the client falls back to graphiti's default
    # ``record_episode_llm_usage`` sink, which prices the write on the nested Graph-Runs
    # sub-rows (not a separate MemoryUsage on the parent memory_out row).
    assert captured["on_usage"] == "unset"

