"""The dorm inventory importer, registered with core's preview-then-commit framework."""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.imports import ImportBatch, ImportIssue, register_importer
from app.core.roles import ROLE_ADMIN, ROLE_DORM_OFFICER
from app.core.student_id import normalise as normalise_student_id
from app.core.students import StudentRepository

from .allocator import natural_key
from .inventory import LOCKED_STATUSES, active_allocation_bed_ids, allocated_bed_ids, history_bed_ids
from .models import (
    DEFAULT_ROOM_CAPACITY,
    EDITABLE_STATUSES,
    DormAllocation,
    DormBed,
    DormBlock,
    DormCycle,
    DormCycleStudent,
    DormProctorBlock,
    DormRoom,
)
from .parsing import cell_text, parse_positive_int, parse_sex, parse_yes_no, read_sheet

INVENTORY_COLUMNS = ("block_code", "block_name", "sex", "room", "floor", "capacity", "available")
REQUIRED_COLUMNS = ("block_code", "sex", "room")
MAX_ROOM_CAPACITY = 50  # TODO(rule): confirm the largest room with the dorm office.
_SEX_WORD = {"M": "male", "F": "female"}


def _fold(value: str) -> str:
    return value.casefold()


def _bed_number(label: str) -> int:
    return int(label) if label.isdigit() else 0


class _Inventory:
    """Current inventory indexed case-insensitively by block code and (block, room) code."""

    def __init__(self, db: Session) -> None:
        self.blocks = {_fold(b.code): b for b in db.scalars(select(DormBlock))}
        self.rooms: dict[tuple[str, str], DormRoom] = {}
        block_by_id = {b.id: b for b in self.blocks.values()}
        for room in db.scalars(select(DormRoom)):
            block = block_by_id.get(room.block_id)
            if block is not None:
                self.rooms[(_fold(block.code), _fold(room.code))] = room
        self.beds: dict[int, list[DormBed]] = {}
        for bed in db.scalars(select(DormBed)):
            self.beds.setdefault(bed.room_id, []).append(bed)

    def room(self, row: dict[str, Any]) -> DormRoom | None:
        return self.rooms.get((_fold(row["block_code"]), _fold(row["room"])))


def inventory_conflicts(db: Session, rows: list[dict[str, Any]]) -> list[ImportIssue]:
    """Rows that can't be applied: a block changing sex, switching off a room in an approved or
    published allocation, or a shrink under an allocated bed.

    The dorm preview route moves these rows into the preview's errors. Core's generic
    ``/imports/dorm_inventory`` preview has no hook for this, so there they show as valid, and
    ``apply`` (which re-checks) refuses the whole batch at confirm.
    """
    inv = _Inventory(db)
    active = active_allocation_bed_ids(db)
    locked = allocated_bed_ids(db, statuses=LOCKED_STATUSES)
    issues: list[ImportIssue] = []
    first_sex: dict[str, tuple[str, int]] = {}
    for row in rows:
        num = int(row.get("_row", 0))
        code, sex = row["block_code"], row["sex"]
        stored = inv.blocks.get(_fold(code))
        if stored is not None and stored.sex != sex:
            issues.append(ImportIssue(num, "sex",
                                      f"Block {stored.code} is {_SEX_WORD[stored.sex]}; sex blocks never change."))
            continue
        seen = first_sex.setdefault(_fold(code), (sex, num))
        if seen[0] != sex:
            issues.append(ImportIssue(num, "sex",
                                      f"Block {code} is {_SEX_WORD[seen[0]]} on row {seen[1]}; "
                                      "one block can't hold both sexes."))
            continue
        room = inv.room(row)
        if (room is not None and row.get("available") is False and room.is_available
                and any(b.id in locked for b in inv.beds.get(room.id, []))):
            issues.append(ImportIssue(num, "available",
                                      f"Room {code}-{room.code} has students in an approved or published "
                                      "allocation; it can't be switched off."))
            continue
        capacity = row.get("capacity")
        if room is not None and capacity is not None:
            taken = [b for b in inv.beds.get(room.id, []) if b.id in active and _bed_number(b.label) > capacity]
            if taken:
                highest = max(taken, key=lambda b: natural_key(b.label)).label
                issues.append(ImportIssue(num, "capacity",
                                          f"Room {code}-{room.code} has a student on bed {highest}; "
                                          f"capacity {capacity} would remove that bed."))
    return issues


