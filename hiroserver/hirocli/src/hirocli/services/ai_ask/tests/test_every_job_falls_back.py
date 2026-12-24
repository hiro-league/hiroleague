"""Every job of Hiro's on an AI profile falls back the same way: when its model fails, takes too long, or is at its
limit, the profile's fallback answers (fix list, "A fallback that works for every AI profile")."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from pydantic import BaseModel

from hiro_memory.replies import answered_by
from hirocli.domain.tests.test_preferences import _fixture_workspace, _key, _patch_catalog, _with_profiles
from hirocli.services.ai_ask import backups, gate
from hirocli.services.ai_ask import usage as usage_mod
from hirocli.services.ai_usage.store import UsageCall, record_strict

PROFILES = {
    "main": {"label": "Main", "model": "openai:gpt-test", "max_cost_day": 1.0, "fallback": "spare"},
    "spare": {"label": "Spare", "model": "openai:gpt-other", "max_cost_day": 5.0},
}
FIELDS = {
    "memory__retrieval__profile": "main",
    "graph__extraction_profile": "main",
    "llm__background_profile": "main",
    "llm__vision_profile": "main",
    "knowledge__answering__profile": "main",
    "knowledge__rewrite__profile": "main",
}


class Form(BaseModel):
    text: str = ""


class FakeModel:
    """A provider's model: ``how`` it goes wrong, else it answers with its profile's name."""

    def __init__(self, profile_id: str, how: dict[str, str], asked: list[str]) -> None:
        self.profile_id, self._how, self._asked = profile_id, how, asked

    def bind_tools(self, tools: Any, **kwargs: Any) -> "FakeModel":
        return self

    def with_structured_output(self, schema: Any, include_raw: bool = False, **kwargs: Any) -> Any:
        async def ainvoke(inputs: Any, config: Any = None, **kw: Any) -> dict[str, Any]:
            raw = await self.ainvoke(inputs)
            return {"raw": raw, "parsed": schema(text=raw.content), "parsing_error": None}

        return SimpleNamespace(ainvoke=ainvoke)

    async def ainvoke(self, inputs: Any, config: Any = None, **kwargs: Any) -> AIMessage:
        self._asked.append(self.profile_id)
        match self._how.get(self.profile_id):
            case "fails":
                raise ConnectionError("provider down")
            case "hangs":
                await asyncio.sleep(3600)
        return AIMessage(content=self.profile_id)


@pytest.fixture
def house(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    _fixture_workspace(tmp_path, monkeypatch)
    _patch_catalog(tmp_path, monkeypatch)
    _key(tmp_path)
    usage_mod.forget_meters()
    usage_mod._PASSED_OVER.clear()
    house = SimpleNamespace(path=tmp_path, how={}, asked=[], prefs=_with_profiles(PROFILES, **FIELDS))
    monkeypatch.setattr("hirocli.runtime.preferences_runtime.preferences_runtime_for",
                        lambda _wp: SimpleNamespace(current=house.prefs))
    monkeypatch.setattr(gate, "chat_model_for",
                        lambda _ws, r, _use, **_kw: FakeModel(r.profile_id, house.how, house.asked))
    return house


async def _memory_search(house: Any) -> str:
    from hirocli.services.memory.models import MemoryRetrievalModelCache

    model, model_id = MemoryRetrievalModelCache().get(house.prefs, house.path)
    reply = await model.bind_tools([]).ainvoke(["q"])
    return answered_by(reply, model_id)


async def _memory_graph(house: Any) -> str:
    from graphiti_core.llm_client.config import ModelSize
    from graphiti_core.prompts.models import Message
    from hiro_memory.graph.graphiti_adapters import GraphitiLLMClient

    from hirocli.services.ai_ask.structured import in_form
    from hirocli.services.knowledge import graph_factory

    source = graph_factory._limited_spec_source(house.path, None, None, {})
    used: list[str] = []
    client = GraphitiLLMClient(medium=source(ModelSize.medium), spec_source=source, structured_output=in_form,
                               model_builder=graph_factory._model_builder(house.path, None, None),
                               on_usage=lambda usage: used.append(usage.model_id))
    await client._generate_response([Message(role="user", content="q")], response_model=Form)
    return used[0]


async def _knowledge(house: Any, step: str) -> str:
    from hirocli.services.knowledge import graph_wiring

    config = graph_wiring.knowledge_graph_config(None, house.prefs, house.path)
    model = getattr(config, step)()
    built = model.build()
    reply = await (config.structured_output(built, Form) if step == "rewrite_model" else built).ainvoke(["q"])
    return answered_by(reply["raw"] if isinstance(reply, dict) else reply, model.model_id)


async def _knowledge_answer(house: Any) -> str:
    return await _knowledge(house, "answering_model")


async def _knowledge_rewrite(house: Any) -> str:
    return await _knowledge(house, "rewrite_model")


async def _picture(house: Any) -> str:
    from hirocli.services.vision_service import VisionService

    return PROFILES[await VisionService(house.path).describe("aGk=")]["model"]


JOBS = [_memory_search, _memory_graph, _knowledge_answer, _knowledge_rewrite, _picture]
Job = Callable[[Any], Awaitable[str]]


@pytest.fixture(autouse=True)
def _every_model_answers_in_form(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hirocli.services.knowledge.graph_wiring._supports_structured_output", lambda _id: True)


@pytest.mark.asyncio
@pytest.mark.parametrize("job", JOBS)
async def test_its_own_model_answers_when_it_can(house: Any, job: Job) -> None:
    assert await job(house) == "openai:gpt-test" and house.asked == ["main"]


@pytest.mark.asyncio
@pytest.mark.parametrize("job", JOBS)
async def test_a_model_that_fails_moves_to_the_fallback(house: Any, job: Job) -> None:
    house.how["main"] = "fails"
    assert await job(house) == "openai:gpt-other" and house.asked == ["main", "spare"]


@pytest.mark.asyncio
@pytest.mark.parametrize("job", JOBS)
async def test_a_model_too_slow_moves_to_the_fallback(house: Any, job: Job) -> None:
    house.how["main"] = "hangs"
    async with backups.within(4.0):
        assert await job(house) == "openai:gpt-other"
    assert house.asked == ["main", "spare"]


@pytest.mark.asyncio
@pytest.mark.parametrize("job", JOBS)
async def test_a_model_at_its_limit_leaves_the_job_to_the_fallback(house: Any, job: Job) -> None:
    record_strict(house.path, UsageCall(kind="question", source="hiro", use="memory", profile_id="main",
                                        provider="openai", model="gpt-test", billing="api", cost=1.5))
    usage_mod.forget_meters()
    assert await job(house) == "openai:gpt-other" and house.asked == ["spare"]


@pytest.mark.asyncio
@pytest.mark.parametrize("job", JOBS)
async def test_every_model_failing_fails_the_job(house: Any, job: Job) -> None:
    house.how.update(main="fails", spare="fails")
    with pytest.raises(ConnectionError):
        await job(house)


def test_a_kept_model_is_built_again_when_a_fallback_changes(house: Any) -> None:
    from hirocli.services.memory.models import MemoryRetrievalModelCache

    cache = MemoryRetrievalModelCache()
    first, _ = cache.get(house.prefs, house.path)
    assert cache.get(house.prefs, house.path)[0] is first
    house.prefs = _with_profiles({**PROFILES, "spare": {**PROFILES["spare"], "max_cost_day": 2.0}}, **FIELDS)
    again, _ = cache.get(house.prefs, house.path)
    assert again is not first and again.tries[1].profile.max_cost_day == 2.0


@pytest.mark.asyncio
async def test_a_fallback_that_cant_answer_in_a_form_is_left_out_of_the_rewrite(house: Any, monkeypatch) -> None:
    monkeypatch.setattr("hirocli.services.knowledge.graph_wiring._supports_structured_output",
                        lambda model_id: model_id == "openai:gpt-test")
    house.how["main"] = "fails"
    with pytest.raises(ConnectionError):
        await _knowledge_rewrite(house)
    assert house.asked == ["main"]
