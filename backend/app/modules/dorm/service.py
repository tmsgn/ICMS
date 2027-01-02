"""Allocation runs, the review view, manual changes and the cycle lifecycle."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.audit import log_audit
from app.core.students import Student

from .allocator import AllocationSettings, BedIn, StudentIn, allocate, natural_key
from .checks import PlacedRow, check_hard_rules, compute_warnings
from .cycles import get_cycle, require_status, serialize_cycle  # noqa: F401  (get_cycle re-exported)
from .models import (
    EDITABLE_STATUSES,
    DormAllocation,
    DormBed,
    DormBlock,
    DormCycle,
    DormCycleStudent,
    DormRoom,
    DormVerification,
)
from .schemas import DormNotFound, DormStateError

NOT_RUN_REASON = "Not allocated yet"
ADMIN_REASON = "Unassigned by administrator"
_SEX_WORD = {"M": "male", "F": "female"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _audit(db: Session, action: str, cycle: DormCycle, actor_id: int, **details: Any) -> None:
    log_audit(db, actor_id=actor_id, action=action, entity_type="dorm_cycle", entity_id=cycle.id,
              details={"name": cycle.name, **details})


# ------------------------------------------------------------------ inventory snapshot


class _Inventory:
    def __init__(self, db: Session) -> None:
        self.blocks = {b.id: b for b in db.scalars(select(DormBlock))}
        self.rooms = {r.id: r for r in db.scalars(select(DormRoom))}
        self.beds = {b.id: b for b in db.scalars(select(DormBed))}
        self.room_usable: dict[int, int] = {}
        for bed in self.beds.values():
            if self.usable(bed):
                self.room_usable[bed.room_id] = self.room_usable.get(bed.room_id, 0) + 1

    def room_of(self, bed: DormBed) -> DormRoom:
        return self.rooms[bed.room_id]

    def block_of(self, bed: DormBed) -> DormBlock:
        return self.blocks[self.rooms[bed.room_id].block_id]

    def usable(self, bed: DormBed) -> bool:
        room = self.rooms[bed.room_id]
        return bed.is_available and room.is_available and self.blocks[room.block_id].is_active

    def label(self, room: DormRoom) -> str:
        return f"{self.blocks[room.block_id].code}-{room.code}"


def _settings(cycle: DormCycle) -> AllocationSettings:
    s = dict(cycle.settings or {})
    return AllocationSettings(batch_order=tuple(s.get("batch_order", ())),
                              department_order=tuple(s.get("department_order", ())),
                              fresh_block_per_batch=bool(s.get("fresh_block_per_batch", True)),
                              allow_batch_overflow=bool(s.get("allow_batch_overflow", True)))


def _cycle_students(db: Session, cycle: DormCycle) -> list[tuple[DormCycleStudent, Student]]:
    return list(db.execute(select(DormCycleStudent, Student)
                           .join(Student, Student.id == DormCycleStudent.student_pk)
                           .where(DormCycleStudent.cycle_id == cycle.id)).all())


def load_allocator_inputs(db: Session, cycle: DormCycle) -> tuple[list[StudentIn], list[BedIn]]:
    """Regular students of the cycle, and usable beds only."""
    students = [StudentIn(cycle_student_id=cs.id, student_id=st.student_id, sex=cs.sex,
                          batch=cs.batch, department=cs.department)
                for cs, st in _cycle_students(db, cycle) if cs.status == "regular"]
    inv = _Inventory(db)
    beds = []
    for bed in inv.beds.values():
        if not inv.usable(bed):
            continue
        room, block = inv.room_of(bed), inv.block_of(bed)
        beds.append(BedIn(bed_id=bed.id, room_id=room.id, block_id=block.id, block_code=block.code,
                          block_sex=block.sex, block_order=block.sort_order, room_code=room.code,
                          room_order=room.sort_order, bed_label=bed.label))
    return students, beds


def run_generation(db: Session, cycle: DormCycle, *, actor_id: int) -> dict[str, Any]:
    require_status(cycle, *EDITABLE_STATUSES)
    students, beds = load_allocator_inputs(db, cycle)
    result = allocate(students, beds, _settings(cycle))
    db.execute(delete(DormAllocation).where(DormAllocation.cycle_id == cycle.id))
    db.flush()
    db.add_all(DormAllocation(cycle_id=cycle.id, cycle_student_id=p.cycle_student_id,
                              bed_id=p.bed_id, basis=p.basis) for p in result.placements)
    summary = dict(result.summary)
    cycle.last_run = {**summary, "unplaced_count": summary["unplaced"], "unplaced": {str(u.cycle_student_id): u.reason for u in result.unplaced},
                      "ran_at": _now().isoformat(), "settings": dict(cycle.settings or {})}
    cycle.status = "generated"
    _audit(db, "dorm_allocate", cycle, actor_id, total_students=summary["total_students"],
           placed=summary["placed"], unplaced=summary["unplaced"])
    db.commit()
    db.refresh(cycle)
    return {**serialize_cycle(db, cycle), "summary": summary}


# ------------------------------------------------------------------ review


def bed_status(bed_usable: bool, allocated: bool, latest_result: str | None) -> str:
    if not bed_usable:
        return "unavailable"
    if not allocated:
        return "vacant"
    return "verified" if latest_result == "present" else "assigned"


def _latest_verifications(db: Session, cycle: DormCycle) -> dict[int, DormVerification]:
    latest: dict[int, DormVerification] = {}
    for v in db.scalars(select(DormVerification).where(DormVerification.cycle_id == cycle.id)
                        .order_by(DormVerification.id)):  # append-only: the highest id is the latest
        latest[v.bed_id] = v
    return latest


def placed_rows(db: Session, cycle: DormCycle, inv: _Inventory | None = None
                ) -> tuple[list[PlacedRow], dict[int, str]]:
    inv = inv or _Inventory(db)
    rows = []
    for alloc, cs in db.execute(select(DormAllocation, DormCycleStudent)
                                .join(DormCycleStudent, DormCycleStudent.id == DormAllocation.cycle_student_id)
                                .where(DormAllocation.cycle_id == cycle.id)).all():
        bed = inv.beds[alloc.bed_id]
        room, block = inv.room_of(bed), inv.block_of(bed)
        rows.append(PlacedRow(cycle_student_id=cs.id, student_sex=cs.sex, batch=cs.batch,
                              department=cs.department, bed_id=bed.id, room_id=room.id, block_sex=block.sex,
                              bed_usable=inv.usable(bed), room_usable_beds=inv.room_usable.get(room.id, 0),
                              block_id=block.id))
    return rows, {r.id: inv.label(r) for r in inv.rooms.values()}


def build_allocation_view(db: Session, cycle: DormCycle) -> dict[str, Any]:
    inv = _Inventory(db)
    rows, labels = placed_rows(db, cycle, inv)
    everyone = _cycle_students(db, cycle)
    by_cs = {cs.id: (cs, st) for cs, st in everyone}
    allocs = {a.bed_id: a for a in db.scalars(select(DormAllocation).where(DormAllocation.cycle_id == cycle.id))}
    placed_ids = {a.cycle_student_id for a in allocs.values()}
    excluded = sum(1 for cs, _ in everyone if cs.status == "excluded")
    unplaced = sum(1 for cs, _ in everyone if cs.status == "regular" and cs.id not in placed_ids)
    violations = check_hard_rules(rows, labels=labels)
    warnings = compute_warnings(rows, unplaced, excluded, labels=labels,
                                block_labels={b.id: b.code for b in inv.blocks.values()})
    latest = _latest_verifications(db, cycle)

    rooms_by_block: dict[int, list[DormRoom]] = {}
    for room in inv.rooms.values():
        rooms_by_block.setdefault(room.block_id, []).append(room)
    beds_by_room: dict[int, list[DormBed]] = {}
    for bed in inv.beds.values():
        beds_by_room.setdefault(bed.room_id, []).append(bed)

    blocks = []
    for block in sorted(inv.blocks.values(), key=lambda b: (b.sort_order, natural_key(b.code), b.id)):
        room_out = []
        for room in sorted(rooms_by_block.get(block.id, []), key=lambda r: (r.sort_order, natural_key(r.code), r.id)):
            bed_out, depts, batches, bases = [], {}, [], []
            for bed in sorted(beds_by_room.get(room.id, []), key=lambda b: (natural_key(b.label), b.id)):
                alloc = allocs.get(bed.id)
                student = None
                if alloc is not None:
                    cs, st = by_cs[alloc.cycle_student_id]
                    student = {"cycle_student_id": cs.id, "student_id": st.student_id,
                               "full_name": st.full_name, "sex": cs.sex,
                               "department": cs.department, "batch": cs.batch}
                    depts.setdefault(cs.department.casefold(), cs.department)
                    if cs.batch not in batches:
                        batches.append(cs.batch)
                    if alloc.basis not in bases:
                        bases.append(alloc.basis)
                v = latest.get(bed.id)
                bed_out.append({
                    "id": bed.id, "label": bed.label,
                    "status": bed_status(inv.usable(bed), alloc is not None, v.result if v else None),
                    "basis": alloc.basis if alloc else None, "student": student,
                    "verification": ({"result": v.result, "note": v.note,
                                      "verified_at": v.verified_at.isoformat() if v.verified_at else None}
                                     if v else None),
                })
            room_out.append({"id": room.id, "code": room.code, "floor": room.floor, "capacity": room.capacity,
                             "is_available": room.is_available, "usable_beds": inv.room_usable.get(room.id, 0),
                             "assigned": sum(1 for b in bed_out if b["student"]),
                             "departments": sorted(depts.values(), key=str.casefold),
                             "batches": sorted(batches, key=natural_key), "basis_set": sorted(bases),
                             "beds": bed_out})
        blocks.append({"id": block.id, "code": block.code, "name": block.name, "sex": block.sex,
                       "is_active": block.is_active, "rooms": room_out})
    return {
        "cycle": serialize_cycle(db, cycle),
        "summary": {"students": len(everyone), "placed": len(placed_ids), "unplaced": unplaced,
                    "violations": len(violations), "warnings": len(warnings)},
        "violations": [asdict(v) for v in violations],
        "warnings": [asdict(w) for w in warnings],
        "blocks": blocks,
    }


def list_unplaced(db: Session, cycle: DormCycle) -> list[dict[str, Any]]:
    placed = set(db.scalars(select(DormAllocation.cycle_student_id).where(DormAllocation.cycle_id == cycle.id)))
    reasons = (cycle.last_run or {}).get("unplaced", {}) if cycle.last_run else None
    out = []
    for cs, st in sorted(_cycle_students(db, cycle), key=lambda p: natural_key(p[1].student_id)):
        if cs.status != "regular" or cs.id in placed:
            continue
        reason = NOT_RUN_REASON if reasons is None else reasons.get(str(cs.id), ADMIN_REASON)
        out.append({"cycle_student_id": cs.id, "student_id": st.student_id, "full_name": st.full_name,
                    "sex": cs.sex, "batch": cs.batch, "department": cs.department, "reason": reason})
    return out


# ------------------------------------------------------------------ manual changes


def _student(db: Session, cycle: DormCycle, cycle_student_id: int) -> tuple[DormCycleStudent, Student]:
    cs = db.get(DormCycleStudent, cycle_student_id)
    if cs is None or cs.cycle_id != cycle.id:
        raise DormNotFound(f"Student {cycle_student_id} is not in this cycle.")
    return cs, db.get(Student, cs.student_pk)


def _allocation(db: Session, cycle: DormCycle, cs: DormCycleStudent) -> DormAllocation | None:
    return db.scalar(select(DormAllocation).where(DormAllocation.cycle_id == cycle.id,
                                                  DormAllocation.cycle_student_id == cs.id))


def _check_bed_for(db: Session, inv: _Inventory, cycle: DormCycle, cs: DormCycleStudent, st: Student,
                   bed_id: int, *, ignore: set[int] = frozenset()) -> DormBed:
    bed = inv.beds.get(bed_id)
    if bed is None:
        raise DormNotFound(f"Bed {bed_id} not found.")
    if not inv.usable(bed):
        raise DormStateError("Bed is unavailable.")
    block = inv.block_of(bed)
    if block.sex != cs.sex:
        raise DormStateError(f"{st.full_name or st.student_id} is {_SEX_WORD[cs.sex]}; "
                             f"block {block.code} is for {_SEX_WORD[block.sex]} students.")
    holder = db.scalar(select(DormAllocation.cycle_student_id).where(
        DormAllocation.cycle_id == cycle.id, DormAllocation.bed_id == bed.id))
    if holder is not None and holder not in ignore:
        raise DormStateError("Bed is already taken.")
    return bed


def _forget_run_reason(cycle: DormCycle, cycle_student_id: int) -> None:
    """After a manual assign the run's 'no free bed' reason no longer applies."""
    last = dict(cycle.last_run or {})
    reasons = dict(last.get("unplaced") or {})
    if reasons.pop(str(cycle_student_id), None) is not None:
        last["unplaced"] = reasons
        cycle.last_run = last


