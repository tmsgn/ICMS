"""FastAPI application factory for ICMS backend."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .core.auth_router import router as auth_router
from .core.config import settings
from .core.db import SessionLocal
from .core.imports import router as imports_router
from .modules.dorm.proctor_router import proctor_router as dorm_proctor_router
from .modules.dorm.router import router as dorm_router
from .modules.timetable.public_router import public_router as timetable_public_router
from .modules.timetable.repository import mark_running_jobs_failed
from .modules.timetable.router import router as timetable_router


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    try:
        with SessionLocal() as db:
            mark_running_jobs_failed(db)
            db.commit()
    except Exception:  # noqa: BLE001 — tables may not exist yet before first migration
        pass
    yield


def create_app() -> FastAPI:
    application = FastAPI(
        title="ICMS Backend",
        version="0.1.0",
        lifespan=_lifespan,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(auth_router)
    application.include_router(imports_router)
    application.include_router(timetable_router)
    application.include_router(timetable_public_router)
    application.include_router(dorm_router)
    application.include_router(dorm_proctor_router)

    @application.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return application


app = create_app()
