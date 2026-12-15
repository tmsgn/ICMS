"""Shared fixtures for core tests (isolated SQLite DB + in-process ASGI client)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base, build_engine, get_db
import app.core.models  # noqa: F401
from app.main import create_app


class SyncASGIClient:
    """Synchronous wrapper around httpx.AsyncClient + ASGITransport (Windows-safe)."""

    __test__ = False

    def __init__(self, app, base_url: str = "http://testserver") -> None:
        self._app = app
        self._base_url = base_url

    def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        async def _call() -> httpx.Response:
            transport = httpx.ASGITransport(app=self._app)
            async with httpx.AsyncClient(
                transport=transport, base_url=self._base_url
            ) as client:
                return await client.request(method, url, **kwargs)

        return asyncio.run(_call())

    def get(self, url: str, **kwargs) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs) -> httpx.Response:
        return self.request("POST", url, **kwargs)


@pytest.fixture
def sqlite_db(tmp_path: Path):
    db_file = tmp_path / "core_test.db"
    eng = build_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=eng)
    LocalSession = sessionmaker(
        bind=eng, autocommit=False, autoflush=False, expire_on_commit=False
    )
    session = LocalSession()
    try:
        yield session, LocalSession, eng
    finally:
        session.close()
        eng.dispose()


@pytest.fixture
def test_app(sqlite_db):
    _session, LocalSession, _eng = sqlite_db
    application = create_app()

    def _override_get_db():
        db: Session = LocalSession()
        try:
            yield db
        finally:
            db.close()

    application.dependency_overrides[get_db] = _override_get_db
    return application, SyncASGIClient(application)
