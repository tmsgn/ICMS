"""Shared hard-rule helpers used by both the solver and the validator."""

from __future__ import annotations

from collections import defaultdict

from .keys import normalize_key
from .models import ReservedSlot, Room, Section, Session, Settings, Teacher, TimeBlock

DAY_NAMES = {
    1: "Monday",
    2: "Tuesday",
    3: "Wednesday",
    4: "Thursday",
    5: "Friday",
    6: "Saturday",
    7: "Sunday",
}


def day_name(day: int) -> str:
    return DAY_NAMES.get(day, f"Day {day}")


def room_fits(room: Room, session: Session) -> bool:
    """Capacity, type (any of room's effective types) and every required feature must match."""
    if room.capacity < session.min_capacity:
        return False
    req_type = normalize_key(session.required_room_type)
    room_types = {normalize_key(t) for t in room.effective_room_types}
    if req_type not in room_types:
        return False
    available = {normalize_key(feature) for feature in room.features}
    return all(normalize_key(feature) in available for feature in session.required_features)


def booked_teachers(session: Session) -> tuple[str, ...]:
    """Teachers actually booked (hard-clashed & workload-counted) for a session."""
    return session.effective_booked_teachers()


def parallel_lab_key(session: Session) -> str:
    """Normalized-trimmed parallel_lab_key string (empty if not part of a parallel lab)."""
    return (getattr(session, "parallel_lab_key", "") or "").strip()


def section_reserved_overlaps(
    section: Section, day: int, start: int, end: int
) -> list[ReservedSlot]:
    """Return all reserved slots on ``section`` overlapping ``(day, start, end)``."""
    slots = getattr(section, "reserved_slots", ()) or ()
    return [
        slot
        for slot in slots
        if int(slot.day) == int(day) and start < slot.end and slot.start < end
    ]


def teacher_allows(teacher: Teacher, day: int, start: int, end: int) -> bool:
    if day not in teacher.available_days:
        return False
    if teacher.available_from is not None and start < teacher.available_from:
        return False
    if teacher.available_to is not None and end > teacher.available_to:
        return False
    return True


def window_starts(blocks: tuple[TimeBlock, ...], count: int) -> list[int]:
    """Indices of full block lists where ``count`` teaching blocks touch.

    A lunch block can never be inside the window, because the block must be a
    teaching block and each next block must start exactly when the previous ends.
    """
    starts: list[int] = []
    for index, block in enumerate(blocks):
        if block.kind != "teaching":
            continue
        chunk = blocks[index : index + count]
        if len(chunk) != count:
            continue
        if any(item.kind != "teaching" for item in chunk):
            continue
        if all(
            left.end == right.start for left, right in zip(chunk, chunk[1:])
        ):
            starts.append(index)
    return starts


def half_days(blocks: tuple[TimeBlock, ...]) -> list[list[int]]:
    """Split teaching-block indices into half-days separated by lunch."""
    halves: list[list[int]] = [[]]
    for index, block in enumerate(blocks):
        if block.kind == "lunch":
            halves.append([])
        else:
            halves[-1].append(index)
    return [half for half in halves if half]


def bands(blocks: tuple[TimeBlock, ...], band_mode: bool) -> list[tuple[int, ...]]:
    """Teaching-block index groups forming one band; never spans lunch.

    Without band_mode every period is its own band.  With band_mode, consecutive
    teaching blocks sharing a ``band`` number in one half-day form one band.
    """
    result: list[tuple[int, ...]] = []
    for half in half_days(blocks):
        if not band_mode:
            result.extend((index,) for index in half)
            continue
        current: list[int] = []
        current_band: int | None = None
        for index in half:
            band = blocks[index].band
            if band != current_band and current:
                result.append(tuple(current))
                current = []
            current.append(index)
            current_band = band
        if current:
            result.append(tuple(current))
    return result


