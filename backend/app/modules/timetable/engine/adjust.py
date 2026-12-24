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


def find_pair_partner_index(
    data: ImportData,
    placements: tuple[Placement, ...],
    session_code: str,
    occurrence: int = 0,
) -> int | None:
    """Return placement index of the lab-pair partner if this session belongs to a 2-session pair."""
    sessions = {normalize_key(s.code): s for s in data.sessions}
    session = sessions.get(normalize_key(session_code))
    if session is None:
        return None
    pkey = (getattr(session, "pair_key", "") or "").strip().casefold()
    if not pkey:
        return None

    idx = _find_placement_index(placements, session_code, occurrence)
    members: list[int] = []
    for i, p in enumerate(placements):
        s = sessions.get(normalize_key(p.session_code))
        if s is not None and (getattr(s, "pair_key", "") or "").strip().casefold() == pkey:
            members.append(i)
    if len(members) != 2:
        return None
    return members[1] if members[0] == idx else members[0]


def find_parallel_lab_partner_indices(
    data: ImportData,
    placements: tuple[Placement, ...],
    session_code: str,
    occurrence: int = 0,
) -> list[int]:
    """Return placement indices of other sessions sharing a non-empty ``parallel_lab_key``."""
    sessions = {normalize_key(s.code): s for s in data.sessions}
    session = sessions.get(normalize_key(session_code))
    if session is None:
        return []
    pkey = (getattr(session, "parallel_lab_key", "") or "").strip().casefold()
    if not pkey:
        return []
    idx = _find_placement_index(placements, session_code, occurrence)
    return [
        i
        for i, p in enumerate(placements)
        if i != idx
        and (
            (s := sessions.get(normalize_key(p.session_code))) is not None
            and (getattr(s, "parallel_lab_key", "") or "").strip().casefold() == pkey
        )
    ]


def move_parallel_labs(
    data: ImportData,
    placements: tuple[Placement, ...],
    *,
    session_code: str,
    occurrence: int = 0,
    day: int,
    start_block: str,
    room_code: str,
    partner_rooms: dict[str, str] | None = None,
) -> AdjustResult:
    """Move a session and all its ``parallel_lab_key`` partners to the same day/start, then re-validate."""
    sessions = {normalize_key(s.code): s for s in data.sessions}
    primary_session = sessions.get(normalize_key(session_code))
    if primary_session is None:
        raise ValueError(f"Unknown session '{session_code}'.")
    primary_idx = _find_placement_index(placements, session_code, occurrence)
    partner_indices = find_parallel_lab_partner_indices(data, placements, session_code, occurrence)
    if not partner_indices:
        raise ValueError(f"Session '{session_code}' is not part of a parallel lab group.")
    block = _resolve_block(data, start_block)
    room_map = {normalize_key(k): v for k, v in (partner_rooms or {}).items()}
    updated = list(placements)
    updated[primary_idx] = replace(
        updated[primary_idx],
        day=int(day),
        start=block.start,
        end=block.start + primary_session.duration_minutes,
        room_code=room_code,
    )
    for p_idx in partner_indices:
        p_place = updated[p_idx]
        p_sess = sessions[normalize_key(p_place.session_code)]
        p_room = room_map.get(normalize_key(p_place.session_code), p_place.room_code)
        updated[p_idx] = replace(
            p_place,
            day=int(day),
            start=block.start,
            end=block.start + p_sess.duration_minutes,
            room_code=p_room,
        )
    new_placements = _sort_placements(updated)
    report = validate(data, new_placements)
    return AdjustResult(placements=new_placements, report=report)


def _resolve_block(data: ImportData, start_block: str):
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
    return block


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

    block = _resolve_block(data, start_block)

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


def move_lab_pair(
    data: ImportData,
    placements: tuple[Placement, ...],
    *,
    session_code: str,
    occurrence: int = 0,
    day: int,
    primary_start_block: str,
    partner_start_block: str,
    room_code: str,
) -> AdjustResult:
    """Move both members of a lab pair atomically to one half-day and room, then re-validate."""
    sessions = {normalize_key(s.code): s for s in data.sessions}
    primary_session = sessions.get(normalize_key(session_code))
    if primary_session is None:
        raise ValueError(f"Unknown session '{session_code}'.")

    primary_idx = _find_placement_index(placements, session_code, occurrence)
    partner_idx = find_pair_partner_index(data, placements, session_code, occurrence)
    if partner_idx is None:
        raise ValueError(f"Session '{session_code}' is not part of a 2-session lab pair.")

    partner_placement = placements[partner_idx]
    partner_session = sessions[normalize_key(partner_placement.session_code)]

    p_block = _resolve_block(data, primary_start_block)
    q_block = _resolve_block(data, partner_start_block)

    updated = list(placements)
    updated[primary_idx] = replace(
        updated[primary_idx],
        day=int(day),
        start=p_block.start,
        end=p_block.start + primary_session.duration_minutes,
        room_code=room_code,
    )
    updated[partner_idx] = replace(
        updated[partner_idx],
        day=int(day),
        start=q_block.start,
        end=q_block.start + partner_session.duration_minutes,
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
