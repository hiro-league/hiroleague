"""The Install steps on the admin's Server tab (Onboarding phase 2): the core's install steps, each checked now on this running server,
done or not with what to do. The same tool as `hiro service steps` (tools/service.py, InstallStepsTool)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from hirocli.tools.service import InstallStepsTool

install_steps_router = APIRouter()


class InstallStep(BaseModel):
    """One step (install_steps.StepState): ``state`` is done, failed, not_run or skipped; ``fix`` only when failed."""

    id: str
    number: int
    title: str
    state: str
    detail: str
    fix: str


class InstallSteps(BaseModel):
    steps: list[InstallStep]


@install_steps_router.get("/install-steps", response_model=InstallSteps)
async def list_install_steps(request: Request) -> Any:
    """Every step now. Its checks ask the service manager and the network (a name may take seconds to answer), so they
    run in a thread."""
    result = await run_in_threadpool(InstallStepsTool(server=request.app.state.ctx).execute)
    return {"steps": [asdict(step) for step in result.steps]}