def _finish(db: Session, cycle: DormCycle, action: str, actor_id: int, **details: Any) -> dict[str, Any]:
    _audit(db, action, cycle, actor_id, **details)
    db.commit()
    db.refresh(cycle)
    return build_allocation_view(db, cycle)


def move_student(db: Session, cycle: DormCycle, *, cycle_student_id: int, bed_id: int, actor_id: int) -> dict:
    require_status(cycle, "generated")
    cs, st = _student(db, cycle, cycle_student_id)
    alloc = _allocation(db, cycle, cs)
    if alloc is None:
        raise DormStateError("Student has no bed; use assign.")
    if alloc.bed_id == bed_id:
        raise DormStateError("Student is already on this bed.")
    bed = _check_bed_for(db, _Inventory(db), cycle, cs, st, bed_id)
    from_bed = alloc.bed_id
    alloc.bed_id, alloc.basis = bed.id, "manual"
    return _finish(db, cycle, "dorm_move", actor_id, cycle_student_id=cs.id, from_bed=from_bed, to_bed=bed.id)


def swap_students(db: Session, cycle: DormCycle, *, first_id: int, second_id: int, actor_id: int) -> dict:
    require_status(cycle, "generated")
    if first_id == second_id:
        raise DormStateError("Choose two different students to swap.")
    a, sa = _student(db, cycle, first_id)
    b, sb = _student(db, cycle, second_id)
    alloc_a, alloc_b = _allocation(db, cycle, a), _allocation(db, cycle, b)
    if alloc_a is None or alloc_b is None:
        raise DormStateError("Student has no bed; use assign.")
    inv = _Inventory(db)
    pair = {a.id, b.id}
    _check_bed_for(db, inv, cycle, a, sa, alloc_b.bed_id, ignore=pair)
    _check_bed_for(db, inv, cycle, b, sb, alloc_a.bed_id, ignore=pair)
    bed_a, bed_b = alloc_a.bed_id, alloc_b.bed_id
    # re-insert: swapping in place would briefly break the one-student-per-bed constraint
    db.delete(alloc_a)
    db.delete(alloc_b)
    db.flush()
    db.add_all([DormAllocation(cycle_id=cycle.id, cycle_student_id=a.id, bed_id=bed_b, basis="manual"),
                DormAllocation(cycle_id=cycle.id, cycle_student_id=b.id, bed_id=bed_a, basis="manual")])
    return _finish(db, cycle, "dorm_swap", actor_id, first_id=a.id, second_id=b.id)


