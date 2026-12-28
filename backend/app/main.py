from fastapi import FastAPI

from app.core.config import get_settings
from app.routers.auth import router as auth_router
from app.routers.health import router as health_router
from app.routers.jobs import router as jobs_router
from app.routers.services import router as services_router
from app.routers.workers import router as workers_router


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(title=settings.app_name)
    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(services_router)
    application.include_router(workers_router)
    application.include_router(jobs_router)
    return application


app = create_app()
