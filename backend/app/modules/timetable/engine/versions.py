"""Pure version comparison, duplicate detection, and 10-version cap logic."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .keys import normalize_key
from .models import ImportData, Placement
from .rules import group_day_metrics, room_churn_metrics, rooms_per_section

MAX_KEPT_VERSIONS = 10


@dataclass(frozen=True)
class VersionCandidate:
    """Minimal version descriptor for duplicate checks and eviction."""

    version_id: int
    objective: float
    placements: tuple[Placement, ...]
    protected: bool = False  # e.g. published or currently selected


def version_key(placement: Placement) -> tuple[str, int, int]:
    """Identity key for placement comparison: occurrence and room changes ignored."""
    return (normalize_key(placement.session_code), placement.day, placement.start)


def count_changed_placements(
    previous: tuple[Placement, ...], new: tuple[Placement, ...]
) -> int:
    """Count placements in ``previous`` whose (session, day, start) is not in ``new``."""
    new_keys = {version_key(placement) for placement in new}
    return sum(1 for placement in previous if version_key(placement) not in new_keys)


def changed_percent(count: int, total: int) -> float:
    return round(count / total * 100.0, 2) if total else 0.0


def find_duplicate_version(
    existing: tuple[VersionCandidate, ...] | list[VersionCandidate],
    placements: tuple[Placement, ...],
) -> int | None:
    """Return the version_id of an existing version with identical placements, or None."""
    for candidate in existing:
        if count_changed_placements(candidate.placements, placements) == 0:
            return candidate.version_id
    return None


def select_version_to_drop(
    versions: tuple[VersionCandidate, ...] | list[VersionCandidate],
    *,
    max_versions: int = MAX_KEPT_VERSIONS,
) -> int | None:
    """Return the version_id to drop when over ``max_versions``, or None.

    Drops the worst-objective (highest objective) non-protected version.
    """
    if len(versions) <= max_versions:
        return None
    droppable = [v for v in versions if not v.protected]
    if not droppable:
        return None
    worst = max(droppable, key=lambda v: (v.objective, v.version_id))
    return worst.version_id


def total_gaps(data: ImportData, placements: tuple[Placement, ...]) -> int:
    """Total idle teaching periods inside occupied student group-days."""
    sessions = {normalize_key(session.code): session for session in data.sessions}
    teaching = [
        index for index, block in enumerate(data.time_blocks) if block.kind == "teaching"
    ]
    position = {index: pos for pos, index in enumerate(teaching)}
    start_to_index = {data.time_blocks[index].start: index for index in teaching}
    per_group_day: dict[tuple[str, int], set[int]] = defaultdict(set)
    for placement in placements:
        session = sessions.get(normalize_key(placement.session_code))
        if session is None:
            continue
        start_index = start_to_index.get(placement.start)
        if start_index is None:
            continue
        for group in session.occupied_groups():
            per_group_day[(group, placement.day)].update(
                range(
                    position[start_index],
                    position[start_index] + session.consecutive_periods,
                )
            )
    return sum((max(slots) - min(slots) + 1) - len(slots) for slots in per_group_day.values() if slots)


def version_metrics(
    data: ImportData, placements: tuple[Placement, ...]
) -> dict[str, object]:
    """Compute quality and completeness summary metrics for one timetable version."""
    group_metrics = group_day_metrics(data, placements)
    rooms = rooms_per_section(data, placements)
    churn = room_churn_metrics(data, placements)

    sessions_by_key = {normalize_key(s.code): s for s in data.sessions}
    required_sessions = sum(s.weekly_frequency for s in data.sessions)
    required_periods = sum(s.weekly_periods for s in data.sessions)
    placed_keys: set[tuple[str, int]] = set()
    for p in placements:
        sk = normalize_key(p.session_code)
        sess = sessions_by_key.get(sk)
        if sess is not None and 0 <= p.occurrence < sess.weekly_frequency:
            placed_keys.add((sk, p.occurrence))
    scheduled_sessions = len(placed_keys)
    unplaced_sessions = max(0, required_sessions - scheduled_sessions)
    scheduled_periods = sum(
        sessions_by_key[sk].consecutive_periods for sk, _occ in placed_keys
    )

    return {
        "required_sessions": required_sessions,
        "scheduled_sessions": scheduled_sessions,
        "unplaced_sessions": unplaced_sessions,
        "required_periods": required_periods,
        "scheduled_periods": scheduled_periods,
        "group_days_over_8_periods": group_metrics["group_days_over_8_periods"],
        "days_starting_after_first_band": group_metrics["days_starting_after_first_band"],
        "group_days_with_L_5": group_metrics["group_days_with_L_5"],
        "total_gaps": total_gaps(data, placements),
        "total_leading_empty_periods": group_metrics["total_leading_empty_periods"],
        "group_days_with_2plus_afternoon_nonlab": group_metrics[
            "group_days_with_2plus_afternoon_nonlab"
        ],
        "group_days_with_exactly_1_afternoon_nonlab": group_metrics[
            "group_days_with_exactly_1_afternoon_nonlab"
        ],
        "sections_using_more_than_one_room": sum(
            1 for row in rooms if row["distinct_rooms"] > 1
        ),
        "non_home_room_sessions": churn["non_home_room_sessions"],
        "mid_half_day_room_switches": churn["mid_half_day_room_switches"],
        "section_half_days_with_multiple_lab_blocks": group_metrics[
            "section_half_days_with_multiple_lab_blocks"
        ],
        "rooms_per_section": rooms,
    }