class DormInventoryImporter:
    kind = "dorm_inventory"
    allowed_roles: tuple[str, ...] = (ROLE_ADMIN, ROLE_DORM_OFFICER)

    def parse(self, file_bytes: bytes, filename: str) -> list[dict[str, Any]]:
        return read_sheet(file_bytes, filename, REQUIRED_COLUMNS)

    def validate(self, row: dict[str, Any]) -> list[ImportIssue]:
        """Check one row and normalise it in place (the normalised row is what gets stored)."""
        num = int(row.get("_row", 0))
        issues: list[ImportIssue] = []
        clean: dict[str, Any] = {"_row": num}
        for column, limit, required in (("block_code", 32, True), ("room", 32, True),
                                        ("block_name", 120, False), ("floor", 16, False)):
            clean[column] = cell_text(row.get(column))
            if clean[column] is None:
                if required:
                    issues.append(ImportIssue(num, column, f"{column.replace('_', ' ').capitalize()} is required."))
            elif len(clean[column]) > limit:
                issues.append(ImportIssue(num, column, f"Too long ({limit} characters at most)."))
        for column, fn in (("sex", lambda v: parse_sex(v)),
                           ("capacity", lambda v: parse_positive_int(v, maximum=MAX_ROOM_CAPACITY)),
                           ("available", lambda v: None if cell_text(v) is None else parse_yes_no(v, True))):
            try:
                clean[column] = fn(row.get(column))
            except ValueError as exc:
                issues.append(ImportIssue(num, column, str(exc)))
        row.clear()
        row.update(clean)
        return issues

    def row_key(self, row: dict[str, Any]) -> str | None:
        return f"{_fold(row['block_code'])}|{_fold(row['room'])}"

    def diff(self, db: Session, rows: list[dict[str, Any]]) -> dict[str, Any]:
        inv = _Inventory(db)
        new = updated = unchanged = 0
        changed_values: list[dict[str, Any]] = []
        for row in rows:
            room = inv.room(row)
            if room is None:
                new += 1
                continue
            block = inv.blocks[_fold(row["block_code"])]
            changes: dict[str, dict[str, Any]] = {}
            for field, incoming, current in (
                ("block_name", row.get("block_name"), block.name),
                ("floor", row.get("floor"), room.floor),
                ("capacity", row.get("capacity"), room.capacity),
                ("available", row.get("available"), room.is_available),
            ):
                if incoming is not None and incoming != current:
                    changes[field] = {"old": current, "new": incoming}
            if changes:
                updated += 1
                changed_values.append({"row": row.get("_row"), "key": self.row_key(row), "changes": changes})
            else:
                unchanged += 1
        return {"new": new, "updated": updated, "unchanged": unchanged, "changed_values": changed_values}

    def apply(self, db: Session, rows: list[dict[str, Any]], batch: ImportBatch, *,
              allow_delete: bool = False) -> dict[str, int]:
        rejected = int((batch.counts or {}).get("error_rows", 0)) + int((batch.counts or {}).get("duplicate_rows", 0))
        if allow_delete and rejected:
            # A rejected row's room would look "missing" and be deleted. Make the file clean first.
            raise ValueError(f"The preview rejected {rejected} row(s). Fix them and upload the file again "
                             "before deleting rooms that are missing from it.")
        conflicts = inventory_conflicts(db, rows)
        if conflicts:
            raise ValueError("; ".join(f"Row {c.row}: {c.message}" for c in conflicts))
        counts = dict.fromkeys(("blocks_created", "blocks_updated", "rooms_created", "rooms_updated",
                                "beds_created", "beds_removed", "beds_retired", "beds_restored", "rooms_deleted",
                                "rooms_retired", "blocks_deleted", "proctor_assignments_removed"), 0)
        inv = _Inventory(db)
        active = active_allocation_bed_ids(db)
        history = history_bed_ids(db)
        block_order: dict[str, int] = {}
        seen_rooms: set[int] = set()

        for index, row in enumerate(rows):
            key = _fold(row["block_code"])
            block = inv.blocks.get(key)
            block_order.setdefault(key, len(block_order))
            if block is None:
                block = DormBlock(code=row["block_code"], name=row.get("block_name") or row["block_code"],
                                  sex=row["sex"], sort_order=block_order[key], is_active=True)
                db.add(block)
                db.flush()
                inv.blocks[key] = block
                counts["blocks_created"] += 1
            else:
                before = (block.name, block.sort_order, block.is_active)
                if row.get("block_name"):
                    block.name = row["block_name"]
                block.sort_order = block_order[key]
                block.is_active = True
                if (block.name, block.sort_order, block.is_active) != before:
                    counts["blocks_updated"] += 1

            room = inv.room(row)
            old_capacity = room.capacity if room is not None else 0
            if room is None:
                room = DormRoom(block_id=block.id, code=row["room"], floor=row.get("floor"),
                                capacity=row.get("capacity") or DEFAULT_ROOM_CAPACITY,
                                is_available=True if row.get("available") is None else row["available"],
                                sort_order=index)
                db.add(room)
                db.flush()
                inv.rooms[(key, _fold(row["room"]))] = room
                counts["rooms_created"] += 1
            else:
                before = (room.floor, room.capacity, room.is_available, room.sort_order)
                if row.get("floor") is not None:
                    room.floor = row["floor"]
                if row.get("capacity") is not None:
                    room.capacity = row["capacity"]
                if row.get("available") is not None:
                    room.is_available = row["available"]
                room.sort_order = index
                if (room.floor, room.capacity, room.is_available, room.sort_order) != before:
                    counts["rooms_updated"] += 1
            seen_rooms.add(room.id)
            self._sync_beds(db, room, old_capacity, inv.beds.get(room.id, []), active, history, counts)

        if allow_delete:
            self._delete_missing(db, inv, seen_rooms, active, history, counts)
        db.flush()
        return counts

    @staticmethod
    def _sync_beds(db, room, old_capacity, beds, active, history, counts) -> None:
        """Beds are labelled 1..capacity. Extra beds go; ones with history are retired instead.

        A bed above the old capacity can only exist because a shrink retired it, so when the
        capacity grows back over it, it is restored. Beds inside the old capacity keep their
        availability: the officer may have switched them off on purpose.
        """
        labels = {b.label for b in beds}
        for n in range(1, room.capacity + 1):
            if str(n) not in labels:
                db.add(DormBed(room_id=room.id, label=str(n), is_available=True))
                counts["beds_created"] += 1
        for bed in beds:
            if bed.label.isdigit() and 1 <= int(bed.label) <= room.capacity and str(int(bed.label)) == bed.label:
                if int(bed.label) > old_capacity and not bed.is_available:
                    bed.is_available = True
                    counts["beds_restored"] += 1
                continue
            if bed.id in active:  # inventory_conflicts already refused this; keep as a guard
                raise ValueError(f"Bed {bed.label} in room {room.code} is allocated.")
            if bed.id in history:
                if bed.is_available:
                    bed.is_available = False
                    counts["beds_retired"] += 1
            else:
                db.delete(bed)
                counts["beds_removed"] += 1

    @staticmethod
    def _delete_missing(db, inv, seen_rooms, active, history, counts) -> None:
        missing = [r for r in inv.rooms.values() if r.id not in seen_rooms]
        blocked = [r for r in missing if any(b.id in active for b in inv.beds.get(r.id, []))]
        if blocked:
            names = ", ".join(sorted(r.code for r in blocked))
            raise ValueError(f"Rooms with students in an open allocation can't be deleted: {names}.")
        for room in missing:
            if any(b.id in history for b in inv.beds.get(room.id, [])):
                room.is_available = False  # kept for the history of closed cycles
                counts["rooms_retired"] += 1
            else:
                db.delete(room)
                counts["rooms_deleted"] += 1
        db.flush()
        kept_rooms = {r.block_id for r in db.scalars(select(DormRoom))}
        for block in list(inv.blocks.values()):
            if block.id not in kept_rooms:
                counts["proctor_assignments_removed"] += len(list(db.scalars(
                    select(DormProctorBlock.id).where(DormProctorBlock.block_id == block.id))))
                db.delete(block)
                counts["blocks_deleted"] += 1
            elif all(r.id not in seen_rooms for r in inv.rooms.values() if r.block_id == block.id):
                block.is_active = False


