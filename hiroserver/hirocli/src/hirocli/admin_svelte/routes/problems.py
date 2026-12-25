"""What is wrong with Hiro now: the bar above every admin page, the warning on the chat page, and the dashboard's Needs
attention card (``runtime/problems.py``)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from hirocli.admin.features.extensions.service import ExtensionService
from hirocli.admin_svelte.deps import WorkspaceIdDep
from hirocli.admin_svelte.result_payload import api_failure
from hirocli.runtime.problems import Problem, attention, critical, of_hiro

problems_router = APIRouter()
NOT_RUNNING = "The core isn't running, so what is wrong with it can't be read."


class Problems(BaseModel):
    problems: list[Problem]


@problems_router.get("/problems/critical", response_model=Problems)
async def critical_problems(request: Request) -> Any:
    if request.app.state.ctx is None:
        return api_failure(NOT_RUNNING, 503)
    return Problems(problems=await critical(request.app.state.ctx))


@problems_router.get("/problems/hiro", response_model=Problems)
async def hiro_problems(request: Request) -> Any:
    if request.app.state.ctx is None:
        return api_failure(NOT_RUNNING, 503)
    return Problems(problems=await of_hiro(request.app.state.ctx, with_critical=False))


@problems_router.get("/problems", response_model=Problems)
async def attention_problems(request: Request, workspace_id: WorkspaceIdDep) -> Any:
    if request.app.state.ctx is None:
        return api_failure(NOT_RUNNING, 503)
    listed = await run_in_threadpool(ExtensionService().list_extensions, workspace_id)
    if not listed.ok:
        return api_failure(listed.error or "The list of extensions couldn't be read.")
    person = request.state.admin_person
    return Problems(problems=await attention(request.app.state.ctx, listed.data or [], person.person_id))
