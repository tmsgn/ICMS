"""Hard-rule checks and review warnings for an allocation (design spec section 9). Pure.

Violations block approval; warnings are shown in the review summary only. Both are recomputed
after every allocation run and every manual change.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from .allocator import department_key

ViolationCode = Literal["over_capacity", "wrong_sex", "duplicate_student", "duplicate_bed", "unavailable_bed"]
WarningCode = Literal["mixed_department", "mixed_batch", "unplaced", "excluded"]

_VIOLATION_ORDER = ("over_capacity", "wrong_sex", "duplicate_student", "duplicate_bed", "unavailable_bed")


@dataclass(frozen=True)
class PlacedRow:
    cycle_student_id: int
    student_sex: str
    batch: str
    department: str
    bed_id: int
    room_id: int
    block_sex: str
    bed_usable: bool        # false when the bed, its room or its block is unavailable/inactive
    room_usable_beds: int   # number of usable beds in the room
    block_id: int | None = None  # beyond the plan's interface: lets warnings spot batches mixed in a block


@dataclass(frozen=True)
class Violation:
    code: ViolationCode
    message: str
    room_id: int | None = None
    bed_id: int | None = None
    cycle_student_id: int | None = None


@dataclass(frozen=True)
class Warning:  # noqa: A001 — name fixed by the plan's interface; import it as ReviewWarning
    code: WarningCode
    message: str
    room_id: int | None = None
    count: int = 0
    block_id: int | None = None


ReviewWarning = Warning


def _label(labels: Mapping[int, str], room_id: int) -> str:
    return labels.get(room_id) or str(room_id)


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


def check_hard_rules(rows: Sequence[PlacedRow], *, labels: Mapping[int, str]) -> list[Violation]:
    out: list[Violation] = []

    per_room = Counter(r.room_id for r in rows)
    usable = {r.room_id: r.room_usable_beds for r in rows}
    for room_id, n in per_room.items():
        if n > usable[room_id]:
            out.append(Violation(
                "over_capacity",
                f"Room {_label(labels, room_id)} has {n} students but {usable[room_id]} usable beds.",
                room_id=room_id,
            ))

    for r in rows:
        if r.student_sex != r.block_sex:
            out.append(Violation(
                "wrong_sex",
                f"Student {r.cycle_student_id} ({r.student_sex}) is in room {_label(labels, r.room_id)}, "
                f"a block for {r.block_sex} students.",
                room_id=r.room_id, bed_id=r.bed_id, cycle_student_id=r.cycle_student_id,
            ))
        if not r.bed_usable:
            out.append(Violation(
                "unavailable_bed",
                f"Student {r.cycle_student_id} is in an unavailable bed in room {_label(labels, r.room_id)}.",
                room_id=r.room_id, bed_id=r.bed_id, cycle_student_id=r.cycle_student_id,
            ))

    for cs, n in Counter(r.cycle_student_id for r in rows).items():
        if n > 1:
            out.append(Violation("duplicate_student", f"Student {cs} is placed {n} times.", cycle_student_id=cs))
    for bed, n in Counter(r.bed_id for r in rows).items():
        if n > 1:
            room = next(r.room_id for r in rows if r.bed_id == bed)
            out.append(Violation(
                "duplicate_bed", f"A bed in room {_label(labels, room)} is given to {n} students.",
                room_id=room, bed_id=bed,
            ))

    out.sort(key=lambda v: (_VIOLATION_ORDER.index(v.code), v.room_id or 0, v.bed_id or 0,
                            v.cycle_student_id or 0))
    return out


def compute_warnings(
    rows: Sequence[PlacedRow],
    unplaced_count: int,
    excluded_count: int,
    *,
    labels: Mapping[int, str],
    block_labels: Mapping[int, str] | None = None,
) -> list[Warning]:
    """``labels``: room_id -> display label; ``block_labels``: block_id -> display label (optional)."""
    depts: dict[int, set[str]] = defaultdict(set)
    batches: dict[int, set[str]] = defaultdict(set)
    block_batches: dict[int, set[str]] = defaultdict(set)
    for r in rows:
        depts[r.room_id].add(department_key(r.department))
        batches[r.room_id].add(r.batch.strip())
        if r.block_id is not None:
            block_batches[r.block_id].add(r.batch.strip())

    out: list[Warning] = []
    for room_id in sorted(depts):
        if len(depts[room_id]) > 1:
            out.append(Warning(
                "mixed_department",
                f"Room {_label(labels, room_id)} holds {len(depts[room_id])} departments.",
                room_id=room_id, count=len(depts[room_id]),
            ))
    for room_id in sorted(batches):
        if len(batches[room_id]) > 1:
            out.append(Warning(
                "mixed_batch",
                f"Room {_label(labels, room_id)} holds {len(batches[room_id])} batches.",
                room_id=room_id, count=len(batches[room_id]),
            ))
    mixed_rooms_blocks = {r.block_id for r in rows if len(batches[r.room_id]) > 1}
    for block_id in sorted(block_batches):
        # Overflow usually lands in empty rooms of another batch's block, so no single room mixes;
        # warn once for the block unless a room-level warning there already says so.
        if len(block_batches[block_id]) > 1 and block_id not in mixed_rooms_blocks:
            name = (block_labels or {}).get(block_id) or str(block_id)
            out.append(Warning(
                "mixed_batch",
                f"Block {name} holds {len(block_batches[block_id])} batches.",
                block_id=block_id, count=len(block_batches[block_id]),
            ))
    if unplaced_count > 0:
        out.append(Warning(
            "unplaced",
            f"{unplaced_count} {_plural(unplaced_count, 'student has', 'students have')} no bed.",
            count=unplaced_count,
        ))
    if excluded_count > 0:
        out.append(Warning(
            "excluded",
            f"{excluded_count} {_plural(excluded_count, 'student is', 'students are')} excluded from allocation.",
            count=excluded_count,
        ))
    return out
