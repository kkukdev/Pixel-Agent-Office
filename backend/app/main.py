"""Pixel Agent Office FastAPI 애플리케이션 조립 진입점"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.modules.artifacts.artifacts_router import artifact_router
from app.modules.auth.github_auth import github_auth_router
from app.modules.reviews.github_webhook import github_webhook_router
from app.modules.office.office_router import office_router
from app.modules.previews.console_router import console_router
from app.modules.previews.manager_router import preview_manager_router
from app.core.operational_log import configure_api_logging, log_event
from app.modules.operations.operations_router import operations_router
from app.modules.projects.projects_router import (
    ReviewableRepositories,
    get_reviewable_repositories,
    projects_router,
)
from app.modules.providers.provider_settings_router import provider_settings_router
from app.modules.research.search_settings_router import search_settings_router
from app.modules.runtimes.runtime_router import runtime_router
from app.modules.scheduling.research_schedule_router import research_schedules_router
from app.modules.tasks.task_schemas import _extract_task_summary_fields
from app.modules.tasks.tasks_router import tasks_router
from app.modules.workspaces.workspace_router import workspace_router


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """FastAPI 서버 기동·종료 수명주기에서 운영 로거 초기화 및 기동 이벤트 기록"""
    configure_api_logging()
    log_event("api_started", service="api", status="ready")
    try:
        yield
    finally:
        log_event("api_stopped", service="api", status="stopped")


app = FastAPI(title="Pixel Agent Office API", lifespan=_lifespan)

app.include_router(office_router)
app.include_router(tasks_router)
app.include_router(research_schedules_router)
app.include_router(projects_router)
app.include_router(workspace_router)
app.include_router(artifact_router)
app.include_router(preview_manager_router)
app.include_router(console_router)
app.include_router(provider_settings_router)
app.include_router(search_settings_router)
app.include_router(runtime_router)
app.include_router(operations_router)
app.include_router(github_auth_router)
app.include_router(github_webhook_router)

__all__ = [
    "ReviewableRepositories",
    "_extract_task_summary_fields",
    "app",
    "get_reviewable_repositories",
]
