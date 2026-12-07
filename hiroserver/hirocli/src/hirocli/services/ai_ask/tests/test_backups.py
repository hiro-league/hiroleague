"""A job's model and its profile's backups inside one time budget (Ground B, "Hiro's turn and memory")."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from hirocli.services.ai_ask import backups
from hirocli.services.ai_ask.backups import ANSWERED_BY, BackupsPassedOver, Try, WithBackups, share_of
from hirocli.services.ai_ask.gate import GateLimitReached


class Hangs:
    """A model whose provider never answers."""

    def __init__(self) -> None:
        self.calls = 0

    async def ainvoke(self, inputs: Any, config: Any = None, **kwargs: Any) -> Any:
        self.calls += 1
        await asyncio.sleep(3600)


class Fails:
    def __init__(self) -> None:
        self.calls = 0

    async def ainvoke(self, inputs: Any, config: Any = None, **kwargs: Any) -> Any:
        self.calls += 1
        raise ConnectionError("provider down")


class Answers:
    def __init__(self, text: str) -> None:
        self.text = text
        self.calls = 0
        self.left_when_called: float | None = None

    async def ainvoke(self, inputs: Any, config: Any = None, **kwargs: Any) -> Any:
        self.calls += 1
        self.left_when_called = backups.seconds_left()
        return AIMessage(content=self.text)


def _try(name: str, model: Any) -> Try:
    return Try(profile_id=name, label=name.title(), model_id=f"fake:{name}", kind="api", profile=object(), model=model)


def test_a_trys_share_splits_what_is_left_between_it_and_the_tries_after_it() -> None:
    assert share_of(90.0, 2) == 30.0
    assert share_of(90.0, 0) is None  # the last try: the clock itself ends it
    assert share_of(None, 2) is None  # no clock


@pytest.mark.asyncio
async def test_a_first_model_that_hangs_moves_to_the_backup_inside_the_clock(caplog) -> None:
    caplog.set_level(logging.INFO, logger="AI.BACKUPS")
    first, backup = Hangs(), Answers("from the backup")
    model = WithBackups([_try("main", first), _try("spare", backup)])
    started = asyncio.get_running_loop().time()
    async with backups.within(1.0):
        reply = await model.ainvoke(["hi"])
    took = asyncio.get_running_loop().time() - started
    assert reply.content == "from the backup"
    assert reply.response_metadata[ANSWERED_BY] == "fake:spare"
    assert 0.4 < took < 1.0  # the first try waited its share (half), the backup answered before the clock
    assert any("Main took past its share" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)
    assert any("answered by the backup Spare" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_a_first_model_that_fails_at_once_leaves_the_backup_the_rest_of_the_clock() -> None:
    first, backup = Fails(), Answers("ok")
    model = WithBackups([_try("main", first), _try("spare", backup)])
    async with backups.within(1.0):
        await model.ainvoke(["hi"])
    assert first.calls == 1 and backup.left_when_called is not None and backup.left_when_called > 0.9


@pytest.mark.asyncio
async def test_every_model_failing_raises_the_last_error_with_no_wait() -> None:
    model = WithBackups([_try("main", Fails()), _try("spare", Fails())])
    started = asyncio.get_running_loop().time()
    with pytest.raises(ConnectionError):
        async with backups.within(30.0):
            await model.ainvoke(["hi"])
    assert asyncio.get_running_loop().time() - started < 1.0


@pytest.mark.asyncio
async def test_the_last_try_is_ended_by_the_clock_itself() -> None:
    model = WithBackups([_try("main", Hangs()), _try("spare", Hangs())])
    with pytest.raises(TimeoutError):
        async with backups.within(0.3):
            await model.ainvoke(["hi"])


@pytest.mark.asyncio
async def test_a_backup_at_its_ai_limit_is_passed_over() -> None:
    third = Answers("third")
    second = Answers("second")
    model = WithBackups([_try("main", Fails()), _try("spare", second), _try("last", third)],
                        limited=lambda t: "its $1 for today is used" if t.profile_id == "spare" else None)
    reply = await model.ainvoke(["hi"])
    assert reply.content == "third" and second.calls == 0


@pytest.mark.asyncio
async def test_every_backup_at_its_limit_after_a_failure_says_so() -> None:
    model = WithBackups([_try("main", Fails()), _try("spare", Answers("never"))],
                        limited=lambda t: "at its limit" if t.profile_id == "spare" else None)
    with pytest.raises(BackupsPassedOver) as raised:
        await model.ainvoke(["hi"])
    assert isinstance(raised.value.__cause__, ConnectionError)


@pytest.mark.asyncio
async def test_a_first_model_at_its_limit_since_an_earlier_round_moves_to_the_backup_unasked() -> None:
    main, spare = Answers("main"), Answers("spare")
    model = WithBackups([_try("main", main), _try("spare", spare)],
                        limited=lambda t: "its $1 for today is used" if t.profile_id == "main" else None)
    assert (await model.ainvoke(["hi"])).content == "spare" and main.calls == 0


@pytest.mark.asyncio
async def test_every_model_at_its_limit_is_a_refusal_that_names_them() -> None:
    main = Answers("never")
    model = WithBackups([_try("main", main), _try("spare", Answers("never"))], limited=lambda t: "its $1 is used")
    with pytest.raises(GateLimitReached) as raised:
        await model.ainvoke(["hi"])
    assert raised.value.why == "Main: its $1 is used; Spare: its $1 is used" and main.calls == 0


@pytest.mark.asyncio
async def test_with_no_clock_a_failure_still_moves_to_the_backup() -> None:
    model = WithBackups([_try("main", Fails()), _try("spare", Answers("ok"))])
    assert (await model.ainvoke(["hi"])).content == "ok"


def test_binding_tools_binds_every_try() -> None:
    class Binds:
        def __init__(self) -> None:
            self.bound: Any = None

        def bind_tools(self, tools: Any, **kwargs: Any) -> str:
            self.bound = tools
            return "bound"

    a, b = Binds(), Binds()
    bound = WithBackups([_try("main", a), _try("spare", b)]).bind_tools(["t"])
    assert [t.model for t in bound.tries] == ["bound", "bound"] and a.bound == b.bound == ["t"]