def band_starts(blocks: tuple[TimeBlock, ...], band_mode: bool) -> set[int]:
    """First block index of every band (the only legal session starts in band_mode)."""
    return {group[0] for group in bands(blocks, band_mode)}


def allowed_lengths(blocks: tuple[TimeBlock, ...], band_mode: bool) -> list[int]:
    """Session lengths (in periods) that fit a whole run of consecutive bands in one half-day."""
    lengths: set[int] = set()
    for half in half_days(blocks):
        band_list = _bands_in_half(blocks, half, band_mode)
        sizes = [len(group) for group in band_list]
        for start in range(len(sizes)):
            total = 0
            for end in range(start, len(sizes)):
                total += sizes[end]
                lengths.add(total)
    return sorted(lengths)


def _bands_in_half(
    blocks: tuple[TimeBlock, ...], half: list[int], band_mode: bool
) -> list[tuple[int, ...]]:
    if not band_mode:
        return [(index,) for index in half]
    groups: list[tuple[int, ...]] = []
    current: list[int] = []
    current_band: int | None = None
    for index in half:
        band = blocks[index].band
        if band != current_band and current:
            groups.append(tuple(current))
            current = []
        current.append(index)
        current_band = band
    if current:
        groups.append(tuple(current))
    return groups


def band_aligned(
    blocks: tuple[TimeBlock, ...], start_index: int, count: int, band_mode: bool
) -> bool:
    """True if [start_index, start_index+count) covers whole consecutive bands in one half-day."""
    if not band_mode:
        return True
    if start_index < 0 or count <= 0 or start_index + count > len(blocks):
        return False
    span = list(range(start_index, start_index + count))
    # never across lunch
    if any(blocks[i].kind != "teaching" for i in span):
        return False
    for group in bands(blocks, band_mode):
        g = set(group)
        if g & set(span) and not g.issubset(set(span)):
            return False
    # find half-day containing span start; span must not leave it
    for half in half_days(blocks):
        if start_index in half:
            return set(span).issubset(set(half))
    return False


def window_band_ok(
    blocks: tuple[TimeBlock, ...],
    start_index: int,
    count: int,
    settings: Settings,
) -> bool:
    """Return True if ``[start_index, start_index+count)`` satisfies term band settings.

    - Never crosses a lunch block (must stay inside one half-day).
    - When ``band_mode`` is False: always True (contiguity checked separately).
    - When ``band_mode`` is True:
      * If ``count == 1`` and ``settings.allow_single_period_in_band_mode``: True.
      * If ``settings.allow_cross_band_sessions``: True (still never crosses lunch).
      * Otherwise: must satisfy strict ``band_aligned(blocks, start_index, count, True)``.
    """
    if not getattr(settings, "band_mode", False):
        return True
    if start_index < 0 or count <= 0 or start_index + count > len(blocks):
        return False
    span = range(start_index, start_index + count)
    if any(blocks[i].kind != "teaching" for i in span):
        return False
    span_set = set(span)
    in_one_half = any(start_index in half and span_set.issubset(set(half)) for half in half_days(blocks))
    if not in_one_half:
        return False
    if count == 1 and getattr(settings, "allow_single_period_in_band_mode", True):
        return True
    if getattr(settings, "allow_cross_band_sessions", False):
        return True
    return band_aligned(blocks, start_index, count, True)


def occupied_group_keys(session: Session) -> tuple[str, ...]:
    """``SE-3A G1`` style keys; a whole-section session occupies both groups."""
    return session.occupied_groups()


def group_capacity(data_blocks: tuple[TimeBlock, ...], working_days: int) -> int:
    teaching = sum(1 for block in data_blocks if block.kind == "teaching")
    return teaching * working_days


def half_of_block(blocks: tuple[TimeBlock, ...], index: int) -> int:
    """Which half-day a block index sits in (split by lunch)."""
    half = 0
    for i, block in enumerate(blocks):
        if i == index:
            return half
        if block.kind == "lunch":
            half += 1
    return half