register_importer(DormInventoryImporter())


# ------------------------------------------------------------------ per-cycle student list

STUDENT_COLUMNS = ("student_id", "full_name", "sex", "batch", "department", "status")
STUDENT_REQUIRED = ("student_id", "full_name", "sex", "batch", "department")
_STATUSES = {"regular": "regular", "excluded": "excluded"}


class DormStudentsImporter:
    """A cycle's student list. Uploaded through ``/dorm/cycles/{id}/students/import``."""

    kind = "dorm_students"
    allowed_roles: tuple[str, ...] = (ROLE_ADMIN, ROLE_DORM_OFFICER)

    def parse(self, file_bytes: bytes, filename: str) -> list[dict[str, Any]]:
        return read_sheet(file_bytes, filename, STUDENT_REQUIRED)

    def validate(self, row: dict[str, Any]) -> list[ImportIssue]:
        num = int(row.get("_row", 0))
        issues: list[ImportIssue] = []
        clean: dict[str, Any] = {"_row": num}
        try:
            clean["student_id"] = normalise_student_id(row.get("student_id"))
        except ValueError as exc:
            clean["student_id"] = None
            issues.append(ImportIssue(num, "student_id", str(exc)))
        # limits follow the shared students table (name 200, department 150) and dorm batch (32)
        for column, limit in (("full_name", 200), ("batch", 32), ("department", 150)):
            clean[column] = cell_text(row.get(column))
            if clean[column] is None:
                issues.append(ImportIssue(num, column, f"{column.replace('_', ' ').capitalize()} is required."))
            elif len(clean[column]) > limit:
                issues.append(ImportIssue(num, column, f"Too long ({limit} characters at most)."))
        try:
            clean["sex"] = parse_sex(row.get("sex"))
        except ValueError as exc:
            issues.append(ImportIssue(num, "sex", str(exc)))
        status = (cell_text(row.get("status")) or "regular").casefold()
        if status not in _STATUSES:
            issues.append(ImportIssue(num, "status", "Status must be regular or excluded."))
        clean["status"] = _STATUSES.get(status, "regular")
        row.clear()
        row.update(clean)
        return issues

    def row_key(self, row: dict[str, Any]) -> str | None:
        return row.get("student_id")

    def apply(self, db: Session, rows: list[dict[str, Any]], batch: ImportBatch, *,
              allow_delete: bool = False) -> dict[str, Any]:
        del allow_delete
        from .schemas import DormStateError

        cycle_id = (batch.preview_payload or {}).get("cycle_id")
        if cycle_id is None:
            raise ValueError("Student lists must be uploaded from a dorm cycle.")
        cycle = db.get(DormCycle, int(cycle_id))
        if cycle is None:
            raise ValueError("The cycle for this upload no longer exists.")
        if cycle.status not in EDITABLE_STATUSES:
            raise DormStateError(f"This cycle is {cycle.status}; its student list can't change.")
        if (batch.preview_payload or {}).get("preview_status") == "draft" and cycle.status == "generated":
            raise DormStateError("The cycle was generated after this preview, so confirming would clear that "
                                 "allocation. Upload the file again to see the warning first.")
        cleared = cycle.status == "generated"
        if cleared:
            db.execute(delete(DormAllocation).where(DormAllocation.cycle_id == cycle.id))
            cycle.status = "draft"
            cycle.last_run = None
        db.execute(delete(DormCycleStudent).where(DormCycleStudent.cycle_id == cycle.id))
        db.flush()
        regular = excluded = 0
        for row in rows:
            student, _outcome = StudentRepository.upsert(db, student_id=row["student_id"],
                                                         full_name=row["full_name"], department=row["department"])
            db.add(DormCycleStudent(cycle_id=cycle.id, student_pk=student.id, sex=row["sex"],
                                    batch=row["batch"], department=row["department"], status=row["status"]))
            if row["status"] == "excluded":
                excluded += 1
            else:
                regular += 1
        db.flush()
        return {"students": regular + excluded, "regular": regular, "excluded": excluded,
                "allocation_cleared": cleared}


register_importer(DormStudentsImporter())
