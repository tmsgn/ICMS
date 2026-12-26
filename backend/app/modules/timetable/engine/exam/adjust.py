"""Pure manual adjustment helpers for exam schedules (move, swap).

Every adjustment re-runs the independent exam validator and returns the new
placements, any updated officer-approved exceptions in ``data``, and the full
ValidationReport with rule kind names. Nothing is mutated in place and no
violation is ever hidden.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from ..keys import normalize_key
from ..validator import ValidationReport
from .models import ExamImportData, ExamPlacement, effective_exam_days, is_early_exam_date
from .validator import validate_exams


@dataclass(frozen=True)
class ExamAdjustResult:
    """Result of one manual exam move or swap, paired with its validator report."""

    placements: tuple[ExamPlacement, ...]
    report: ValidationReport
    updated_data: ExamImportData | None = None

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
    day_order = {normalize_key(d): i for i, d in enumerate(effective_exam_days(data))}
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
    allow_rest_day_exception: bool = False,
    allow_time_exception: bool = False,
    exception_reason: str = "",
) -> ExamAdjustResult:
    """Move one exam (and optionally its common-course partners) and re-validate.

    Officer-only exceptions:
      - ``allow_rest_day_exception=True`` records ``rest_day_exception=True`` on
        the moved exam(s) so the officer can explicitly override a final rest-day
        gap (still surfaces before publishing).
      - ``allow_time_exception=True`` explicitly approves placing the moved
        exam(s) into ``target_slot_code`` (e.g. ``4:00`` or non-usual year time).
    """
    exams_by_key = {normalize_key(e.code): e for e in data.exams}
    target_key = normalize_key(exam_code)
    exam = exams_by_key.get(target_key)
    if exam is None:
        raise ValueError(f"Unknown exam '{exam_code}'.")

    idx = _find_exam_placement_index(placements, exam_code)
    updated = list(placements)
    clean_day = target_day.strip()
    clean_slot = target_slot_code.strip()
    clean_room = target_room_code.strip()

    updated[idx] = replace(
        updated[idx],
        day=clean_day,
        slot_code=clean_slot,
        room_code=clean_room,
    )

    affected_keys: set[str] = {target_key}
    if move_common_group and exam.common_group and exam.common_group.strip():
        cg_key = normalize_key(exam.common_group)
        for i, p in enumerate(updated):
            if i == idx:
                continue
            other = exams_by_key.get(normalize_key(p.exam_code))
            if other is not None and other.common_group and normalize_key(other.common_group) == cg_key:
                updated[i] = replace(
                    p,
                    day=clean_day,
                    slot_code=clean_slot,
                )
                affected_keys.add(normalize_key(other.code))

    effective_data = data
    if allow_rest_day_exception or allow_time_exception:
        reason_clean = exception_reason.strip()
        new_exams = []
        for ex_item in data.exams:
            if normalize_key(ex_item.code) in affected_keys:
                next_allowed = ex_item.allowed_slot_codes
                if allow_time_exception and clean_slot:
                    existing = list(ex_item.allowed_slot_codes)
                    if not any(normalize_key(c) == normalize_key(clean_slot) for c in existing):
                        existing.append(clean_slot)
                    next_allowed = tuple(existing)
                new_exams.append(
                    replace(
                        ex_item,
                        allowed_slot_codes=next_allowed,
                        rest_day_exception=(
                            True if allow_rest_day_exception else ex_item.rest_day_exception
                        ),
                        rest_day_exception_reason=(
                            reason_clean or ex_item.rest_day_exception_reason or "Approved by officer during manual move"
                            if allow_rest_day_exception
                            else ex_item.rest_day_exception_reason
                        ),
                    )
                )
            else:
                new_exams.append(ex_item)
        effective_data = replace(data, exams=tuple(new_exams))

    new_placements = _sort_exam_placements(effective_data, updated)
    report = validate_exams(effective_data, new_placements)
    return ExamAdjustResult(
        placements=new_placements,
        report=report,
        updated_data=effective_data if effective_data is not data else None,
    )


def swap_exams(
    data: ExamImportData,
    placements: tuple[ExamPlacement, ...],
    exam_code_a: str,
    exam_code_b: str,
    *,
    allow_rest_day_exception: bool = False,
    allow_time_exception: bool = False,
    exception_reason: str = "",
) -> ExamAdjustResult:
    """Swap ``(day, slot_code, room_code)`` between two placed exams and re-validate."""
    exams_by_key = {normalize_key(e.code): e for e in data.exams}
    ka = normalize_key(exam_code_a)
    kb = normalize_key(exam_code_b)
    if ka not in exams_by_key:
        raise ValueError(f"Unknown exam '{exam_code_a}'.")
    if kb not in exams_by_key:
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

    effective_data = data
    if allow_rest_day_exception or allow_time_exception:
        reason_clean = exception_reason.strip()
        target_slot_by_key = {ka: pb.slot_code, kb: pa.slot_code}
        new_exams = []
        for ex_item in data.exams:
            ek = normalize_key(ex_item.code)
            if ek in target_slot_by_key:
                next_allowed = ex_item.allowed_slot_codes
                t_slot = target_slot_by_key[ek]
                if allow_time_exception and t_slot:
                    existing = list(ex_item.allowed_slot_codes)
                    if not any(normalize_key(c) == normalize_key(t_slot) for c in existing):
                        existing.append(t_slot)
                    next_allowed = tuple(existing)
                new_exams.append(
                    replace(
                        ex_item,
                        allowed_slot_codes=next_allowed,
                        rest_day_exception=(
                            True if allow_rest_day_exception else ex_item.rest_day_exception
                        ),
                        rest_day_exception_reason=(
                            reason_clean or ex_item.rest_day_exception_reason or "Approved by officer during manual swap"
                            if allow_rest_day_exception
                            else ex_item.rest_day_exception_reason
                        ),
                    )
                )
            else:
                new_exams.append(ex_item)
        effective_data = replace(data, exams=tuple(new_exams))

    new_placements = _sort_exam_placements(effective_data, updated)
    report = validate_exams(effective_data, new_placements)
    return ExamAdjustResult(
        placements=new_placements,
        report=report,
        updated_data=effective_data if effective_data is not data else None,
    )