def pair_key(session: Session) -> str:
    return session.pair_key.strip()


def group_day_metrics(data, placements) -> dict:
    """Stage 8 group-day metrics (not violations).

    Group-days = (student group, working day) pairs with at least one period.
    Returns average periods per group-day, number of group-days with more than
    8 periods, number of days where a group starts after the first band, and
    average last-period index per group-day.
    """
    sessions = {normalize_key(session.code): session for session in data.sessions}
    blocks = data.time_blocks
    teaching = [i for i, block in enumerate(blocks) if block.kind == "teaching"]
    position = {index: pos for pos, index in enumerate(teaching)}
    start_to_index = {
        blocks[index].start: index for index in teaching
    }
    first_band_index = min(position.values(), default=0)
    per_group_day: dict[tuple[str, int], set[int]] = {}
    for placement in placements:
        session = sessions.get(normalize_key(placement.session_code))
        if session is None:
            continue
        start_index = start_to_index.get(placement.start)
        if start_index is None or start_index not in position:
            continue
        for group in session.occupied_groups():
            key = (group, placement.day)
            slots = per_group_day.setdefault(key, set())
            slots.update(
                position[i]
                for i in range(start_index, start_index + session.consecutive_periods)
                if i in position
            )
    group_days = [slots for slots in per_group_day.values() if slots]
    count = len(group_days)
    total_periods = sum(len(slots) for slots in group_days)
    over_8 = sum(1 for slots in group_days if len(slots) > 8)
    starts_after_first = sum(1 for slots in group_days if min(slots) > first_band_index)
    avg_last = sum(max(slots) for slots in group_days) / count if count else 0.0
    return {
        "group_days": count,
        "average_periods_per_group_day": (total_periods / count) if count else 0.0,
        "group_days_over_8_periods": over_8,
        "days_starting_after_first_band": starts_after_first,
        # Stage 11 start-early metrics: L = teaching periods before first occupied.
        "total_leading_empty_periods": sum(min(slots) for slots in group_days),
        "group_days_with_L_gt_0": sum(1 for slots in group_days if min(slots) > 0),
        "group_days_with_L_5": sum(1 for slots in group_days if min(slots) == 5),
        "average_last_period_index": avg_last,
        **afternoon_metrics(data, placements),
        **lab_half_day_metrics(data, placements),
    }


def afternoon_metrics(data, placements) -> dict:
    """Stage 9: afternoon (after-lunch) NON-LAB metrics (not violations).

    A = number of non-lab sessions in the afternoon half-day. Counts lecture,
    tutorial, lec_tut; whole-section for both groups; combined once per group;
    labs + lab pairs excluded. Average afternoon periods per group-day counts
    non-lab afternoon periods. `groups_with_2plus_afternoon` lists groups that
    still have a group-day with A>=2, with their total weekly periods.
    """
    sessions = {normalize_key(session.code): session for session in data.sessions}
    blocks = data.time_blocks
    teaching = [i for i, block in enumerate(blocks) if block.kind == "teaching"]
    position = {index: pos for pos, index in enumerate(teaching)}
    start_to_index = {blocks[index].start: index for index in teaching}

    def half_of(block_index: int) -> int:
        return half_of_block(blocks, block_index)

    group_days: set[tuple[str, int]] = set()  # any period
    aft_sessions: dict[tuple[str, int], int] = defaultdict(int)
    aft_periods: dict[tuple[str, int], int] = defaultdict(int)
    weekly_periods: dict[str, int] = defaultdict(int)
    for placement in placements:
        session = sessions.get(normalize_key(placement.session_code))
        if session is None:
            continue
        start_index = start_to_index.get(placement.start)
        if start_index is None:
            continue
        groups = session.occupied_groups()
        for group in groups:
            group_days.add((group, placement.day))
            weekly_periods[group] += session.consecutive_periods
        if is_lab_session(session):
            continue  # labs + lab pairs + practicals not counted
        is_afternoon = half_of(start_index) >= 1
        for group in groups:
            if is_afternoon:
                aft_sessions[(group, placement.day)] += 1
                aft_periods[(group, placement.day)] += session.consecutive_periods
    total_group_days = len(group_days)
    aft_session_values = [aft_sessions.get(key, 0) for key in group_days]
    aft_period_values = [aft_periods.get(key, 0) for key in group_days]
    groups_2plus = sorted(
        {group for (group, _day), count in aft_sessions.items() if count >= 2}
    )
    total_aft_periods = sum(aft_periods.values())
    return {
        "group_days_with_2plus_afternoon_nonlab": sum(1 for v in aft_session_values if v >= 2),
        "group_days_with_exactly_1_afternoon_nonlab": sum(1 for v in aft_session_values if v == 1),
        "average_afternoon_periods_per_group_day": (
            total_aft_periods / total_group_days if total_group_days else 0.0
        ),
        "groups_with_2plus_afternoon": [
            {"group": group, "weekly_periods": weekly_periods.get(group, 0)}
            for group in groups_2plus
        ],
    }


