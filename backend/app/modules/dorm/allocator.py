"""Ordered-fill bed allocation (design spec section 9). Pure: no database access.

For each sex separately, batches are taken in order and each batch starts in a fresh block (one with
no students yet). Students fill beds in block, room and bed order; when a department runs out the
next department of the same batch carries on from the next free bed. A batch that runs out of fresh
blocks overflows into leftover beds (completely empty rooms first) when allowed. Anyone left over is
reported as unplaced with a reason.

Callers pass only ``regular`` students and only usable beds (bed, room and block all available).
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from typing import Literal

Sex = Literal["M", "F"]
Basis = Literal["grouped", "department_mix", "batch_overflow", "manual"]

_SEX_WORD = {"F": "female", "M": "male"}
_CHUNKS = re.compile(r"(\d+)")


@dataclass(frozen=True)
class StudentIn:
    cycle_student_id: int
    student_id: str
    sex: Sex
    batch: str
    department: str


@dataclass(frozen=True)
class BedIn:
    bed_id: int
    room_id: int
    block_id: int
    block_code: str
    block_sex: Sex
    block_order: int
    room_code: str
    room_order: int
    bed_label: str


@dataclass(frozen=True)
class AllocationSettings:
    batch_order: tuple[str, ...] = ()
    department_order: tuple[str, ...] = ()
    fresh_block_per_batch: bool = True
    allow_batch_overflow: bool = True


@dataclass(frozen=True)
class Placement:
    cycle_student_id: int
    bed_id: int
    basis: Basis


@dataclass(frozen=True)
class Unplaced:
    cycle_student_id: int
    reason: str


@dataclass(frozen=True)
class AllocationResult:
    placements: tuple[Placement, ...]
    unplaced: tuple[Unplaced, ...]
    summary: dict


# ------------------------------------------------------------------ ordering helpers


def natural_key(text: str) -> tuple:
    """Sort key where digit runs compare as numbers: "2" < "10", "B2" < "B10"; letters casefolded."""
    parts: list[tuple[int, int | str]] = []
    for chunk in _CHUNKS.split(str(text).strip()):
        if not chunk:
            continue
        parts.append((0, int(chunk)) if chunk.isdigit() else (1, chunk.casefold()))
    return tuple(parts)


def department_key(name: str) -> str:
    """One key per department however it is spelled: collapsed spaces, casefolded."""
    return " ".join(str(name).split()).casefold()


def _explicit_then_rest(values: list[str], explicit: Sequence[str], rest_key) -> list[str]:
    present = list(dict.fromkeys(values))
    first = [v for v in dict.fromkeys(explicit) if v in present]
    rest = sorted((v for v in present if v not in first), key=rest_key)
    return first + rest


def ordered_batches(batches: Iterable[str], explicit: Sequence[str]) -> list[str]:
    """Explicit batches first (in the given order), then the rest ascending: numerically when every
    remaining value is all digits, otherwise by casefolded text. Unknown explicit values are ignored."""
    values = [str(b).strip() for b in batches]
    wanted = [str(b).strip() for b in explicit]
    remaining = [v for v in dict.fromkeys(values) if v not in wanted]
    numeric = bool(remaining) and all(v.isascii() and v.isdigit() for v in remaining)
    key = (lambda v: (int(v), v)) if numeric else (lambda v: (v.casefold(), v))
    return _explicit_then_rest(values, wanted, key)


def ordered_departments(names: Iterable[str], explicit: Sequence[str]) -> list[str]:
    """Department keys: explicit ones first (in the given order), then the rest alphabetically."""
    keys = [department_key(n) for n in names]
    return _explicit_then_rest(keys, [department_key(e) for e in explicit], lambda k: k)


def _block_key(b: BedIn) -> tuple:
    return (b.block_order, natural_key(b.block_code), b.block_id)


def _room_key(b: BedIn) -> tuple:
    return (b.room_order, natural_key(b.room_code), b.room_id)


def _bed_key(b: BedIn) -> tuple:
    return (*_block_key(b), *_room_key(b), natural_key(b.bed_label), b.bed_id)


# ------------------------------------------------------------------ allocation


def allocate(
    students: Sequence[StudentIn],
    beds: Sequence[BedIn],
    settings: AllocationSettings,
) -> AllocationResult:
    student_ids = [s.cycle_student_id for s in students]
    if len(student_ids) != len(set(student_ids)):
        raise ValueError("A student appears more than once in the allocation input.")
    bed_ids = [b.bed_id for b in beds]
    if len(bed_ids) != len(set(bed_ids)):
        raise ValueError("A bed appears more than once in the allocation input.")

    batch_order = ordered_batches((s.batch for s in students), settings.batch_order)
    dept_rank = {k: i for i, k in enumerate(
        ordered_departments((s.department for s in students), settings.department_order))}

    placed: dict[int, tuple[BedIn, str]] = {}   # cycle_student_id -> (bed, provisional basis)
    unplaced: list[Unplaced] = []

    for sex in ("F", "M"):
        sex_beds = sorted((b for b in beds if b.block_sex == sex), key=_bed_key)
        block_ids = list(dict.fromkeys(b.block_id for b in sex_beds))
        free: dict[int, deque[BedIn]] = {bid: deque() for bid in block_ids}
        for b in sex_beds:
            free[b.block_id].append(b)
        used_blocks: set[int] = set()
        leftovers: list[tuple[str, StudentIn]] = []

        for batch in batch_order:
            queue = deque(sorted(
                (s for s in students if s.sex == sex and s.batch.strip() == batch),
                key=lambda s: (dept_rank[department_key(s.department)], natural_key(s.student_id),
                               s.cycle_student_id),
            ))
            if not queue:
                continue
            candidates = [b for b in block_ids if b not in used_blocks] \
                if settings.fresh_block_per_batch else block_ids
            for bid in candidates:
                while queue and free[bid]:
                    placed[queue.popleft().cycle_student_id] = (free[bid].popleft(), "ordered")
                    used_blocks.add(bid)
                if not queue:
                    break
            leftovers.extend((batch, s) for s in queue)

        if settings.allow_batch_overflow and leftovers:
            occupied_rooms = {bed.room_id for bed, _ in placed.values() if bed.block_sex == sex}
            pool = sorted(
                (b for bid in block_ids for b in free[bid]),
                key=lambda b: (0 if b.room_id not in occupied_rooms else 1, *_bed_key(b)),
            )
            pool_q = deque(pool)
            still: list[tuple[str, StudentIn]] = []
            for batch, s in leftovers:
                if pool_q:
                    placed[s.cycle_student_id] = (pool_q.popleft(), "batch_overflow")
                else:
                    still.append((batch, s))
            leftovers = still

        for batch, s in leftovers:
            unplaced.append(Unplaced(s.cycle_student_id,
                                     f"No free bed in {_SEX_WORD[sex]} blocks (batch {batch})"))

    # ``grouped`` means the room's ordered (non-overflow) placements share one department AND batch.
    # Anything else is ``department_mix``. TODO(rule): the spec names no basis for a room that mixes
    # batches of one department (only possible with fresh_block_per_batch off); it is reported as
    # department_mix here and as a mixed_batch warning by checks.compute_warnings.
    group_of = {s.cycle_student_id: (s.batch.strip(), department_key(s.department)) for s in students}
    room_groups: dict[int, set[tuple[str, str]]] = {}
    for cs, (bed, basis) in placed.items():
        if basis == "ordered":
            room_groups.setdefault(bed.room_id, set()).add(group_of[cs])

    placements = []
    for cs, (bed, basis) in placed.items():
        if basis == "ordered":
            basis = "department_mix" if len(room_groups[bed.room_id]) > 1 else "grouped"
        placements.append(Placement(cs, bed.bed_id, basis))
    placements.sort(key=lambda p: p.cycle_student_id)
    unplaced.sort(key=lambda u: u.cycle_student_id)

    groups = []
    for sex in ("F", "M"):
        for batch in batch_order:
            members = [s for s in students if s.sex == sex and s.batch.strip() == batch]
            if members:
                groups.append({"sex": sex, "batch": batch, "students": len(members),
                               "placed": sum(1 for s in members if s.cycle_student_id in placed)})
    summary = {
        "total_students": len(students),
        "placed": len(placements),
        "unplaced": len(unplaced),
        "groups": groups,
        "settings": {**asdict(settings), "batch_order": list(settings.batch_order),
                     "department_order": list(settings.department_order)},
    }
    return AllocationResult(tuple(placements), tuple(unplaced), summary)
