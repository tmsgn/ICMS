"""Allocation cycles: create, read, settings and the status guard."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import log_audit

from .models import EDITABLE_STATUSES, DormAllocation, DormCycle, DormCycleStudent
from .schemas import DormNotFound, DormStateError

_LIMITS = {"name": 120, "academic_year": 16, "semester": 16}


class CycleSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch_order: list[str] = []
    department_order: list[str] = []
    fresh_block_per_batch: bool = True
    allow_batch_overflow: bool = True

    @field_validator("batch_order", "department_order")
    @classmethod
    def _clean(cls, values: list[str]) -> list[str]:
        cleaned = (" ".join(str(v).split()) for v in values)
        return list(dict.fromkeys(v for v in cleaned if v))


def clean_cycle_fields(name: str, academic_year: str, semester: str) -> dict[str, str]:
    out = {}
    for field, value in (("name", name), ("academic_year", academic_year), ("semester", semester)):
        text = " ".join((value or "").split())
        if not text:
            raise ValueError(f"{field.replace('_', ' ').capitalize()} is required.")
        if len(text) > _LIMITS[field]:
            raise ValueError(f"{field.replace('_', ' ').capitalize()} is too long ({_LIMITS[field]} characters at most).")
        out[field] = text
    return out


def create_cycle(db: Session, *, name: str, academic_year: str, semester: str, actor_id: int) -> DormCycle:
    fields = clean_cycle_fields(name, academic_year, semester)
    if db.scalar(select(DormCycle.id).where(func.lower(DormCycle.name) == fields["name"].lower())) is not None:
        raise DormStateError(f"A cycle named '{fields['name']}' already exists.")
    cycle = DormCycle(**fields, created_by=actor_id)
    db.add(cycle)
    try:
        db.flush()
    except IntegrityError as exc:  # same name created by someone else a moment ago
        db.rollback()
        raise DormStateError(f"A cycle named '{fields['name']}' already exists.") from exc
    log_audit(db, actor_id=actor_id, action="dorm_cycle_create", entity_type="dorm_cycle",
              entity_id=cycle.id, details={"name": cycle.name})
    db.commit()
    db.refresh(cycle)
    return cycle


def get_cycle(db: Session, cycle_id: int) -> DormCycle:
    cycle = db.get(DormCycle, cycle_id)
    if cycle is None:
        raise DormNotFound(f"Cycle {cycle_id} not found.")
    return cycle


def require_status(cycle: DormCycle, *allowed: str) -> None:
    if cycle.status not in allowed:
        raise DormStateError(f"This cycle is {cycle.status}; this needs it to be {' or '.join(allowed)}.")


def update_settings(db: Session, cycle: DormCycle, changes: dict[str, Any], *, actor_id: int) -> DormCycle:
    """Merge ``changes`` (already validated fields of CycleSettings) into the cycle's settings."""
    require_status(cycle, *EDITABLE_STATUSES)
    merged = CycleSettings(**{**(cycle.settings or {}), **changes}).model_dump()
    cycle.settings = merged
    log_audit(db, actor_id=actor_id, action="dorm_cycle_settings", entity_type="dorm_cycle",
              entity_id=cycle.id, details={"settings": merged})
    db.commit()
    db.refresh(cycle)
    return cycle


def serialize_cycle(db: Session, cycle: DormCycle) -> dict[str, Any]:
    counts = dict(db.execute(select(DormCycleStudent.status, func.count())
                             .where(DormCycleStudent.cycle_id == cycle.id)
                             .group_by(DormCycleStudent.status)).all())
    placed = db.scalar(select(func.count()).select_from(DormAllocation)
                       .where(DormAllocation.cycle_id == cycle.id)) or 0
    last = cycle.last_run
    return {
        "id": cycle.id, "name": cycle.name, "academic_year": cycle.academic_year, "semester": cycle.semester,
        "status": cycle.status, "settings": dict(cycle.settings or {}),
        "student_count": sum(counts.values()), "regular_count": counts.get("regular", 0),
        "excluded_count": counts.get("excluded", 0), "placed_count": placed,
        "last_run_at": (last or {}).get("ran_at"),
        "settings_changed_since_run": bool(last) and last.get("settings") != dict(cycle.settings or {}),
        "approved_at": cycle.approved_at.isoformat() if cycle.approved_at else None,
        "published_at": cycle.published_at.isoformat() if cycle.published_at else None,
        "created_at": cycle.created_at.isoformat() if cycle.created_at else None,
    }


def list_cycles(db: Session) -> list[dict[str, Any]]:
    return [serialize_cycle(db, c) for c in db.scalars(select(DormCycle).order_by(DormCycle.id.desc()))]