def rooms_per_section(data, placements) -> list[dict]:
    """Stage 8 metric: distinct NON-LAB rooms used per section.

    Lab sessions and combined sessions (more than one section) are NOT counted,
    matching the home-room objective. Returns one row per section.
    """
    sessions = {normalize_key(session.code): session for session in data.sessions}
    per_section: dict[str, set[str]] = {
        normalize_key(code): set() for code in data.sections
    }
    for placement in placements:
        session = sessions.get(normalize_key(placement.session_code))
        if session is None:
            continue
        if is_lab_session(session):
            continue
        if len(session.section_codes) != 1:
            continue
        key = normalize_key(session.section_codes[0])
        if key in per_section:
            per_section[key].add(normalize_key(placement.room_code))
    rows: list[dict] = []
    for section in sorted(data.sections.values(), key=lambda item: item.code):
        rooms = sorted(per_section.get(normalize_key(section.code), set()))
        home = section.home_room
        eff_homes = section.effective_home_rooms
        eff_home_keys = {normalize_key(h) for h in eff_homes}
        rows.append(
            {
                "section": section.code,
                "display_name": section.display_name or section.code,
                "rooms": rooms,
                "distinct_rooms": len(rooms),
                "home_room": (eff_homes[0] if eff_homes else (home or None)),
                "home_rooms": list(eff_homes),
                "uses_home_room": bool(eff_home_keys) and any(h in rooms for h in eff_home_keys),
            }
        )
    return rows


def room_churn_metrics(data, placements) -> dict[str, int]:
    """Compute soft room-stability metrics for single-section non-lab sessions.

    Counts:
    - ``non_home_room_sessions``: placed single-section non-lab occurrences
      whose assigned room differs from ``section.home_room`` (when set).
    - ``mid_half_day_room_switches``: consecutive back-to-back non-lab
      occurrences for the same section (or student group if group-scoped) in the
      same day and half-day that use different rooms.
    """
    sessions = {normalize_key(session.code): session for session in data.sessions}
    blocks = data.time_blocks
    start_to_index = {
        blocks[index].start: index
        for index, block in enumerate(blocks)
        if block.kind == "teaching"
    }

    non_home = 0
    has_group_nonlab: set[str] = set()
    for session in data.sessions:
        if not is_lab_session(session) and len(session.section_codes) == 1:
            if session.scope != "whole_section":
                has_group_nonlab.add(normalize_key(session.section_codes[0]))

    per_stream_half: dict[tuple[str, int, int], list] = defaultdict(list)
    for placement in placements:
        session = sessions.get(normalize_key(placement.session_code))
        if session is None or is_lab_session(session):
            continue
        if len(session.section_codes) != 1:
            continue
        section_key = normalize_key(session.section_codes[0])
        section = data.sections.get(section_key)
        if section is not None:
            home_keys = {normalize_key(h) for h in section.effective_home_rooms}
            if home_keys and normalize_key(placement.room_code) not in home_keys:
                non_home += 1
        start_index = start_to_index.get(placement.start)
        if start_index is None:
            continue
        half = half_of_block(blocks, start_index)
        if section_key in has_group_nonlab:
            for group in occupied_group_keys(session):
                per_stream_half[(normalize_key(group), placement.day, half)].append(placement)
        else:
            per_stream_half[(section_key, placement.day, half)].append(placement)

    switches = 0
    for group_placements in per_stream_half.values():
        group_placements.sort(key=lambda item: item.start)
        for prev, curr in zip(group_placements, group_placements[1:]):
            if prev.end == curr.start and normalize_key(prev.room_code) != normalize_key(curr.room_code):
                switches += 1

    return {
        "non_home_room_sessions": non_home,
        "mid_half_day_room_switches": switches,
    }



