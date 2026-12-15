"""Pixel Agent Office FastAPI 애플리케이션 조립 진입점"""

from fastapi import FastAPI

from app.auth.github_auth import github_auth_router
from app.integrations.github_webhook import github_webhook_router
from app.office_router import office_router
from app.operations_router import operations_router
from app.projects.projects_router import (
    ReviewableRepositories,
    get_reviewable_repositories,
    projects_router,
)
from app.provider_settings_router import provider_settings_router
from app.tasks.research_schedule_router import research_schedules_router
from app.tasks.task_schemas import _extract_task_summary_fields
from app.tasks.tasks_router import tasks_router


app = FastAPI(title="Pixel Agent Office API")

app.include_router(office_router)
app.include_router(tasks_router)
app.include_router(research_schedules_router)
app.include_router(projects_router)
app.include_router(provider_settings_router)
app.include_router(operations_router)
app.include_router(github_auth_router)
app.include_router(github_webhook_router)

__all__ = [
    "ReviewableRepositories",
    "_extract_task_summary_fields",
    "app",
    "get_reviewable_repositories",
]
