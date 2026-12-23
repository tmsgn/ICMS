"""Fast incremental feasibility checker for interactive drag-and-drop scheduling.

Pure Python (zero FastAPI / SQLAlchemy imports). Evaluates only the rules
touching the moved session (or lab pair) using O(1) precomputed indices over
the remaining placements, while staying 100% equivalent to ``validator.validate``.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from .adjust import (
    _find_placement_index,
    find_pair_partner_index,
    find_parallel_lab_partner_indices,
    swap_sessions,
)
from .keys import normalize_key
from .models import ImportData, Placement, Room, Session, TimeBlock
from .rules import (
    band_aligned,
    booked_teachers,
    day_name,
    half_of_block,
    is_lab_session,
    lab_block_key,
    occupied_group_keys,
    paired_lab_keys,
    room_fits,
    section_reserved_overlaps,
    window_band_ok,
)


@dataclass(frozen=True)
class BlockingReason:
    kind: str
    message: str


@dataclass(frozen=True)
class QualityDelta:
    idle_periods_delta: int
    long_days_delta: int
    room_changes_delta: int
    leaves_home_room: bool
    uses_home_room: bool
    summary: tuple[str, ...]


@dataclass(frozen=True)
class ValidRoomOption:
    room_code: str
    is_home_room: bool
    is_current_room: bool
    quality_delta: QualityDelta


@dataclass(frozen=True)
class SwapCandidate:
    session_code: str
    occurrence: int
    day: int
    start: int
    end: int
    room_code: str
    quality_delta: QualityDelta


@dataclass(frozen=True)
class SlotFeasibility:
    day: int
    start_block: str
    start_minute: int
    end_minute: int
    primary_start_block: str
    partner_start_block: str | None
    partner_start_minute: int | None
    partner_end_minute: int | None
    is_current: bool
    valid: bool
    valid_rooms: tuple[ValidRoomOption, ...]
    blocking_reasons: tuple[BlockingReason, ...]
    swap_candidates: tuple[SwapCandidate, ...]


@dataclass(frozen=True)
class FeasibilityResult:
    session_code: str
    occurrence: int
    is_lab_pair: bool
    partner_session_code: str | None
    partner_occurrence: int | None
    is_combined: bool
    section_codes: tuple[str, ...]
    teachers: tuple[str, ...]
    slots: tuple[SlotFeasibility, ...]
    has_any_valid_move: bool
    has_any_valid_swap: bool
    blocking_summary: tuple[tuple[str, int], ...]


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and b_start < a_end


def _check_window(
    blocks: tuple[TimeBlock, ...],
    start_idx: int,
    count: int,
    duration_minutes: int,
    lunch_blocks: tuple[TimeBlock, ...],
    band_mode: bool,
    *,
    allow_single_period_in_band_mode: bool = True,
    allow_cross_band_sessions: bool = False,
) -> tuple[list[BlockingReason], int, int]:
    """Check lunch, block contiguity, and band alignment for a single session window."""
    reasons: list[BlockingReason] = []
    block = blocks[start_idx]
    start = block.start
    end = start + duration_minutes

    for lb in lunch_blocks:
        if _overlap(start, end, lb.start, lb.end):
            reasons.append(
                BlockingReason(
                    "lunch",
                    f"Overlaps the lunch break ({_hhmm(lb.start)}-{_hhmm(lb.end)}).",
                )
            )
            break

    chunk = blocks[start_idx : start_idx + count]
    block_ok = True
    if len(chunk) != count:
        reasons.append(
            BlockingReason(
                "block",
                f"Needs {count} consecutive periods; only {len(chunk)} remaining here.",
            )
        )
        block_ok = False
    elif any(b.kind != "teaching" for b in chunk):
        reasons.append(
            BlockingReason(
                "block",
                f"Needs {count} consecutive teaching periods without crossing the lunch break.",
            )
        )
        block_ok = False
    elif not all(l.end == r.start for l, r in zip(chunk, chunk[1:])):
        reasons.append(
            BlockingReason("block", "Spans teaching periods that are not contiguous.")
        )
        block_ok = False
    elif end > chunk[-1].end:
        reasons.append(
            BlockingReason("block", "Does not fit inside the available teaching periods.")
        )
        block_ok = False

    if band_mode and block_ok:
        from types import SimpleNamespace

        pseudo_settings = SimpleNamespace(
            band_mode=True,
            allow_single_period_in_band_mode=allow_single_period_in_band_mode,
            allow_cross_band_sessions=allow_cross_band_sessions,
        )
        if not window_band_ok(blocks, start_idx, count, pseudo_settings):  # type: ignore[arg-type]
            allowed_codes = [
                blocks[i].code
                for i, b in enumerate(blocks)
                if b.kind == "teaching"
                and window_band_ok(blocks, i, count, pseudo_settings)  # type: ignore[arg-type]
            ]
            if allowed_codes:
                starts_txt = (
                    " or ".join(allowed_codes)
                    if len(allowed_codes) <= 2
                    else ", ".join(allowed_codes[:-1]) + f", or {allowed_codes[-1]}"
                )
                band_msg = f"{count}-period sessions must start at {starts_txt}."
            else:
                band_msg = f"No teaching band fits a {count}-period session here."
            reasons.append(BlockingReason("band", band_msg))

    return reasons, start, end


def resolve_pair_window(
    blocks: tuple[TimeBlock, ...],
    clicked_idx: int,
    primary: Session,
    partner: Session,
    lunch_blocks: tuple[TimeBlock, ...],
    band_mode: bool,
    *,
    allow_single_period_in_band_mode: bool = True,
    allow_cross_band_sessions: bool = False,
) -> tuple[int | None, int | None, list[BlockingReason]]:
    """Map a drop slot ``clicked_idx`` to a back-to-back same-half-day (primary_idx, partner_idx).

    Tries all four canonical back-to-back alignments inside the same half-day so
    dropping EITHER G1 or G2 onto EITHER band cell of the pair places both cleanly:
      1. primary at clicked_idx, partner immediately after
      2. primary at clicked_idx, partner immediately before
      3. partner at clicked_idx, primary immediately after
      4. partner at clicked_idx, primary immediately before
    """
    n = len(blocks)
    p_cnt = primary.consecutive_periods
    q_cnt = partner.consecutive_periods
    clicked_half = half_of_block(blocks, clicked_idx)

    candidates = [
        (clicked_idx, clicked_idx + p_cnt),
        (clicked_idx, clicked_idx - q_cnt),
        (clicked_idx + q_cnt, clicked_idx),
        (clicked_idx - p_cnt, clicked_idx),
    ]

    first_failure_reasons: list[BlockingReason] | None = None
    for p_idx, q_idx in candidates:
        if p_idx < 0 or q_idx < 0 or p_idx >= n or q_idx >= n:
            continue
        if blocks[p_idx].kind != "teaching" or blocks[q_idx].kind != "teaching":
            continue
        if half_of_block(blocks, p_idx) != clicked_half or half_of_block(blocks, q_idx) != clicked_half:
            continue
        r_p, p_start, p_end = _check_window(
            blocks,
            p_idx,
            p_cnt,
            primary.duration_minutes,
            lunch_blocks,
            band_mode,
            allow_single_period_in_band_mode=allow_single_period_in_band_mode,
            allow_cross_band_sessions=allow_cross_band_sessions,
        )
        r_q, q_start, q_end = _check_window(
            blocks,
            q_idx,
            q_cnt,
            partner.duration_minutes,
            lunch_blocks,
            band_mode,
            allow_single_period_in_band_mode=allow_single_period_in_band_mode,
            allow_cross_band_sessions=allow_cross_band_sessions,
        )
        back_to_back = p_end == q_start or q_end == p_start
        combined = r_p + r_q
        if not back_to_back:
            combined.append(BlockingReason("pair", "Lab pair must be back-to-back with no gap."))
        if not combined:
            return p_idx, q_idx, []
        if first_failure_reasons is None:
            first_failure_reasons = combined

    if first_failure_reasons is not None:
        return None, None, first_failure_reasons
    return (
        None,
        None,
        [
            BlockingReason(
                "block",
                f"Both lab groups ({p_cnt + q_cnt} periods total) cannot fit back-to-back in this half-day.",
            )
        ],
    )


class _ScheduleIndex:
    """Precomputed O(1) lookup structures over remaining placements (excluding moved unit)."""

    def __init__(
        self,
        data: ImportData,
        placements: tuple[Placement, ...],
        excluded_indices: frozenset[int],
    ) -> None:
        self.data = data
        self.blocks = data.time_blocks
        self.working_days = frozenset(data.settings.working_days)
        self.lunch_blocks = tuple(b for b in self.blocks if b.kind == "lunch")
        self.sessions_by_key = {normalize_key(s.code): s for s in data.sessions}
        self.teaching_indices = [i for i, b in enumerate(self.blocks) if b.kind == "teaching"]
        self.block_pos = {idx: pos for pos, idx in enumerate(self.teaching_indices)}
        self.start_to_block_idx = {self.blocks[i].start: i for i in self.teaching_indices}
        self.paired_keys = paired_lab_keys(data)
        self.section_keys = frozenset(normalize_key(c) for c in data.sections)

        # Indices over remaining placements
        self.teacher_slots: dict[tuple[str, int], list[tuple[int, int, Placement, Session]]] = defaultdict(list)
        self.room_slots: dict[tuple[str, int], list[tuple[int, int, Placement, Session]]] = defaultdict(list)
        self.group_slots: dict[tuple[str, int], list[tuple[int, int, Placement, Session]]] = defaultdict(list)
        self.teacher_day_minutes: dict[tuple[str, int], int] = defaultdict(int)
        self.teacher_week_minutes: dict[str, int] = defaultdict(int)
        self.other_session_days: dict[str, set[int]] = defaultdict(set)
        self.group_half_labs: dict[tuple[str, str, int, int], set[str]] = defaultdict(set)
        self.external_room_slots: dict[tuple[str, int], list[object]] = defaultdict(list)
        self.external_teacher_slots: dict[tuple[str, int], list[object]] = defaultdict(list)
        for b in getattr(data, "external_bookings", ()):
            ek = (normalize_key(b.resource_key), int(b.day))
            if b.resource_kind == "room":
                self.external_room_slots[ek].append(b)
            elif b.resource_kind == "teacher":
                self.external_teacher_slots[ek].append(b)

        # Metric indices over ALL placements (for fast delta computation)
        self.all_group_day_pos: dict[tuple[str, int], Counter[int]] = defaultdict(Counter)
        self.all_section_nonlab_rooms: dict[str, Counter[str]] = defaultdict(Counter)

        for idx, p in enumerate(placements):
            s = self.sessions_by_key.get(normalize_key(p.session_code))
            if s is None:
                continue

            # Populate full-schedule metric counters
            s_blk_idx = self.start_to_block_idx.get(p.start)
            if s_blk_idx is not None and s_blk_idx in self.block_pos:
                positions = [
                    self.block_pos[i]
                    for i in range(s_blk_idx, s_blk_idx + s.consecutive_periods)
                    if i in self.block_pos
                ]
                for g in occupied_group_keys(s):
                    g_key = normalize_key(g)
                    for pos in positions:
                        self.all_group_day_pos[(g_key, p.day)][pos] += 1

            if not is_lab_session(s) and len(s.section_codes) == 1:
                sec_key = normalize_key(s.section_codes[0])
                if sec_key in self.section_keys:
                    self.all_section_nonlab_rooms[sec_key][normalize_key(p.room_code)] += 1

            if idx in excluded_indices:
                continue

            self.other_session_days[normalize_key(s.code)].add(p.day)
            duration = max(0, p.end - p.start)
            entry = (p.start, p.end, p, s)
            for t_name in booked_teachers(s):
                tk = normalize_key(t_name)
                self.teacher_slots[(tk, p.day)].append(entry)
                self.teacher_day_minutes[(tk, p.day)] += duration
                self.teacher_week_minutes[tk] += duration
            self.room_slots[(normalize_key(p.room_code), p.day)].append(entry)
            for g in occupied_group_keys(s):
                self.group_slots[(normalize_key(g), p.day)].append(entry)

            if is_lab_session(s) and s_blk_idx is not None:
                half = half_of_block(self.blocks, s_blk_idx)
                b_key = lab_block_key(s, self.paired_keys)
                grps = ("G1", "G2") if s.scope == "whole_section" else ((s.group or "G1").upper(),)
                for sc in s.section_codes:
                    sk = normalize_key(sc)
                    if sk in self.section_keys:
                        for grp in grps:
                            self.group_half_labs[(sk, grp, p.day, half)].add(b_key)

    def _course_name(self, session: Session) -> str:
        c = self.data.courses.get(normalize_key(session.course_code))
        return c.name if c is not None else session.name

    def _section_label(self, code: str) -> str:
        sec = self.data.sections.get(normalize_key(code))
        return (sec.display_name or sec.code) if sec is not None else code

    def compute_quality_delta(
        self,
        old_items: list[tuple[Placement, Session]],
        new_items: list[tuple[Placement, Session]],
    ) -> QualityDelta:
        """Compute exact delta in idle periods, long days (>8), room changes, and home room."""
        affected_gd: set[tuple[str, int]] = set()
        for p, s in (*old_items, *new_items):
            for g in occupied_group_keys(s):
                affected_gd.add((normalize_key(g), p.day))

        def _gd_stats(pos_counter: Counter[int]) -> tuple[int, int]:
            occupied = [pos for pos, cnt in pos_counter.items() if cnt > 0]
            if not occupied:
                return 0, 0
            gaps = (max(occupied) - min(occupied) + 1) - len(occupied)
            over_8 = 1 if len(occupied) > 8 else 0
            return gaps, over_8

        def _positions_for(p: Placement, s: Session) -> list[int]:
            b_idx = self.start_to_block_idx.get(p.start)
            if b_idx is None or b_idx not in self.block_pos:
                return []
            return [
                self.block_pos[i]
                for i in range(b_idx, b_idx + s.consecutive_periods)
                if i in self.block_pos
            ]

        old_gaps = 0
        old_long = 0
        new_gaps = 0
        new_long = 0
        for gd in affected_gd:
            base = self.all_group_day_pos.get(gd, Counter())
            g0, l0 = _gd_stats(base)
            old_gaps += g0
            old_long += l0

            mut = Counter(base)
            g_key, day = gd
            for p, s in old_items:
                if p.day == day and g_key in {normalize_key(x) for x in occupied_group_keys(s)}:
                    for pos in _positions_for(p, s):
                        mut[pos] -= 1
            for p, s in new_items:
                if p.day == day and g_key in {normalize_key(x) for x in occupied_group_keys(s)}:
                    for pos in _positions_for(p, s):
                        mut[pos] += 1
            g1, l1 = _gd_stats(mut)
            new_gaps += g1
            new_long += l1

        # Room changes & home-room delta (single-section non-lab sessions only)
        affected_secs: set[str] = set()
        for _p, s in (*old_items, *new_items):
            if not is_lab_session(s) and len(s.section_codes) == 1:
                sk = normalize_key(s.section_codes[0])
                if sk in self.section_keys:
                    affected_secs.add(sk)

        room_changes_delta = 0
        leaves_home = False
        uses_home = False
        for sk in affected_secs:
            base_r = self.all_section_nonlab_rooms.get(sk, Counter())
            old_distinct = sum(1 for c in base_r.values() if c > 0)
            old_multi = 1 if old_distinct > 1 else 0

            mut_r = Counter(base_r)
            for p, s in old_items:
                if not is_lab_session(s) and len(s.section_codes) == 1 and normalize_key(s.section_codes[0]) == sk:
                    mut_r[normalize_key(p.room_code)] -= 1
            for p, s in new_items:
                if not is_lab_session(s) and len(s.section_codes) == 1 and normalize_key(s.section_codes[0]) == sk:
                    mut_r[normalize_key(p.room_code)] += 1
            new_distinct = sum(1 for c in mut_r.values() if c > 0)
            room_changes_delta += new_distinct - old_distinct

            sec = self.data.sections.get(sk)
            eff_home_keys = (
                {normalize_key(h) for h in sec.effective_home_rooms}
                if sec is not None
                else set()
            )
            if eff_home_keys:
                old_rooms_moved = [
                    normalize_key(p.room_code)
                    for p, s in old_items
                    if not is_lab_session(s)
                    and len(s.section_codes) == 1
                    and normalize_key(s.section_codes[0]) == sk
                ]
                new_rooms_moved = [
                    normalize_key(p.room_code)
                    for p, s in new_items
                    if not is_lab_session(s)
                    and len(s.section_codes) == 1
                    and normalize_key(s.section_codes[0]) == sk
                ]
                if any(r in eff_home_keys for r in new_rooms_moved):
                    uses_home = True
                elif any(r in eff_home_keys for r in old_rooms_moved) and all(
                    r not in eff_home_keys for r in new_rooms_moved
                ):
                    leaves_home = True

        idle_delta = new_gaps - old_gaps
        long_delta = new_long - old_long
        summary: list[str] = []
        if idle_delta > 0:
            summary.append(f"+{idle_delta} idle {'period' if idle_delta == 1 else 'periods'}")
        elif idle_delta < 0:
            summary.append(f"{idle_delta} idle {'period' if idle_delta == -1 else 'periods'}")
        if long_delta > 0:
            summary.append(f"+{long_delta} long {'day' if long_delta == 1 else 'days'}")
        elif long_delta < 0:
            summary.append(f"{long_delta} long {'day' if long_delta == -1 else 'days'}")
        if room_changes_delta > 0:
            summary.append(
                f"+{room_changes_delta} room {'change' if room_changes_delta == 1 else 'changes'}"
            )
        elif room_changes_delta < 0:
            summary.append(
                f"{room_changes_delta} room {'change' if room_changes_delta == -1 else 'changes'}"
            )
        if leaves_home:
            summary.append("Non-home room")
        elif uses_home:
            summary.append("Home room")
        if not summary:
            summary.append("No quality change")

        return QualityDelta(
            idle_periods_delta=idle_delta,
            long_days_delta=long_delta,
            room_changes_delta=room_changes_delta,
            leaves_home_room=leaves_home,
            uses_home_room=uses_home,
            summary=tuple(summary),
        )


def _check_unit_slot(
    index: _ScheduleIndex,
    unit: list[tuple[Session, int, int, int]],  # (session, block_idx, start_min, end_min)
    day: int,
) -> tuple[list[BlockingReason], set[tuple[str, int]]]:
    """Check all room-independent hard rules for placing ``unit`` on ``day``.

    Also returns ``colliding_placements`` = set of ``(session_code, occurrence)``
    that clashed on teacher or student group (candidates for Swap!).
    """
    data = index.data
    reasons: list[BlockingReason] = []
    seen_pairs: set[tuple[str, str]] = set()
    colliders: set[tuple[str, int]] = set()

    def add(kind: str, msg: str) -> None:
        key = (kind, msg)
        if key not in seen_pairs:
            seen_pairs.add(key)
            reasons.append(BlockingReason(kind, msg))

    if day not in index.working_days:
        add("day", f"{day_name(day)} is not a working day.")

    # Track combined duration added per teacher on this day (important for lab pairs sharing a teacher)
    added_day_minutes: dict[str, int] = defaultdict(int)
    added_week_minutes: dict[str, int] = defaultdict(int)

    for session, block_idx, start, end in unit:
        sk = normalize_key(session.code)
        # 1. repeated_day
        if day in index.other_session_days.get(sk, set()):
            add(
                "repeated_day",
                f"{index._course_name(session)} already has another session on {day_name(day)}.",
            )

        # 1b. Section reserved slots
        for sc in session.section_codes:
            sec_obj = data.sections.get(normalize_key(sc))
            if sec_obj is None:
                continue
            for rslot in section_reserved_overlaps(sec_obj, day, start, end):
                add(
                    "section_reserved",
                    f"Overlaps {sec_obj.code} reserved slot '{rslot.label}' on {day_name(day)} {_hhmm(rslot.start)}-{_hhmm(rslot.end)}.",
                )

        # 2. Teacher availability + teacher_clash + accumulate workload
        duration = max(0, end - start)
        for t_name in booked_teachers(session):
            tk = normalize_key(t_name)
            teacher = data.teachers.get(tk)
            if teacher is None:
                add("availability", f"Unknown instructor '{t_name}'.")
                continue
            if day not in teacher.available_days:
                add(
                    "availability",
                    f"{teacher.name} is not available on {day_name(day)}.",
                )
            if teacher.available_from is not None and start < teacher.available_from:
                add(
                    "availability",
                    f"Starts before {teacher.name} is available ({_hhmm(teacher.available_from)}).",
                )
            if teacher.available_to is not None and end > teacher.available_to:
                add(
                    "availability",
                    f"Ends after {teacher.name} is available ({_hhmm(teacher.available_to)}).",
                )
            added_day_minutes[tk] += duration
            added_week_minutes[tk] += duration

            for o_start, o_end, o_place, o_sess in index.teacher_slots.get((tk, day), ()):
                if _overlap(start, end, o_start, o_end):
                    secs = ", ".join(index._section_label(c) for c in o_sess.section_codes)
                    add(
                        "teacher_clash",
                        f"{teacher.name} is teaching {index._course_name(o_sess)} ({secs}) then.",
                    )
                    colliders.add((o_place.session_code, o_place.occurrence))

            for b in index.external_teacher_slots.get((tk, day), ()):
                if _overlap(start, end, b.start, b.end):
                    stype = "Exam" if b.schedule_type == "exam" else "Class"
                    add(
                        "external_teacher_clash",
                        f"Instructor {teacher.name} is booked by {b.holder_faculty} ({stype}) "
                        f"on {day_name(b.day)}, {_hhmm(b.start)}-{_hhmm(b.end)}.",
                    )

        # 3. Student group clash (merge identical per-group clashes for the same section & course)
        clashed_by_occ: dict[tuple[str, int], tuple[Session, list[str]]] = {}
        for grp in occupied_group_keys(session):
            gk = normalize_key(grp)
            for o_start, o_end, o_place, o_sess in index.group_slots.get((gk, day), ()):
                if _overlap(start, end, o_start, o_end):
                    occ_key = (o_place.session_code, o_place.occurrence)
                    if occ_key not in clashed_by_occ:
                        clashed_by_occ[occ_key] = (o_sess, [])
                    if grp not in clashed_by_occ[occ_key][1]:
                        clashed_by_occ[occ_key][1].append(grp)
                    colliders.add(occ_key)

        for o_sess, grps in clashed_by_occ.values():
            by_sec: dict[str, list[str]] = defaultdict(list)
            standalone: list[str] = []
            for g in grps:
                clean_g = " ".join(g.split())
                if clean_g.endswith(" G1") or clean_g.endswith(" G2"):
                    sec_part, grp_part = clean_g.rsplit(" ", 1)
                    if grp_part not in by_sec[sec_part]:
                        by_sec[sec_part].append(grp_part)
                else:
                    standalone.append(clean_g)
            merged_labels: list[str] = []
            for sec_part, parts in by_sec.items():
                if "G1" in parts and "G2" in parts:
                    merged_labels.append(sec_part)
                else:
                    merged_labels.extend(f"{sec_part} {p}" for p in parts)
            merged_labels.extend(standalone)
            subject = ", ".join(merged_labels)
            verb = "has" if len(merged_labels) == 1 else "have"
            add("group_clash", f"{subject} {verb} {index._course_name(o_sess)} then.")

        # 4. Lab mix (one_lab_per_half_day, per student group G1/G2)
        if getattr(data.settings, "one_lab_per_half_day", True) and is_lab_session(session):
            half = half_of_block(index.blocks, block_idx)
            b_key = lab_block_key(session, index.paired_keys)
            half_label = "afternoon" if half >= 1 else "morning"
            grps = ("G1", "G2") if session.scope == "whole_section" else ((session.group or "G1").upper(),)
            for sc in session.section_codes:
                sec_k = normalize_key(sc)
                for grp in grps:
                    existing_labs = index.group_half_labs.get((sec_k, grp, day, half), set())
                    if existing_labs and any(k != b_key for k in existing_labs):
                        add(
                            "lab_mix",
                            f"{index._section_label(sc)} ({grp}) already has a lab on {day_name(day)} {half_label}.",
                        )

    # 5. Teacher workload (checked after summing all members of the unit)
    for tk, add_min in added_day_minutes.items():
        teacher = data.teachers.get(tk)
        if teacher is None:
            continue
        day_total = index.teacher_day_minutes.get((tk, day), 0) + add_min
        if teacher.max_minutes_per_day is not None and day_total > teacher.max_minutes_per_day:
            add(
                "workload",
                f"Exceeds {teacher.name}'s daily teaching limit ({day_total}m > {teacher.max_minutes_per_day}m on {day_name(day)}).",
            )
    for tk, add_min in added_week_minutes.items():
        teacher = data.teachers.get(tk)
        if teacher is None:
            continue
        week_total = index.teacher_week_minutes.get(tk, 0) + add_min
        if teacher.max_minutes_per_week is not None and week_total > teacher.max_minutes_per_week:
            add(
                "workload",
                f"Exceeds {teacher.name}'s weekly teaching limit ({week_total}m > {teacher.max_minutes_per_week}m).",
            )

    return reasons, colliders


def _check_room_for_unit(
    index: _ScheduleIndex,
    unit: list[tuple[Session, int, int, int]],
    day: int,
    room: Room,
) -> tuple[list[BlockingReason], set[tuple[str, int]]]:
    """Check static room constraints + room_clash for placing ``unit`` in ``room`` on ``day``."""
    reasons: list[BlockingReason] = []
    colliders: set[tuple[str, int]] = set()
    rk = normalize_key(room.code)
    available_features = {normalize_key(f) for f in room.features}
    seen_kinds: set[str] = set()

    for session, _blk_idx, start, end in unit:
        if room.capacity < session.min_capacity and "room_capacity" not in seen_kinds:
            seen_kinds.add("room_capacity")
            reasons.append(
                BlockingReason(
                    "room_capacity",
                    f"Room {room.code} holds {room.capacity}, below required {session.min_capacity}.",
                )
            )
        eff_types = room.effective_room_types
        if (
            normalize_key(session.required_room_type)
            not in {normalize_key(t) for t in eff_types}
            and "room_type" not in seen_kinds
        ):
            seen_kinds.add("room_type")
            types_display = ", ".join(eff_types) if eff_types else room.room_type
            reasons.append(
                BlockingReason(
                    "room_type",
                    f"Room {room.code} is {types_display}, requires {session.required_room_type}.",
                )
            )
        missing = [
            f for f in session.required_features if normalize_key(f) not in available_features
        ]
        if missing and "room_feature" not in seen_kinds:
            seen_kinds.add("room_feature")
            reasons.append(
                BlockingReason(
                    "room_feature",
                    f"Room {room.code} lacks required equipment: {', '.join(missing)}.",
                )
            )
        for o_start, o_end, o_place, o_sess in index.room_slots.get((rk, day), ()):
            if _overlap(start, end, o_start, o_end):
                colliders.add((o_place.session_code, o_place.occurrence))
                if "room_clash" not in seen_kinds:
                    seen_kinds.add("room_clash")
                    reasons.append(
                        BlockingReason(
                            "room_clash",
                            f"Room {room.code} is occupied by {index._course_name(o_sess)} then.",
                        )
                    )
        for b in index.external_room_slots.get((rk, day), ()):
            if _overlap(start, end, b.start, b.end) and "external_room_clash" not in seen_kinds:
                seen_kinds.add("external_room_clash")
                stype = "Exam" if b.schedule_type == "exam" else "Class"
                reasons.append(
                    BlockingReason(
                        "external_room_clash",
                        f"Room {room.code} is booked by {b.holder_faculty} ({stype}) "
                        f"on {day_name(b.day)}, {_hhmm(b.start)}-{_hhmm(b.end)}.",
                    )
                )

    return reasons, colliders


def check_candidate_fast(
    data: ImportData,
    placements: tuple[Placement, ...],
    *,
    session_code: str,
    occurrence: int = 0,
    day: int,
    start_block: str,
    room_code: str,
    partner_start_block: str | None = None,
) -> tuple[bool, tuple[BlockingReason, ...]]:
    """Fast incremental validity check for one candidate (day, start_block, room_code).

    Exposed primarily for exhaustive equivalence verification against ``validator.validate``.
    """
    sessions = {normalize_key(s.code): s for s in data.sessions}
    primary = sessions.get(normalize_key(session_code))
    if primary is None:
        return False, (BlockingReason("unknown_session", f"Unknown session '{session_code}'."),)

    primary_idx = _find_placement_index(placements, session_code, occurrence)
    partner_idx = find_pair_partner_index(data, placements, session_code, occurrence)
    is_pair = partner_idx is not None and partner_start_block is not None
    excluded = frozenset({primary_idx, partner_idx}) if is_pair else frozenset({primary_idx})
    index = _ScheduleIndex(data, placements, excluded)

    b_idx = next(
        (
            i
            for i, b in enumerate(data.time_blocks)
            if b.kind == "teaching" and normalize_key(b.code) == normalize_key(start_block)
        ),
        None,
    )
    if b_idx is None:
        return False, (BlockingReason("block", f"Unknown teaching block '{start_block}'."),)

    allow_single = bool(getattr(data.settings, "allow_single_period_in_band_mode", True))
    allow_cross = bool(getattr(data.settings, "allow_cross_band_sessions", False))

    all_reasons: list[BlockingReason] = []
    r_p, p_start, p_end = _check_window(
        index.blocks,
        b_idx,
        primary.consecutive_periods,
        primary.duration_minutes,
        index.lunch_blocks,
        data.settings.band_mode,
        allow_single_period_in_band_mode=allow_single,
        allow_cross_band_sessions=allow_cross,
    )
    all_reasons.extend(r_p)
    unit: list[tuple[Session, int, int, int]] = [(primary, b_idx, p_start, p_end)]

    if is_pair:
        assert partner_idx is not None and partner_start_block is not None
        partner_place = placements[partner_idx]
        partner = sessions[normalize_key(partner_place.session_code)]
        q_idx = next(
            (
                i
                for i, b in enumerate(data.time_blocks)
                if b.kind == "teaching" and normalize_key(b.code) == normalize_key(partner_start_block)
            ),
            None,
        )
        if q_idx is None:
            return False, (BlockingReason("block", f"Unknown teaching block '{partner_start_block}'."),)
        r_q, q_start, q_end = _check_window(
            index.blocks,
            q_idx,
            partner.consecutive_periods,
            partner.duration_minutes,
            index.lunch_blocks,
            data.settings.band_mode,
            allow_single_period_in_band_mode=allow_single,
            allow_cross_band_sessions=allow_cross,
        )
        all_reasons.extend(r_q)
        if half_of_block(index.blocks, b_idx) != half_of_block(index.blocks, q_idx):
            all_reasons.append(BlockingReason("pair", "Lab pair must be in the same half-day."))
        if not (p_end == q_start or q_end == p_start):
            all_reasons.append(BlockingReason("pair", "Lab pair must be back-to-back with no gap."))
        unit.append((partner, q_idx, q_start, q_end))

    elif partner_idx is not None:
        # Moving only one member of a lab pair: verify pair rule against the unmoved partner
        partner_place = placements[partner_idx]
        p_partner_idx = index.start_to_block_idx.get(partner_place.start)
        if day != partner_place.day:
            all_reasons.append(BlockingReason("pair", "Lab pair must stay on the same day."))
        elif p_partner_idx is not None and half_of_block(index.blocks, b_idx) != half_of_block(
            index.blocks, p_partner_idx
        ):
            all_reasons.append(BlockingReason("pair", "Lab pair must stay in the same half-day."))
        if not (p_end == partner_place.start or partner_place.end == p_start):
            all_reasons.append(BlockingReason("pair", "Lab pair must be back-to-back with no gap."))
        if normalize_key(room_code) != normalize_key(partner_place.room_code):
            all_reasons.append(BlockingReason("pair", "Lab pair must use the same lab room."))

    parallel_partner_idxs = find_parallel_lab_partner_indices(data, placements, session_code, occurrence)
    for pp_idx in parallel_partner_idxs:
        pp_place = placements[pp_idx]
        if (day, p_start, p_end) != (pp_place.day, pp_place.start, pp_place.end):
            all_reasons.append(
                BlockingReason(
                    "parallel_lab",
                    f"Parallel lab must run at the same time as {pp_place.session_code} ({day_name(pp_place.day)} {_hhmm(pp_place.start)}-{_hhmm(pp_place.end)}).",
                )
            )
            break

    slot_reasons, _ = _check_unit_slot(index, unit, day)
    all_reasons.extend(slot_reasons)

    room = data.rooms.get(normalize_key(room_code))
    if room is None:
        all_reasons.append(BlockingReason("room", f"Unknown room '{room_code}'."))
    else:
        room_reasons, _ = _check_room_for_unit(index, unit, day, room)
        all_reasons.extend(room_reasons)

    return len(all_reasons) == 0, tuple(all_reasons)


def compute_feasible_moves(
    data: ImportData,
    placements: tuple[Placement, ...],
    *,
    session_code: str,
    occurrence: int = 0,
    include_swaps: bool = True,
) -> FeasibilityResult:
    """Compute all feasible (day, start_block) slots, ranked valid rooms, blocking reasons,
    quality impact deltas, and valid swap candidates for one placed session (or lab pair).
    """
    sessions = {normalize_key(s.code): s for s in data.sessions}
    primary = sessions.get(normalize_key(session_code))
    if primary is None:
        raise ValueError(f"Unknown session '{session_code}'.")

    primary_idx = _find_placement_index(placements, session_code, occurrence)
    primary_place = placements[primary_idx]
    partner_idx = find_pair_partner_index(data, placements, session_code, occurrence)
    partner_place = placements[partner_idx] if partner_idx is not None else None
    partner_session = (
        sessions[normalize_key(partner_place.session_code)]
        if partner_place is not None
        else None
    )
    is_pair = partner_place is not None and partner_session is not None
    excluded = (
        frozenset({primary_idx, partner_idx})
        if is_pair and partner_idx is not None
        else frozenset({primary_idx})
    )

    index = _ScheduleIndex(data, placements, excluded)
    old_items: list[tuple[Placement, Session]] = [(primary_place, primary)]
    if is_pair and partner_place is not None and partner_session is not None:
        old_items.append((partner_place, partner_session))

    # Determine section home room(s) for best-first room ranking
    home_room_keys: frozenset[str] = frozenset()
    if not is_lab_session(primary) and len(primary.section_codes) == 1:
        sec = data.sections.get(normalize_key(primary.section_codes[0]))
        if sec is not None:
            home_room_keys = frozenset(normalize_key(h) for h in sec.effective_home_rooms)
    current_room_key = normalize_key(primary_place.room_code)
    allow_single = bool(getattr(data.settings, "allow_single_period_in_band_mode", True))
    allow_cross = bool(getattr(data.settings, "allow_cross_band_sessions", False))
    parallel_partner_idxs = find_parallel_lab_partner_indices(data, placements, session_code, occurrence)

    # Pre-filter statically compatible rooms for the moved unit
    unit_sessions = [primary] + ([partner_session] if is_pair and partner_session is not None else [])
    compatible_rooms = [
        room
        for room in data.rooms.values()
        if all(room_fits(room, s) for s in unit_sessions)
    ]
    req_cap = max(s.min_capacity for s in unit_sessions)

    def _room_rank(room: Room) -> tuple[int, int, int, str]:
        rk = normalize_key(room.code)
        is_home = 0 if rk in home_room_keys else 1
        is_cur = 0 if rk == current_room_key else 1
        waste = max(0, room.capacity - req_cap)
        return (is_home, is_cur, waste, room.code.casefold())

    compatible_rooms.sort(key=_room_rank)

    # Pre-build placement lookup for swap verification
    placement_by_ref = {
        (normalize_key(p.session_code), p.occurrence): p for p in placements
    }
    swap_cache: dict[tuple[str, int], SwapCandidate | None] = {}

    def _try_swap_candidate(other_code: str, other_occ: int) -> SwapCandidate | None:
        if is_pair:
            return None  # Lab pairs move as a unit; single-session swaps do not apply
        ck = (normalize_key(other_code), other_occ)
        if ck in swap_cache:
            return swap_cache[ck]
        other_place = placement_by_ref.get(ck)
        if other_place is None:
            swap_cache[ck] = None
            return None
        other_sess = sessions.get(ck[0])
        if other_sess is None:
            swap_cache[ck] = None
            return None
        # Do not suggest swapping with a lab-pair member or parallel-lab member
        if parallel_partner_idxs:
            swap_cache[ck] = None
            return None
        if find_pair_partner_index(data, placements, other_place.session_code, other_place.occurrence) is not None:
            swap_cache[ck] = None
            return None
        if find_parallel_lab_partner_indices(data, placements, other_place.session_code, other_place.occurrence):
            swap_cache[ck] = None
            return None
        # Quick O(1) static & window pre-screen before full swap_sessions() validation
        other_room = data.rooms.get(normalize_key(other_place.room_code))
        primary_room = data.rooms.get(normalize_key(primary_place.room_code))
        if (
            other_room is None
            or primary_room is None
            or not room_fits(other_room, primary)
            or not room_fits(primary_room, other_sess)
        ):
            swap_cache[ck] = None
            return None

        other_start_idx = index.start_to_block_idx.get(other_place.start)
        primary_start_idx = index.start_to_block_idx.get(primary_place.start)
        if other_start_idx is None or primary_start_idx is None:
            swap_cache[ck] = None
            return None

        w1, p_new_s, p_new_e = _check_window(
            index.blocks,
            other_start_idx,
            primary.consecutive_periods,
            primary.duration_minutes,
            index.lunch_blocks,
            data.settings.band_mode,
            allow_single_period_in_band_mode=allow_single,
            allow_cross_band_sessions=allow_cross,
        )
        w2, o_new_s, o_new_e = _check_window(
            index.blocks,
            primary_start_idx,
            other_sess.consecutive_periods,
            other_sess.duration_minutes,
            index.lunch_blocks,
            data.settings.band_mode,
            allow_single_period_in_band_mode=allow_single,
            allow_cross_band_sessions=allow_cross,
        )
        if w1 or w2:
            swap_cache[ck] = None
            return None

        # Pre-check teacher availability & clashes against third-party placements
        other_ref = (normalize_key(other_place.session_code), other_place.occurrence)

        def _third_party_clash(
            sess: Session, target_day: int, s_min: int, e_min: int, target_room_k: str
        ) -> bool:
            if target_day != primary_place.day and target_day in index.other_session_days.get(
                normalize_key(sess.code), set()
            ):
                # May be same day as another occurrence (unless that other occurrence IS other_ref, impossible since different session or check below)
                if normalize_key(sess.code) != normalize_key(other_place.session_code):
                    return True
            for sc in sess.section_codes:
                sec_obj = data.sections.get(normalize_key(sc))
                if sec_obj is not None and section_reserved_overlaps(sec_obj, target_day, s_min, e_min):
                    return True
            for t_name in booked_teachers(sess):
                tk = normalize_key(t_name)
                t_obj = data.teachers.get(tk)
                if t_obj is None or target_day not in t_obj.available_days:
                    return True
                if t_obj.available_from is not None and s_min < t_obj.available_from:
                    return True
                if t_obj.available_to is not None and e_min > t_obj.available_to:
                    return True
                for os_, oe_, op_, _osess in index.teacher_slots.get((tk, target_day), ()):
                    if (normalize_key(op_.session_code), op_.occurrence) == other_ref:
                        continue
                    if _overlap(s_min, e_min, os_, oe_):
                        return True
                for b in index.external_teacher_slots.get((tk, target_day), ()):
                    if _overlap(s_min, e_min, b.start, b.end):
                        return True
            for grp in occupied_group_keys(sess):
                gk = normalize_key(grp)
                for os_, oe_, op_, _osess in index.group_slots.get((gk, target_day), ()):
                    if (normalize_key(op_.session_code), op_.occurrence) == other_ref:
                        continue
                    if _overlap(s_min, e_min, os_, oe_):
                        return True
            for os_, oe_, op_, _osess in index.room_slots.get((target_room_k, target_day), ()):
                if (normalize_key(op_.session_code), op_.occurrence) == other_ref:
                    continue
                if _overlap(s_min, e_min, os_, oe_):
                    return True
            for b in index.external_room_slots.get((target_room_k, target_day), ()):
                if _overlap(s_min, e_min, b.start, b.end):
                    return True
            return False

        if _third_party_clash(
            primary, other_place.day, p_new_s, p_new_e, normalize_key(other_place.room_code)
        ) or _third_party_clash(
            other_sess, primary_place.day, o_new_s, o_new_e, normalize_key(primary_place.room_code)
        ):
            swap_cache[ck] = None
            return None

        res = swap_sessions(
            data,
            placements,
            first_session_code=primary_place.session_code,
            first_occurrence=primary_place.occurrence,
            second_session_code=other_place.session_code,
            second_occurrence=other_place.occurrence,
        )
        if not res.ok:
            swap_cache[ck] = None
            return None

        new_first = Placement(
            session_code=primary_place.session_code,
            occurrence=primary_place.occurrence,
            day=other_place.day,
            start=other_place.start,
            end=other_place.start + primary.duration_minutes,
            room_code=other_place.room_code,
        )
        new_second = Placement(
            session_code=other_place.session_code,
            occurrence=other_place.occurrence,
            day=primary_place.day,
            start=primary_place.start,
            end=primary_place.start + other_sess.duration_minutes,
            room_code=primary_place.room_code,
        )
        q_delta = index.compute_quality_delta(
            [(primary_place, primary), (other_place, other_sess)],
            [(new_first, primary), (new_second, other_sess)],
        )
        cand = SwapCandidate(
            session_code=other_place.session_code,
            occurrence=other_place.occurrence,
            day=other_place.day,
            start=other_place.start,
            end=other_place.end,
            room_code=other_place.room_code,
            quality_delta=q_delta,
        )
        swap_cache[ck] = cand
        return cand

    slots: list[SlotFeasibility] = []
    reason_counts: Counter[str] = Counter()
    any_valid_move = False
    any_valid_swap = False

    for day in data.settings.working_days:
        for blk_idx in index.teaching_indices:
            block = index.blocks[blk_idx]
            if is_pair and partner_session is not None and partner_place is not None:
                p_idx, q_idx, win_reasons = resolve_pair_window(
                    index.blocks,
                    blk_idx,
                    primary,
                    partner_session,
                    index.lunch_blocks,
                    data.settings.band_mode,
                    allow_single_period_in_band_mode=allow_single,
                    allow_cross_band_sessions=allow_cross,
                )
                if p_idx is None or q_idx is None:
                    for r in win_reasons:
                        reason_counts[r.kind] += 1
                    slots.append(
                        SlotFeasibility(
                            day=day,
                            start_block=block.code,
                            start_minute=block.start,
                            end_minute=block.start + primary.duration_minutes,
                            primary_start_block=block.code,
                            partner_start_block=None,
                            partner_start_minute=None,
                            partner_end_minute=None,
                            is_current=False,
                            valid=False,
                            valid_rooms=(),
                            blocking_reasons=tuple(win_reasons),
                            swap_candidates=(),
                        )
                    )
                    continue
                p_blk = index.blocks[p_idx]
                q_blk = index.blocks[q_idx]
                p_start, p_end = p_blk.start, p_blk.start + primary.duration_minutes
                q_start, q_end = q_blk.start, q_blk.start + partner_session.duration_minutes
                unit = [
                    (primary, p_idx, p_start, p_end),
                    (partner_session, q_idx, q_start, q_end),
                ]
                is_current = (
                    day == primary_place.day
                    and p_start == primary_place.start
                    and q_start == partner_place.start
                )
                primary_start_block = p_blk.code
                partner_start_block = q_blk.code
            else:
                win_reasons, p_start, p_end = _check_window(
                    index.blocks,
                    blk_idx,
                    primary.consecutive_periods,
                    primary.duration_minutes,
                    index.lunch_blocks,
                    data.settings.band_mode,
                    allow_single_period_in_band_mode=allow_single,
                    allow_cross_band_sessions=allow_cross,
                )
                if win_reasons:
                    for r in win_reasons:
                        reason_counts[r.kind] += 1
                    slots.append(
                        SlotFeasibility(
                            day=day,
                            start_block=block.code,
                            start_minute=p_start,
                            end_minute=p_end,
                            primary_start_block=block.code,
                            partner_start_block=None,
                            partner_start_minute=None,
                            partner_end_minute=None,
                            is_current=False,
                            valid=False,
                            valid_rooms=(),
                            blocking_reasons=tuple(win_reasons),
                            swap_candidates=(),
                        )
                    )
                    continue
                unit = [(primary, blk_idx, p_start, p_end)]
                is_current = day == primary_place.day and p_start == primary_place.start
                primary_start_block = block.code
                partner_start_block = None
                q_start = None
                q_end = None

            slot_reasons, slot_colliders = _check_unit_slot(index, unit, day)
            for pp_idx in parallel_partner_idxs:
                pp_place = placements[pp_idx]
                if (day, p_start, p_end) != (pp_place.day, pp_place.start, pp_place.end):
                    slot_reasons.append(
                        BlockingReason(
                            "parallel_lab",
                            f"Parallel lab must run at the same time as {pp_place.session_code} ({day_name(pp_place.day)} {_hhmm(pp_place.start)}-{_hhmm(pp_place.end)}).",
                        )
                    )
                    break

            valid_rooms: list[ValidRoomOption] = []
            room_colliders: set[tuple[str, int]] = set()
            sample_room_clash_msg: str | None = None
            sample_ext_room_msg: str | None = None

            if not slot_reasons:
                if not compatible_rooms:
                    slot_reasons.append(
                        BlockingReason(
                            "room_type",
                            f"No room matches required type '{primary.required_room_type}' and capacity {req_cap}.",
                        )
                    )
                else:
                    for room in compatible_rooms:
                        rk = normalize_key(room.code)
                        clashed = False
                        for _sess, _bi, u_start, u_end in unit:
                            for o_start, o_end, o_place, o_sess in index.room_slots.get((rk, day), ()):
                                if _overlap(u_start, u_end, o_start, o_end):
                                    clashed = True
                                    room_colliders.add((o_place.session_code, o_place.occurrence))
                                    if sample_room_clash_msg is None:
                                        sample_room_clash_msg = (
                                            f"All compatible rooms are booked then "
                                            f"(e.g. {room.code} has {index._course_name(o_sess)})."
                                        )
                                    break
                            if not clashed:
                                for b in index.external_room_slots.get((rk, day), ()):
                                    if _overlap(u_start, u_end, b.start, b.end):
                                        clashed = True
                                        if sample_ext_room_msg is None:
                                            stype = "Exam" if b.schedule_type == "exam" else "Class"
                                            sample_ext_room_msg = (
                                                f"Room {room.code} is booked by {b.holder_faculty} ({stype}) "
                                                f"on {day_name(b.day)}, {_hhmm(b.start)}-{_hhmm(b.end)}."
                                            )
                                        break
                            if clashed:
                                break
                        if not clashed:
                            new_items = [
                                (
                                    Placement(
                                        session_code=primary.code,
                                        occurrence=primary_place.occurrence,
                                        day=day,
                                        start=p_start,
                                        end=p_end,
                                        room_code=room.code,
                                    ),
                                    primary,
                                )
                            ]
                            if is_pair and partner_session is not None and partner_place is not None and q_start is not None and q_end is not None:
                                new_items.append(
                                    (
                                        Placement(
                                            session_code=partner_session.code,
                                            occurrence=partner_place.occurrence,
                                            day=day,
                                            start=q_start,
                                            end=q_end,
                                            room_code=room.code,
                                        ),
                                        partner_session,
                                    )
                                )
                            q_delta = index.compute_quality_delta(old_items, new_items)
                            valid_rooms.append(
                                ValidRoomOption(
                                    room_code=room.code,
                                    is_home_room=(rk in home_room_keys),
                                    is_current_room=(rk == current_room_key),
                                    quality_delta=q_delta,
                                )
                            )
                    if not valid_rooms:
                        if sample_ext_room_msg is not None and sample_room_clash_msg is None:
                            slot_reasons.append(
                                BlockingReason("external_room_clash", sample_ext_room_msg)
                            )
                        else:
                            if sample_room_clash_msg is not None:
                                slot_reasons.append(
                                    BlockingReason("room_clash", sample_room_clash_msg)
                                )
                            if sample_ext_room_msg is not None:
                                slot_reasons.append(
                                    BlockingReason("external_room_clash", sample_ext_room_msg)
                                )
                            if sample_room_clash_msg is None and sample_ext_room_msg is None:
                                slot_reasons.append(
                                    BlockingReason(
                                        "room_clash",
                                        "All compatible rooms are booked then.",
                                    )
                                )

            is_valid = len(slot_reasons) == 0 and len(valid_rooms) > 0
            if is_valid and not is_current:
                any_valid_move = True

            # Check valid swaps only when direct move is blocked on an occupied slot
            swaps: list[SwapCandidate] = []
            if include_swaps and not is_valid and not is_current and not is_pair:
                candidate_refs = slot_colliders | room_colliders
                seen_swap_refs: set[tuple[str, int]] = set()
                for o_code, o_occ in sorted(candidate_refs):
                    ref_k = (normalize_key(o_code), o_occ)
                    if ref_k in seen_swap_refs:
                        continue
                    seen_swap_refs.add(ref_k)
                    cand = _try_swap_candidate(o_code, o_occ)
                    # Only attach swap candidate to the slot where the other session actually starts
                    if cand is not None and cand.day == day and cand.start == p_start:
                        swaps.append(cand)
                        any_valid_swap = True

            if not is_valid:
                for r in slot_reasons:
                    reason_counts[r.kind] += 1

            slots.append(
                SlotFeasibility(
                    day=day,
                    start_block=block.code,
                    start_minute=p_start,
                    end_minute=p_end,
                    primary_start_block=primary_start_block,
                    partner_start_block=partner_start_block,
                    partner_start_minute=q_start,
                    partner_end_minute=q_end,
                    is_current=is_current,
                    valid=is_valid,
                    valid_rooms=tuple(valid_rooms),
                    blocking_reasons=tuple(slot_reasons),
                    swap_candidates=tuple(swaps),
                )
            )

    return FeasibilityResult(
        session_code=primary.code,
        occurrence=primary_place.occurrence,
        is_lab_pair=is_pair,
        partner_session_code=partner_place.session_code if is_pair and partner_place is not None else None,
        partner_occurrence=partner_place.occurrence if is_pair and partner_place is not None else None,
        is_combined=len(primary.section_codes) > 1,
        section_codes=tuple(primary.section_codes),
        teachers=tuple(primary.teachers),
        slots=tuple(slots),
        has_any_valid_move=any_valid_move,
        has_any_valid_swap=any_valid_swap,
        blocking_summary=tuple(reason_counts.most_common()),
    )