def is_lab_session(session: Session) -> bool:
    """Scheduled lab/practical sessions (not lectures/tutorials/lec_tut)."""
    return session.session_type.casefold() in {"lab", "prac", "practical"}


def paired_lab_keys(data) -> set[str]:
    """Normalized pair_key values that form a valid two-session lab pair."""
    counts: dict[str, int] = defaultdict(int)
    for session in data.sessions:
        key = (getattr(session, "pair_key", "") or "").strip()
        if key and is_lab_session(session):
            counts[normalize_key(key)] += 1
    return {key for key, count in counts.items() if count == 2}


def lab_block_key(session: Session, paired_keys: set[str]) -> str:
    """One lab BLOCK identity: pair_key for a pair, else unique session."""
    key = (getattr(session, "pair_key", "") or "").strip()
    if key and normalize_key(key) in paired_keys:
        return f"pair:{normalize_key(key)}"
    return f"session:{normalize_key(session.code)}"


def group_lab_block_counts(data) -> dict[tuple[str, str], int]:
    """Total lab blocks per (section_key, group_code) where group_code is 'G1' or 'G2'.

    - A whole-section lab counts for both (sec, G1) and (sec, G2).
    - A G1-only lab counts only for (sec, G1); a G2-only lab counts only for (sec, G2).
    - A lab pair contributes 1 block to each member's group (deduplicated per group).
    """
    paired = paired_lab_keys(data)
    section_keys = {normalize_key(code) for code in data.sections}
    counts: dict[tuple[str, str], int] = defaultdict(int)
    seen_group_pairs: set[tuple[str, str, str]] = set()
    for session in data.sessions:
        if not is_lab_session(session):
            continue
        key = (getattr(session, "pair_key", "") or "").strip()
        pair_id = normalize_key(key) if (key and normalize_key(key) in paired) else ""
        groups = ("G1", "G2") if session.scope == "whole_section" else ((session.group or "G1").upper(),)
        factor = 1 if pair_id else max(1, int(session.weekly_frequency))
        for section_code in session.section_codes:
            section_key = normalize_key(section_code)
            if section_key not in section_keys:
                continue
            for grp in groups:
                if pair_id:
                    seen_key = (section_key, grp, pair_id)
                    if seen_key in seen_group_pairs:
                        continue
                    seen_group_pairs.add(seen_key)
                counts[(section_key, grp)] += factor
    return dict(counts)


def section_lab_block_counts(data) -> dict[str, int]:
    """Peak lab block count across groups (G1 / G2) for each section."""
    per_sec: dict[str, int] = {}
    for (section_key, _grp), count in group_lab_block_counts(data).items():
        if count > per_sec.get(section_key, 0):
            per_sec[section_key] = count
    return per_sec


def total_half_days(data) -> int:
    """Stage 12: working days x 2 (morning before lunch, afternoon after lunch)."""
    return max(1, len(data.settings.working_days)) * 2


