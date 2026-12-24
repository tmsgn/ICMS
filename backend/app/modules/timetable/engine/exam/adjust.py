"""Pure manual adjustment helpers for exam schedules (move, swap).

Every adjustment re-runs the independent exam validator and returns both the new
placements and the full ValidationReport with rule kind names. Nothing is
mutated in place and no violation is ever hidden.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from ..keys import normalize_key
from ..validator import ValidationReport
from .models import ExamImportData, ExamPlacement
from .validator import validate_exams


@dataclass(frozen=True)
class ExamAdjustResult:
    """Result of one manual exam move or swap, paired with its validator report."""

    placements: tuple[ExamPlacement, ...]
    report: ValidationReport

    @property
    def ok(self) -> bool:
        return self.report.ok

    @property
    def violation_kinds(self) -> tuple[str, ...]:
        """Distinct violated rule kind names in order of first appearance."""
        seen: list[str] = []
        for violation in self.report.violations:
            if violation.kind not in seen:
                seen.append(violation.kind)
        return tuple(seen)


def _find_exam_placement_index(placements: tuple[ExamPlacement, ...], exam_code: str) -> int:
    target_key = normalize_key(exam_code)
    for idx, p in enumerate(placements):
        if normalize_key(p.exam_code) == target_key:
            return idx
    raise ValueError(f"Placement not found for exam '{exam_code}'.")


def _sort_exam_placements(
    data: ExamImportData, placements: list[ExamPlacement]
) -> tuple[ExamPlacement, ...]:
    day_order = {normalize_key(d): i for i, d in enumerate(data.settings.exam_days)}
    slot_order = {normalize_key(s.code): (s.order, s.code) for s in data.slots}
    return tuple(
        sorted(
            placements,
            key=lambda p: (
                day_order.get(normalize_key(p.day), len(day_order)),
                slot_order.get(normalize_key(p.slot_code), (999999, p.slot_code)),
                p.exam_code,
            ),
        )
    )


def move_exam(
    data: ExamImportData,
    placements: tuple[ExamPlacement, ...],
    exam_code: str,
    target_day: str,
    target_slot_code: str,
    target_room_code: str,
    *,
    move_common_group: bool = False,
) -> ExamAdjustResult:
    """Move one exam (and optionally its common-course partners) and re-validate.

    When ``move_common_group=True`` and the exam has a ``common_group``, all other
    exams sharing that normalized group move to ``(target_day, target_slot_code)``
    while keeping their own rooms unchanged.
    """
    exams_by_key = {normalize_key(e.code): e for e in data.exams}
    target_key = normalize_key(exam_code)
    exam = exams_by_key.get(target_key)
    if exam is None:
        raise ValueError(f"Unknown exam '{exam_code}'.")

    idx = _find_exam_placement_index(placements, exam_code)
    updated = list(placements)
    updated[idx] = replace(
        updated[idx],
        day=target_day.strip(),
        slot_code=target_slot_code.strip(),
        room_code=target_room_code.strip(),
    )

    if move_common_group and exam.common_group and exam.common_group.strip():
        cg_key = normalize_key(exam.common_group)
        for i, p in enumerate(updated):
            if i == idx:
                continue
            other = exams_by_key.get(normalize_key(p.exam_code))
            if other is not None and other.common_group and normalize_key(other.common_group) == cg_key:
                updated[i] = replace(
                    p,
                    day=target_day.strip(),
                    slot_code=target_slot_code.strip(),
                )

    new_placements = _sort_exam_placements(data, updated)
    report = validate_exams(data, new_placements)
    return ExamAdjustResult(placements=new_placements, report=report)


def swap_exams(
    data: ExamImportData,
    placements: tuple[ExamPlacement, ...],
    exam_code_a: str,
    exam_code_b: str,
) -> ExamAdjustResult:
    """Swap ``(day, slot_code, room_code)`` between two placed exams and re-validate."""
    exams_by_key = {normalize_key(e.code): e for e in data.exams}
    if normalize_key(exam_code_a) not in exams_by_key:
        raise ValueError(f"Unknown exam '{exam_code_a}'.")
    if normalize_key(exam_code_b) not in exams_by_key:
        raise ValueError(f"Unknown exam '{exam_code_b}'.")

    idx_a = _find_exam_placement_index(placements, exam_code_a)
    idx_b = _find_exam_placement_index(placements, exam_code_b)
    if idx_a == idx_b:
        raise ValueError("Cannot swap an exam with itself.")

    updated = list(placements)
    pa = updated[idx_a]
    pb = updated[idx_b]
    updated[idx_a] = replace(
        pa,
        day=pb.day,
        slot_code=pb.slot_code,
        room_code=pb.room_code,
    )
    updated[idx_b] = replace(
        pb,
        day=pa.day,
        slot_code=pa.slot_code,
        room_code=pa.room_code,
    )

    new_placements = _sort_exam_placements(data, updated)
    report = validate_exams(data, new_placements)
    return ExamAdjustResult(placements=new_placements, report=report)