def unassign_student(db: Session, cycle: DormCycle, *, cycle_student_id: int, actor_id: int) -> dict:
    require_status(cycle, "generated")
    cs, _st = _student(db, cycle, cycle_student_id)
    alloc = _allocation(db, cycle, cs)
    if alloc is None:
        raise DormStateError("Student has no bed; use assign.")
    bed_id = alloc.bed_id
    db.delete(alloc)
    _forget_run_reason(cycle, cs.id)
    return _finish(db, cycle, "dorm_unassign", actor_id, cycle_student_id=cs.id, from_bed=bed_id)


def assign_student(db: Session, cycle: DormCycle, *, cycle_student_id: int, bed_id: int, actor_id: int) -> dict:
    require_status(cycle, "generated")
    cs, st = _student(db, cycle, cycle_student_id)
    if _allocation(db, cycle, cs) is not None:
        raise DormStateError("Student already has a bed; use move.")
    if cs.status != "regular":
        raise DormStateError("Student is excluded from allocation; change the student list to include them.")
    bed = _check_bed_for(db, _Inventory(db), cycle, cs, st, bed_id)
    db.add(DormAllocation(cycle_id=cycle.id, cycle_student_id=cs.id, bed_id=bed.id, basis="manual"))
    _forget_run_reason(cycle, cs.id)
    return _finish(db, cycle, "dorm_assign", actor_id, cycle_student_id=cs.id, to_bed=bed.id)


