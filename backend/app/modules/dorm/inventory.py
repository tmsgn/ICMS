"""Blocks, rooms and beds: listing and availability changes."""

from __future__ import annotations

from typing import Any, Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_audit

from .allocator import natural_key
from .models import DormAllocation, DormBed, DormBlock, DormCycle, DormProctorBlock, DormRoom
from .schemas import DormNotFound, DormStateError

LOCKED_STATUSES = ("approved", "published")


def allocated_bed_ids(db: Session, *, statuses: Iterable[str] | None = None,
                      exclude: Iterable[str] = ()) -> set[int]:
    q = select(DormAllocation.bed_id).join(DormCycle, DormCycle.id == DormAllocation.cycle_id)
    if statuses is not None:
        q = q.where(DormCycle.status.in_(tuple(statuses)))
    exclude = tuple(exclude)
    if exclude:
        q = q.where(DormCycle.status.not_in(exclude))
    return set(db.scalars(q))


def active_allocation_bed_ids(db: Session) -> set[int]:
    """Beds allocated in any cycle that is not closed."""
    return allocated_bed_ids(db, exclude=("closed",))


def history_bed_ids(db: Session) -> set[int]:
    """Beds referenced by any allocation (any cycle) or verification: they can't be deleted."""
    from .models import DormVerification

    return set(db.scalars(select(DormAllocation.bed_id))) | set(db.scalars(select(DormVerification.bed_id)))


def list_blocks(db: Session) -> list[dict[str, Any]]:
    blocks = list(db.scalars(select(DormBlock)))
    blocks.sort(key=lambda b: (b.sort_order, natural_key(b.code), b.id))
    rooms = list(db.scalars(select(DormRoom)))
    beds = list(db.scalars(select(DormBed)))
    proctors = dict(db.execute(
        select(DormProctorBlock.block_id, func.count()).group_by(DormProctorBlock.block_id)).all())

    beds_by_room: dict[int, list[DormBed]] = {}
    for bed in beds:
        beds_by_room.setdefault(bed.room_id, []).append(bed)
    rooms_by_block: dict[int, list[DormRoom]] = {}
    for room in rooms:
        rooms_by_block.setdefault(room.block_id, []).append(room)

    out = []
    for block in blocks:
        block_rooms = sorted(rooms_by_block.get(block.id, []),
                             key=lambda r: (r.sort_order, natural_key(r.code), r.id))
        total = usable = 0
        room_dicts = []
        for room in block_rooms:
            room_beds = sorted(beds_by_room.get(room.id, []), key=lambda b: (natural_key(b.label), b.id))
            total += len(room_beds)
            usable += sum(1 for b in room_beds if b.is_available and room.is_available and block.is_active)
            room_dicts.append({
                "id": room.id, "code": room.code, "floor": room.floor, "capacity": room.capacity,
                "is_available": room.is_available,
                "beds": [{"id": b.id, "label": b.label, "is_available": b.is_available} for b in room_beds],
            })
        out.append({
            "id": block.id, "code": block.code, "name": block.name, "sex": block.sex,
            "is_active": block.is_active, "sort_order": block.sort_order, "rooms": room_dicts,
            "beds_total": total, "beds_usable": usable, "proctor_count": int(proctors.get(block.id, 0)),
        })
    return out


def set_room_available(db: Session, room_id: int, available: bool, actor_id: int) -> DormRoom:
    room = db.get(DormRoom, room_id)
    if room is None:
        raise DormNotFound(f"Room {room_id} not found.")
    if not available:
        bed_ids = set(db.scalars(select(DormBed.id).where(DormBed.room_id == room.id)))
        if bed_ids & allocated_bed_ids(db, statuses=LOCKED_STATUSES):
            raise DormStateError(
                f"Room {room.code} has students in an approved or published allocation; "
                "reopen the cycle or move them first.")
    room.is_available = available
    log_audit(db, actor_id=actor_id, action="dorm_room_availability", entity_type="dorm_room",
              entity_id=room.id, details={"code": room.code, "is_available": available})
    db.commit()
    db.refresh(room)
    return room


def set_bed_available(db: Session, bed_id: int, available: bool, actor_id: int) -> DormBed:
    bed = db.get(DormBed, bed_id)
    if bed is None:
        raise DormNotFound(f"Bed {bed_id} not found.")
    if not available and bed.id in allocated_bed_ids(db, statuses=LOCKED_STATUSES):
        raise DormStateError(
            f"Bed {bed.label} has a student in an approved or published allocation; "
            "reopen the cycle or move the student first.")
    bed.is_available = available
    log_audit(db, actor_id=actor_id, action="dorm_bed_availability", entity_type="dorm_bed",
              entity_id=bed.id, details={"room_id": bed.room_id, "label": bed.label, "is_available": available})
    db.commit()
    db.refresh(bed)
    return bed
