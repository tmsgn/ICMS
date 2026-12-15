"""Step 4 contract check: verify every core interface the timetable module requires."""

from __future__ import annotations

import inspect

from sqlalchemy.orm import DeclarativeBase

from app.core.audit import log_audit
from app.core.config import settings
from app.core.db import Base, SessionLocal, get_db
from app.core.imports import (
    ImportBatch,
    Importer,
    ImportIssue,
    cancel_preview,
    confirm_preview,
    create_preview,
    get_importer,
    register_importer,
)
from app.core.roles import require_roles
from app.core.security import CurrentUser


def test_timetable_module_core_interface_contract() -> None:
    # 1. DB interfaces
    assert issubclass(Base, DeclarativeBase)
    assert callable(SessionLocal)
    assert inspect.isgeneratorfunction(get_db)

    # 2. Config
    assert hasattr(settings, "DATABASE_URL")
    assert hasattr(settings, "SOLVER_TIME_LIMIT_SECONDS")
    assert hasattr(settings, "JWT_SECRET")

    # 3. Security & roles
    user = CurrentUser(id=1, role="timetable_officer", username="tt")
    assert (user.id, user.role, user.username) == (1, "timetable_officer", "tt")
    dep = require_roles("timetable_officer", "admin")
    assert callable(dep)

    # 4. Audit
    sig = inspect.signature(log_audit)
    for param in ("db", "actor_id", "action", "entity_type", "entity_id", "details"):
        assert param in sig.parameters

    # 5. Imports registration API
    assert ImportBatch.__tablename__ == "import_batches"
    assert callable(register_importer)
    assert callable(get_importer)
    assert callable(create_preview)
    assert callable(confirm_preview)
    assert callable(cancel_preview)
    assert Importer is not None
    assert ImportIssue(row=1, column="c", message="m").as_dict()["row"] == 1
