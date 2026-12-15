"""Pure manual adjustment helpers (move, swap, export gate).

Every adjustment re-runs the independent validator and returns both the new
placements and the full ValidationReport with rule kind names. Nothing is
mutated in place and no violation is ever hidden.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from .keys import normalize_key
from .models import ImportData, Placement
from .validator import ValidationReport, validate


@dataclass(frozen=True)
class AdjustResult:
    """Result of one manual move or swap, paired with its validator report."""

    placements: tuple[Placement, ...]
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


def can_export(report: ValidationReport | None) -> bool:
    """True only when a validator report exists and has zero violations."""
    return report is not None and report.ok


def _find_placement_index(
    placements: tuple[Placement, ...], session_code: str, occurrence: int
) -> int:
    target_key = normalize_key(session_code)
    for index, placement in enumerate(placements):
        if (
            normalize_key(placement.session_code) == target_key
            and placement.occurrence == occurrence
        ):
            return index
    raise ValueError(
        f"Placement not found for session '{session_code}' occurrence {occurrence}."
    )


def _sort_placements(placements: list[Placement]) -> tuple[Placement, ...]:
    return tuple(
        sorted(
            placements,
            key=lambda item: (item.day, item.start, item.session_code, item.occurrence),
        )
    )


def move_session(
    data: ImportData,
    placements: tuple[Placement, ...],
    *,
    session_code: str,
    occurrence: int = 0,
    day: int,
    start_block: str,
    room_code: str,
) -> AdjustResult:
    """Move one session occurrence to (day, start_block, room_code) and re-validate.

    Always returns the resulting placements together with the independent
    validator report so the caller sees every violated rule kind explicitly.
    """
    sessions = {normalize_key(session.code): session for session in data.sessions}
    session = sessions.get(normalize_key(session_code))
    if session is None:
        raise ValueError(f"Unknown session '{session_code}'.")

    block_key = normalize_key(start_block)
    block = next(
        (
            item
            for item in data.time_blocks
            if item.kind == "teaching" and normalize_key(item.code) == block_key
        ),
        None,
    )
    if block is None:
        raise ValueError(f"Unknown teaching time block '{start_block}'.")

    idx = _find_placement_index(placements, session_code, occurrence)
    updated = list(placements)
    updated[idx] = replace(
        updated[idx],
        day=int(day),
        start=block.start,
        end=block.start + session.duration_minutes,
        room_code=room_code,
    )
    new_placements = _sort_placements(updated)
    report = validate(data, new_placements)
    return AdjustResult(placements=new_placements, report=report)


def swap_sessions(
    data: ImportData,
    placements: tuple[Placement, ...],
    *,
    first_session_code: str,
    first_occurrence: int = 0,
    second_session_code: str,
    second_occurrence: int = 0,
) -> AdjustResult:
    """Swap (day, start, room_code) between two placed occurrences and re-validate."""
    sessions = {normalize_key(session.code): session for session in data.sessions}
    first_session = sessions.get(normalize_key(first_session_code))
    if first_session is None:
        raise ValueError(f"Unknown session '{first_session_code}'.")
    second_session = sessions.get(normalize_key(second_session_code))
    if second_session is None:
        raise ValueError(f"Unknown session '{second_session_code}'.")

    first_idx = _find_placement_index(placements, first_session_code, first_occurrence)
    second_idx = _find_placement_index(placements, second_session_code, second_occurrence)
    if first_idx == second_idx:
        raise ValueError("Cannot swap a placement with itself.")

    updated = list(placements)
    p1 = updated[first_idx]
    p2 = updated[second_idx]
    updated[first_idx] = replace(
        p1,
        day=p2.day,
        start=p2.start,
        end=p2.start + first_session.duration_minutes,
        room_code=p2.room_code,
    )
    updated[second_idx] = replace(
        p2,
        day=p1.day,
        start=p1.start,
        end=p1.start + second_session.duration_minutes,
        room_code=p1.room_code,
    )
    new_placements = _sort_placements(updated)
    report = validate(data, new_placements)
    return AdjustResult(placements=new_placements, report=report)
