"""Proctor occupancy checks for the published cycle (spec §11)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import log_audit
from app.core.security import CurrentUser

from .allocator import natural_key
from .cycles import serialize_cycle
from .models import DormAllocation, DormBed, DormBlock, DormCycle, DormRoom, DormVerification
from .proctors import proctor_block_ids
from .schemas import DormStateError
from .service import _cycle_students, _Inventory, _latest_verifications, bed_status, published_cycle

NOTE_MAX = 500


class ProctorForbidden(PermissionError):
    """The bed or block is not one of this proctor's (HTTP 403)."""


def _occupants(db: Session, cycle: DormCycle) -> tuple[dict[int, dict[str, Any]], set[int]]:
    """bed_id -> student dict for the cycle's allocations."""
    people = {cs.id: {"cycle_student_id": cs.id, "student_id": st.student_id, "full_name": st.full_name,
                      "department": cs.department, "batch": cs.batch, "sex": cs.sex}
              for cs, st in _cycle_students(db, cycle)}
    by_bed = {a.bed_id: people[a.cycle_student_id]
              for a in db.scalars(select(DormAllocation).where(DormAllocation.cycle_id == cycle.id))}
    return by_bed, set(by_bed)


def _latest_dict(v: DormVerification | None) -> dict[str, Any] | None:
    if v is None:
        return None
    return {"result": v.result, "note": v.note, "verified_at": v.verified_at.isoformat() if v.verified_at else None}


def _bed_dict(inv: _Inventory, bed: DormBed, occupant: dict | None, latest: DormVerification | None) -> dict:
    return {"id": bed.id, "label": bed.label,
            "status": bed_status(inv.usable(bed), occupant is not None, latest.result if latest else None),
            "student": occupant, "latest": _latest_dict(latest)}


def _block_counts(inv: _Inventory, block: DormBlock, occupied: set[int],
                  latest: dict[int, DormVerification]) -> dict[str, int]:
    counts = {"assigned": 0, "verified": 0, "absent": 0, "discrepancy": 0, "unchecked": 0}
    for bed in inv.beds.values():
        if inv.block_of(bed).id != block.id:
            continue
        v = latest.get(bed.id)
        if bed.id in occupied:
            counts["assigned"] += 1
            if v is None:
                counts["unchecked"] += 1
        if v is not None:
            counts[{"present": "verified"}.get(v.result, v.result)] += 1
    return counts


def _sorted_blocks(inv: _Inventory, ids: set[int] | None = None) -> list[DormBlock]:
    blocks = [b for b in inv.blocks.values() if ids is None or b.id in ids]
    return sorted(blocks, key=lambda b: (b.sort_order, natural_key(b.code), b.id))


def proctor_blocks(db: Session, user: CurrentUser) -> dict[str, Any]:
    cycle = published_cycle(db)
    if cycle is None:
        return {"cycle": None, "blocks": []}
    inv = _Inventory(db)
    _by_bed, occupied = _occupants(db, cycle)
    latest = _latest_verifications(db, cycle)
    out = []
    for block in _sorted_blocks(inv, proctor_block_ids(db, user.id)):
        c = _block_counts(inv, block, occupied, latest)
        out.append({"id": block.id, "code": block.code, "name": block.name, "sex": block.sex,
                    "rooms_count": sum(1 for r in inv.rooms.values() if r.block_id == block.id),
                    "beds_assigned": c["assigned"], "verified": c["verified"], "absent": c["absent"],
                    "discrepancy": c["discrepancy"], "unchecked": c["unchecked"]})
    return {"cycle": serialize_cycle(db, cycle), "blocks": out}


def _require_own_block(db: Session, user: CurrentUser, block_id: int | None) -> None:
    if block_id is None or block_id not in proctor_block_ids(db, user.id):
        raise ProctorForbidden("This block is not assigned to you.")


def proctor_block_detail(db: Session, user: CurrentUser, block_id: int) -> dict[str, Any]:
    _require_own_block(db, user, block_id)
    cycle = published_cycle(db)
    inv = _Inventory(db)
    block = inv.blocks[block_id]
    by_bed, _ = _occupants(db, cycle) if cycle else ({}, set())
    latest = _latest_verifications(db, cycle) if cycle else {}
    rooms = []
    for room in sorted((r for r in inv.rooms.values() if r.block_id == block.id),
                       key=lambda r: (r.sort_order, natural_key(r.code), r.id)):
        beds = sorted((b for b in inv.beds.values() if b.room_id == room.id), key=lambda b: (natural_key(b.label), b.id))
        rooms.append({"id": room.id, "code": room.code, "floor": room.floor,
                      "beds": [_bed_dict(inv, b, by_bed.get(b.id), latest.get(b.id)) for b in beds]})
    return {"cycle": serialize_cycle(db, cycle) if cycle else None,
            "block": {"id": block.id, "code": block.code, "name": block.name, "sex": block.sex}, "rooms": rooms}


def record_verification(db: Session, user: CurrentUser, *, bed_id: int, result: str, note: str | None) -> dict:
    bed = db.get(DormBed, bed_id)
    room = db.get(DormRoom, bed.room_id) if bed else None
    _require_own_block(db, user, room.block_id if room else None)  # unknown bed -> 403, no id probing
    cycle = published_cycle(db)
    if cycle is None:
        raise DormStateError("No published allocation yet.")
    note = (note or "").strip() or None
    if note is not None and len(note) > NOTE_MAX:
        raise ValueError(f"Note is too long ({NOTE_MAX} characters at most).")
    by_bed, occupied = _occupants(db, cycle)
    if result in ("present", "absent") and bed.id not in occupied:
        raise DormStateError("No student is assigned to this bed; record a discrepancy instead.")
    v = DormVerification(cycle_id=cycle.id, bed_id=bed.id, result=result, note=note, verified_by=user.id)
    db.add(v)
    db.flush()
    log_audit(db, actor_id=user.id, action="dorm_verify", entity_type="dorm_bed", entity_id=bed.id,
              details={"cycle_id": cycle.id, "result": result, "has_note": note is not None})
    db.commit()
    db.refresh(v)
    return _bed_dict(_Inventory(db), bed, by_bed.get(bed.id), v)


def verification_progress(db: Session, cycle: DormCycle) -> list[dict[str, Any]]:
    inv = _Inventory(db)
    _by_bed, occupied = _occupants(db, cycle)
    latest = _latest_verifications(db, cycle)
    return [{"block_id": b.id, "code": b.code, "sex": b.sex, **_block_counts(inv, b, occupied, latest)}
            for b in _sorted_blocks(inv)]