# ------------------------------------------------------------------ lifecycle


def published_cycle(db: Session) -> DormCycle | None:
    return db.scalar(select(DormCycle).where(DormCycle.status == "published"))


def approve_cycle(db: Session, cycle: DormCycle, *, actor_id: int) -> dict:
    require_status(cycle, "generated")
    rows, labels = placed_rows(db, cycle)
    violations = check_hard_rules(rows, labels=labels)
    if violations:
        n = len(violations)
        raise DormStateError(f"{n} rule violation{'s' if n != 1 else ''} must be fixed before approving.")
    cycle.status, cycle.approved_by, cycle.approved_at = "approved", actor_id, _now()
    _audit(db, "dorm_approve", cycle, actor_id)
    db.commit()
    db.refresh(cycle)
    return serialize_cycle(db, cycle)


def reopen_cycle(db: Session, cycle: DormCycle, *, actor_id: int) -> dict:
    require_status(cycle, "approved")
    cycle.status, cycle.approved_by, cycle.approved_at = "generated", None, None
    _audit(db, "dorm_reopen", cycle, actor_id)
    db.commit()
    db.refresh(cycle)
    return serialize_cycle(db, cycle)


def publish_cycle(db: Session, cycle: DormCycle, *, actor_id: int, close_previous: bool = False) -> dict:
    require_status(cycle, "approved")
    previous = published_cycle(db)
    if previous is not None and previous.id != cycle.id:
        if not close_previous:
            raise DormStateError(f"Cycle '{previous.name}' is published; confirm closing it first.")
        previous.status = "closed"
        _audit(db, "dorm_close", previous, actor_id, closed_by_publishing=cycle.id)
    cycle.status, cycle.published_at = "published", _now()
    _audit(db, "dorm_publish", cycle, actor_id)
    db.commit()
    db.refresh(cycle)
    return serialize_cycle(db, cycle)


def close_cycle(db: Session, cycle: DormCycle, *, actor_id: int) -> dict:
    require_status(cycle, "published")
    cycle.status = "closed"
    _audit(db, "dorm_close", cycle, actor_id)
    db.commit()
    db.refresh(cycle)
    return serialize_cycle(db, cycle)