def _start_index_map(data) -> dict[int, int]:
    return {
        block.start: index
        for index, block in enumerate(data.time_blocks)
        if block.kind == "teaching"
    }


def group_lab_half_day_blocks(data, placements) -> set[tuple[str, str, int, int, str]]:
    """(section_key, group_code, day, half, block_key) for every scheduled lab block.

    Whole-section labs occupy both ``G1`` and ``G2``. Group-scoped labs occupy
    only their own group (``G1`` or ``G2``).
    """
    sessions = {normalize_key(session.code): session for session in data.sessions}
    start_to_index = _start_index_map(data)
    paired = paired_lab_keys(data)
    section_keys = {normalize_key(code) for code in data.sections}
    result: set[tuple[str, str, int, int, str]] = set()
    for placement in placements:
        session = sessions.get(normalize_key(placement.session_code))
        if session is None or not is_lab_session(session):
            continue
        start_index = start_to_index.get(placement.start)
        if start_index is None:
            continue
        half = half_of_block(data.time_blocks, start_index)
        block_key = lab_block_key(session, paired)
        groups = ("G1", "G2") if session.scope == "whole_section" else ((session.group or "G1").upper(),)
        for section_code in session.section_codes:
            section_key = normalize_key(section_code)
            if section_key in section_keys:
                for grp in groups:
                    result.add((section_key, grp, placement.day, half, block_key))
    return result


def lab_half_day_blocks(data, placements) -> set[tuple[str, int, int, str]]:
    """(section_key, day, half, block_key) for every scheduled lab block."""
    return {
        (section_key, day, half, block_key)
        for section_key, _grp, day, half, block_key in group_lab_half_day_blocks(data, placements)
    }


def lab_half_day_metrics(data, placements) -> dict[str, int]:
    """Metrics for section half-days containing lab blocks (conflicts counted per student group)."""
    per_group: dict[tuple[str, str, int, int], set[str]] = defaultdict(set)
    sec_halfs: set[tuple[str, int, int]] = set()
    for section_key, grp, day, half, block_key in group_lab_half_day_blocks(data, placements):
        per_group[(section_key, grp, day, half)].add(block_key)
        sec_halfs.add((section_key, day, half))
    conflict_sec_halfs = {
        (section_key, day, half)
        for (section_key, _grp, day, half), keys in per_group.items()
        if len(keys) > 1
    }
    return {
        "section_half_days_with_multiple_lab_blocks": len(conflict_sec_halfs),
        "section_half_days_with_lab_block": len(sec_halfs),
    }


def lab_mix_details(data, placements) -> list[dict[str, object]]:
    """Section half-days where at least one student group (G1 or G2) has >1 lab block."""
    per_group: dict[tuple[str, str, int, int], set[str]] = defaultdict(set)
    for section_key, grp, day, half, block_key in group_lab_half_day_blocks(data, placements):
        per_group[(section_key, grp, day, half)].add(block_key)
    by_sec_half: dict[tuple[str, int, int], tuple[list[str], set[str], int]] = {}
    for (section_key, grp, day, half), keys in sorted(per_group.items()):
        if len(keys) <= 1:
            continue
        sh_key = (section_key, day, half)
        if sh_key not in by_sec_half:
            by_sec_half[sh_key] = ([], set(), 0)
        grps, union_keys, max_count = by_sec_half[sh_key]
        grps.append(grp)
        union_keys.update(keys)
        by_sec_half[sh_key] = (grps, union_keys, max(max_count, len(keys)))
    details: list[dict[str, object]] = []
    for (section_key, day, half), (grps, union_keys, max_count) in sorted(by_sec_half.items()):
        section = data.sections.get(section_key)
        details.append({
            "section": section.code if section else section_key,
            "groups": sorted(grps),
            "day": day,
            "day_name": day_name(day),
            "half_day": "afternoon" if half >= 1 else "morning",
            "lab_blocks": max_count,
            "block_keys": sorted(union_keys),
        })
    return details

