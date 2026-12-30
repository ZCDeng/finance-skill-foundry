"""Workspace-local periodic jobs, independent of browser requests."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import logging
import time

from foundry import analysis_jobs, import_channels
from foundry.notifications import settings
from foundry.task import TaskStore
from foundry.web.routes.integrations import _workspace

log = logging.getLogger(__name__)


def _scan(var, workspace):
    for token in settings(var)["tokens"]:
        if token["scope"] == "inbox" and not token["revoked"] and token["workspace"] == workspace:
            import_channels.scan(var, token)


def _expire(var, workspace):
    if not (var / "tasks").is_dir():
        return
    store = TaskStore(var)
    if store.db:
        # Select IDs only. Re-read each lease under the existing job lock before
        # settling it, so a renewal or a second replica always wins safely.
        for task_id, job_id in store.db.expired_jobs(time.time()):
            analysis_jobs.JobStore(store.get(task_id)).refresh(job_id)
    else:
        for task in store.list("all"):
            analysis_jobs.JobStore(task).reap()


def _each_workspace(state, action):
    spaces = {a["workspace"] for a in state.accounts.values()} if state.accounts else ({"default"} if state.local else set())
    for workspace in sorted(spaces):
        try:
            action(_workspace(state, workspace), workspace)
        except Exception as exc:
            # One unavailable workspace must not stop other tenants or the next pass.
            log.warning("工作空间维护未完成 %s %s %s", workspace, action.__name__, type(exc).__name__)


@asynccontextmanager
async def lifespan(app):
    async def periodic(action, interval):
        while True:
            await asyncio.sleep(interval)
            await asyncio.to_thread(_each_workspace, app.state, action)

    workers = [asyncio.create_task(periodic(_expire, analysis_jobs.RENEW_SECONDS)),
               asyncio.create_task(periodic(_scan, 30))]
    try:
        yield
    finally:
        for task in workers:
            task.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
