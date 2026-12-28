"""Pure-Python exam scheduling dataclasses and BDU policy helpers (no DB, no web, no openpyxl/reportlab)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import math
import re
from typing import Any

from ..ethiopian import (
    ethiopian_to_jdn,
    ethiopian_weekday,
    format_ethiopian_clock,
    parse_ethiopian_clock,
    parse_western_clock,
    try_parse_ethiopian_date,
)
from ..keys import normalize_key
from ..models import Issue

ExamKind = str  # "mid" | "final"

DEFAULT_BDU_YEAR_USUAL_SLOTS: tuple[tuple[str, str], ...] = (
    ("2", "8:00"),
    ("3+", "2:30"),
)

# Ethiopian 4:00 (10:00 AM Western = 600 min) is reserved for officer exceptions only.
EXCEPTION_ONLY_START_MINUTE = 600

_YEAR_PLUS_RE = re.compile(r"^\s*(\d+)\s*\+\s*$")


@dataclass(frozen=True)
class ExamSettings:
    title: str
    exam_days: tuple[str, ...]
    solver_time_limit_seconds: int = 60
    random_seed: int | None = None
    exam_duration_minutes: int = 90
    w_exam_room_stability: int = 100
    min_rest_days: int = 0
    min_rest_days_hard: bool = False
    seating_ratio: float = 1.0
    use_ethiopian_clock: bool = True
    semester: str = ""
    exam_kind: str = "mid"
    year_usual_slots: tuple[tuple[str, str], ...] = ()
    program_year_usual_slots: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class ExamSlot:
    code: str
    label: str
    order: int
    row: int
    start_minute: int | None = None
    duration_minutes: int | None = None
    is_exception_only: bool = False


@dataclass(frozen=True)
class ExamRoom:
    code: str
    building: str
    capacity: int
    row: int


@dataclass(frozen=True)
class ExamSection:
    code: str
    program: str
    year: int
    enrollment: int
    display_name: str
    row: int
    department: str = ""
    home_room: str = ""


@dataclass(frozen=True)
class ExamInvigilator:
    name: str
    available_days: tuple[str, ...]  # empty = all exam_days
    row: int


@dataclass(frozen=True)
class ExamItem:
    code: str
    course_code: str
    course_name: str
    section_codes: tuple[str, ...]
    common_group: str
    invigilators: tuple[str, ...]
    min_capacity: int
    row: int
    allowed_slot_codes: tuple[str, ...] = ()
    fixed_day: str = ""
    fixed_slot_code: str = ""
    rest_day_exception: bool = False
    rest_day_exception_reason: str = ""


@dataclass(frozen=True)
class ExamPlacement:
    exam_code: str
    day: str
    slot_code: str
    room_code: str


@dataclass(frozen=True)
class ExamExternalBooking:
    """One exam slot or time window occupied by another faculty's published schedule."""

    resource_kind: str  # "room" | "invigilator"
    resource_key: str  # local room code or invigilator name (normalized key)
    day: str  # Ethiopian date or day label
    start_minute: int  # -1 when untimed (slot_code match only)
    end_minute: int  # -1 when untimed (slot_code match only)
    slot_code: str = ""
    holder_faculty: str = ""
    schedule_type: str = "exam"  # "class" | "exam"
    label: str = ""


@dataclass(frozen=True)
class ExamImportData:
    settings: ExamSettings
    slots: tuple[ExamSlot, ...]
    rooms: dict[str, ExamRoom]
    sections: dict[str, ExamSection]
    invigilators: dict[str, ExamInvigilator]
    exams: tuple[ExamItem, ...]
    external_bookings: tuple[ExamExternalBooking, ...] = ()


@dataclass(frozen=True)
class ExamImportResult:
    data: ExamImportData | None
    errors: tuple[Issue, ...]
    warnings: tuple[Issue, ...] = ()

    @property
    def ok(self) -> bool:
        return self.data is not None and not self.errors


@dataclass(frozen=True)
class ExamSolveResult:
    status: str
    placements: tuple[ExamPlacement, ...]
    runtime_ms: int
    objective_value: float | None
    diagnostics: tuple[str, ...]
    seed: int
    cancelled: bool = False


def normalize_exam_kind(raw: str | None) -> str:
    val = (raw or "mid").strip().casefold()
    if val in {"final", "finals", "final_exam"}:
        return "final"
    return "mid"


def normalize_year_usual_slots(
    raw: dict[str, Any] | tuple[tuple[str, str], ...] | list[tuple[str, str]] | None,
) -> tuple[tuple[str, str], ...]:
    """Normalize a year -> usual-time/slot mapping into a canonical sorted tuple of pairs."""
    if not raw:
        return ()
    items = raw.items() if isinstance(raw, dict) else raw
    cleaned: dict[str, str] = {}
    for k, v in items:
        ks = str(k).strip()
        vs = str(v or "").strip()
        if ks and vs:
            cleaned[ks] = vs
    return tuple(sorted(cleaned.items(), key=lambda kv: kv[0]))


def year_usual_slots_dict(
    pairs: tuple[tuple[str, str], ...],
) -> dict[str, str]:
    return {k: v for k, v in pairs}


def normalize_program_year_usual_slots(
    raw: dict[str, Any]
    | list[dict[str, Any]]
    | tuple[tuple[str, str], ...]
    | list[tuple[str, str]]
    | None,
) -> tuple[tuple[str, str], ...]:
    """Normalize per-(program, year) usual exam times into sorted ``('Program:Year', 'H:MM')`` pairs.

    Accepts:
      - dict mapping ``'Program:Year'`` -> time string (e.g. ``{'EE:3': '2:30', 'CE:3': '8:00'}``)
      - list of dicts ``{'program': 'EE', 'year': '3', 'time': '2:30'}``
      - list/tuple of ``('EE:3', '2:30')`` pairs
    """
    if not raw:
        return ()
    cleaned: dict[str, str] = {}
    if isinstance(raw, dict):
        items = list(raw.items())
    elif isinstance(raw, list) and raw and isinstance(raw[0], dict):
        items = []
        for entry in raw:
            prog = str(entry.get("program") or "").strip()
            yr = str(entry.get("year") or "").strip()
            tm = str(entry.get("time") or entry.get("slot") or "").strip()
            if prog and yr and tm:
                items.append((f"{prog}:{yr}", tm))
    else:
        items = list(raw)  # type: ignore[arg-type]

    for k, v in items:
        ks = str(k).strip()
        vs = str(v or "").strip()
        if not ks or not vs or ":" not in ks:
            continue
        prog_part, yr_part = ks.rsplit(":", 1)
        prog_clean = " ".join(prog_part.split())
        yr_clean = yr_part.strip()
        if prog_clean and yr_clean:
            cleaned[f"{prog_clean}:{yr_clean}"] = vs
    return tuple(sorted(cleaned.items(), key=lambda kv: kv[0].casefold()))


def program_year_usual_slots_dict(
    pairs: tuple[tuple[str, str], ...],
) -> dict[str, str]:
    return {k: v for k, v in pairs}


def _match_year_rule(year: int, mapping: dict[str, str]) -> str | None:
    exact = mapping.get(str(int(year)))
    if exact:
        return exact
    best_threshold: int | None = None
    best_val: str | None = None
    for k, v in mapping.items():
        m = _YEAR_PLUS_RE.match(k)
        if m:
            thresh = int(m.group(1))
            if int(year) >= thresh and (best_threshold is None or thresh > best_threshold):
                best_threshold = thresh
                best_val = v
    return best_val


def usual_time_for_year(
    year: int | None,
    year_usual_slots: tuple[tuple[str, str], ...],
) -> str | None:
    """Resolve the configured usual time/slot for an academic ``year``.

    Checks exact year match first (e.g. ``'2'``), then the highest matching
    ``'N+'`` rule with ``year >= N`` (e.g. ``'3+'`` for years 3, 4, 5).
    """
    if year is None or not year_usual_slots:
        return None
    mapping = {str(k).strip(): str(v).strip() for k, v in year_usual_slots if str(v).strip()}
    return _match_year_rule(int(year), mapping)


def usual_time_for_section(
    section: ExamSection | None,
    year_usual_slots: tuple[tuple[str, str], ...],
    program_year_usual_slots: tuple[tuple[str, str], ...] = (),
) -> str | None:
    """Resolve the usual exam time for ``section``: program+year override first, year default second."""
    if section is None:
        return None
    yr = int(section.year) if section.year and section.year > 0 else None
    if yr is not None and program_year_usual_slots:
        by_prog: dict[str, dict[str, str]] = defaultdict(dict)
        for k, v in program_year_usual_slots:
            if ":" not in k or not str(v).strip():
                continue
            prog_part, yr_part = k.rsplit(":", 1)
            pk = normalize_key(prog_part)
            yk = yr_part.strip()
            if pk and yk:
                by_prog[pk][yk] = str(v).strip()
        for candidate in (section.program, section.department):
            ck = normalize_key(candidate)
            if ck and ck in by_prog:
                matched = _match_year_rule(yr, by_prog[ck])
                if matched:
                    return matched
    return usual_time_for_year(yr, year_usual_slots)


def parse_clock_spec(spec: str, *, use_ethiopian_clock: bool = True) -> int | None:
    """Parse a clock time string such as ``'2:30'`` or ``'8:00'`` to minutes since midnight."""
    raw = (spec or "").strip()
    if not raw or ":" not in raw:
        return None
    try:
        return parse_ethiopian_clock(raw) if use_ethiopian_clock else parse_western_clock(raw)
    except ValueError:
        return None


def slot_display_clock(slot: ExamSlot, *, use_ethiopian_clock: bool = True) -> str:
    if slot.start_minute is not None:
        if use_ethiopian_clock:
            return format_ethiopian_clock(slot.start_minute)
        h, m = divmod(slot.start_minute, 60)
        return f"{h:02d}:{m:02d}"
    return slot.label or slot.code


def slot_matches_spec(
    slot: ExamSlot,
    spec: str,
    *,
    use_ethiopian_clock: bool = True,
) -> bool:
    """Return True if ``slot`` matches ``spec`` by slot code OR by start clock time."""
    clean = (spec or "").strip()
    if not clean:
        return False
    if normalize_key(slot.code) == normalize_key(clean):
        return True
    target_min = parse_clock_spec(clean, use_ethiopian_clock=use_ethiopian_clock)
    if target_min is not None and slot.start_minute is not None:
        return int(slot.start_minute) == target_min
    return False


def slot_is_exception_only(slot: ExamSlot) -> bool:
    """Return True when a slot is marked exception-only (e.g. Ethiopian 4:00)."""
    return bool(slot.is_exception_only)


def exam_section_years(exam: ExamItem, data: ExamImportData) -> list[int]:
    """Return sorted distinct academic years of sections taking ``exam``."""
    years: set[int] = set()
    for sc in exam.section_codes:
        sec = data.sections.get(normalize_key(sc))
        if sec is not None and sec.year > 0:
            years.add(int(sec.year))
    return sorted(years)


def resolve_exam_slot_policy(
    exam: ExamItem,
    data: ExamImportData,
) -> dict[str, Any]:
    """Determine legal slot indices and BDU usual-time metadata for one exam.

    Precedence:
      1. Explicit officer overrides (``fixed_slot_code`` and/or ``allowed_slot_codes``)
         take precedence and MAY select exception-only slots (e.g. ``4:00``).
      2. Otherwise, exception-only slots are excluded and ``settings.year_usual_slots``
         restricts the exam to its year's usual time when matching slots exist.
    """
    slots = data.slots
    use_eth = bool(data.settings.use_ethiopian_clock)
    years = exam_section_years(exam, data)
    usual_specs: list[str] = []
    for sc in exam.section_codes:
        sec = data.sections.get(normalize_key(sc))
        spec = usual_time_for_section(
            sec,
            data.settings.year_usual_slots,
            data.settings.program_year_usual_slots,
        )
        if spec and spec not in usual_specs:
            usual_specs.append(spec)

    explicit_allowed = tuple(c.strip() for c in exam.allowed_slot_codes if c.strip())
    fixed_slot = (exam.fixed_slot_code or "").strip()
    has_explicit_override = bool(explicit_allowed or fixed_slot)

    # Check whether the configured year_usual_slots actually correspond to timed/coded slots
    # on this term (avoids breaking legacy synthetic untimed tests when year_usual_slots is set).
    matched_usual_indices: list[int] = []
    if len(usual_specs) == 1:
        matched_usual_indices = [
            idx
            for idx, s in enumerate(slots)
            if slot_matches_spec(s, usual_specs[0], use_ethiopian_clock=use_eth)
        ]

    if has_explicit_override:
        if explicit_allowed:
            allowed_indices = [
                idx
                for idx, s in enumerate(slots)
                if any(slot_matches_spec(s, a, use_ethiopian_clock=use_eth) for a in explicit_allowed)
            ]
        else:
            allowed_indices = list(range(len(slots)))
        if fixed_slot:
            fixed_indices = [
                idx
                for idx, s in enumerate(slots)
                if slot_matches_spec(s, fixed_slot, use_ethiopian_clock=use_eth)
            ]
            allowed_indices = [idx for idx in allowed_indices if idx in fixed_indices]
        return {
            "years": years,
            "usual_specs": usual_specs,
            "has_explicit_override": True,
            "has_year_conflict": False,
            "missing_usual_slot": False,
            "usual_slot_enforced": False,
            "legal_slot_indices": allowed_indices,
        }

    # No explicit officer override: exclude exception-only slots (e.g. 4:00)
    non_exception_indices = [idx for idx, s in enumerate(slots) if not slot_is_exception_only(s)]

    if len(usual_specs) > 1:
        return {
            "years": years,
            "usual_specs": usual_specs,
            "has_explicit_override": False,
            "has_year_conflict": True,
            "missing_usual_slot": False,
            "usual_slot_enforced": False,
            "legal_slot_indices": [],
        }

    if len(usual_specs) == 1:
        # Enforce usual time strictly when matching slot exists; if term has timed slots and
        # none match the configured usual time, report missing_usual_slot so we never silently relax.
        if matched_usual_indices:
            return {
                "years": years,
                "usual_specs": usual_specs,
                "has_explicit_override": False,
                "has_year_conflict": False,
                "missing_usual_slot": False,
                "usual_slot_enforced": True,
                "legal_slot_indices": matched_usual_indices,
            }
        has_timed_slots = any(s.start_minute is not None for s in slots)
        if has_timed_slots:
            return {
                "years": years,
                "usual_specs": usual_specs,
                "has_explicit_override": False,
                "has_year_conflict": False,
                "missing_usual_slot": True,
                "usual_slot_enforced": False,
                "legal_slot_indices": [],
            }

    return {
        "years": years,
        "usual_specs": usual_specs,
        "has_explicit_override": False,
        "has_year_conflict": False,
        "missing_usual_slot": False,
        "usual_slot_enforced": False,
        "legal_slot_indices": non_exception_indices,
    }


def find_cross_year_common_groups(data: ExamImportData) -> list[dict[str, Any]]:
    """Detect common exam groups (and multi-section exams) with multiple years OR conflicting usual times.

    Covers both cross-year groups (e.g. Year 2 at 8:00 vs Year 3 at 2:30) and same-year
    cross-program groups (e.g. 3rd EE at 2:30 vs 3rd CE at 8:00). Marks
    ``needs_officer_choice=True`` when member sections have conflicting usual times and
    the officer has not yet chosen a common slot via ``allowed_slot_codes`` or
    ``fixed_slot_code``.
    """
    use_eth = bool(data.settings.use_ethiopian_clock)
    groups: dict[str, list[ExamItem]] = defaultdict(list)
    group_display: dict[str, str] = {}

    for ex in data.exams:
        cg = ex.common_group.strip()
        if cg:
            k = normalize_key(cg)
            groups[k].append(ex)
            group_display.setdefault(k, cg)
        elif len(ex.section_codes) > 1:
            yrs = exam_section_years(ex, data)
            sec_usuals = {
                usual_time_for_section(
                    data.sections.get(normalize_key(sc)),
                    data.settings.year_usual_slots,
                    data.settings.program_year_usual_slots,
                )
                for sc in ex.section_codes
            }
            sec_usuals.discard(None)
            if len(yrs) > 1 or len(sec_usuals) > 1:
                k = f"__single__:{normalize_key(ex.code)}"
                groups[k].append(ex)
                group_display[k] = ex.course_code or ex.code

    results: list[dict[str, Any]] = []
    for g_key in sorted(groups):
        members = groups[g_key]
        sections_by_year: dict[int, list[str]] = defaultdict(list)
        usual_by_section: dict[str, str | None] = {}
        distinct_usual: list[str] = []
        usual_by_year_sets: dict[int, list[str]] = defaultdict(list)

        for ex in members:
            for sc in ex.section_codes:
                sec = data.sections.get(normalize_key(sc))
                yr = int(sec.year) if (sec is not None and sec.year > 0) else 0
                if yr > 0 and sc not in sections_by_year[yr]:
                    sections_by_year[yr].append(sc)
                u = usual_time_for_section(
                    sec,
                    data.settings.year_usual_slots,
                    data.settings.program_year_usual_slots,
                )
                usual_by_section[sc] = u
                if u:
                    if u not in distinct_usual:
                        distinct_usual.append(u)
                    if yr > 0 and u not in usual_by_year_sets[yr]:
                        usual_by_year_sets[yr].append(u)

        years = sorted(sections_by_year)
        has_time_conflict = len(distinct_usual) > 1
        if len(years) <= 1 and not has_time_conflict:
            continue

        usual_by_year: dict[str, str | None] = {}
        for yr in years:
            u_list = usual_by_year_sets.get(yr, [])
            if len(u_list) == 1:
                usual_by_year[str(yr)] = u_list[0]
            elif len(u_list) > 1:
                usual_by_year[str(yr)] = " / ".join(u_list)
            else:
                usual_by_year[str(yr)] = usual_time_for_year(yr, data.settings.year_usual_slots)

        # Determine if officer already chose a shared explicit slot for all members
        member_explicit_sets: list[set[str]] = []
        all_have_explicit = True
        for ex in members:
            explicit_codes: list[str] = []
            if ex.fixed_slot_code.strip():
                explicit_codes = [ex.fixed_slot_code.strip()]
            elif ex.allowed_slot_codes:
                explicit_codes = [c.strip() for c in ex.allowed_slot_codes if c.strip()]
            if not explicit_codes:
                all_have_explicit = False
                break
            matched_codes = {
                s.code
                for s in data.slots
                if any(slot_matches_spec(s, c, use_ethiopian_clock=use_eth) for c in explicit_codes)
            }
            if not matched_codes:
                matched_codes = set(explicit_codes)
            member_explicit_sets.append(matched_codes)

        chosen_slot_codes: list[str] = []
        if all_have_explicit and member_explicit_sets:
            common_chosen = set.intersection(*member_explicit_sets)
            if common_chosen:
                slot_order = {s.code: s.order for s in data.slots}
                chosen_slot_codes = sorted(common_chosen, key=lambda c: (slot_order.get(c, 999), c))

        course_codes = sorted({ex.course_code for ex in members if ex.course_code})
        course_names = sorted({ex.course_name for ex in members if ex.course_name})
        results.append(
            {
                "common_group": group_display[g_key],
                "is_common_group": not g_key.startswith("__single__:"),
                "exam_codes": [ex.code for ex in members],
                "course_codes": course_codes,
                "course_names": course_names,
                "years": years,
                "sections_by_year": {str(yr): sorted(secs) for yr, secs in sorted(sections_by_year.items())},
                "usual_times_by_year": usual_by_year,
                "usual_times_by_section": dict(sorted(usual_by_section.items())),
                "distinct_usual_times": distinct_usual,
                "has_time_conflict": has_time_conflict,
                "chosen_slot_codes": chosen_slot_codes,
                "chosen_slot_code": chosen_slot_codes[0] if len(chosen_slot_codes) == 1 else None,
                "needs_officer_choice": has_time_conflict and len(chosen_slot_codes) == 0,
            }
        )
    return results


def effective_exam_capacity(exam: ExamItem, data: ExamImportData) -> int:
    """Return required seat capacity for ``exam``.

    Uses explicit ``exam.min_capacity`` when > 0; otherwise derives from the sum
    of enrolled students across ``exam.section_codes`` multiplied by
    ``data.settings.seating_ratio`` (minimum 1).
    """
    if exam.min_capacity and exam.min_capacity > 0:
        return int(exam.min_capacity)
    total = 0
    for sc in exam.section_codes:
        sec = data.sections.get(normalize_key(sc))
        if sec is not None and sec.enrollment > 0:
            total += sec.enrollment
    ratio = max(0.01, float(data.settings.seating_ratio))
    return max(1, math.ceil(total * ratio))


def slot_time_window(slot: ExamSlot, default_duration: int) -> tuple[int, int] | None:
    """Return ``(start_minute, end_minute)`` when ``slot.start_minute`` is set."""
    if slot.start_minute is None:
        return None
    dur = (
        int(slot.duration_minutes)
        if slot.duration_minutes is not None and slot.duration_minutes > 0
        else max(1, int(default_duration))
    )
    return (int(slot.start_minute), int(slot.start_minute) + dur)


def slots_overlap(a: ExamSlot, b: ExamSlot, default_duration: int) -> bool:
    """Return True if two slots have overlapping ``[start, end)`` time intervals."""
    wa = slot_time_window(a, default_duration)
    wb = slot_time_window(b, default_duration)
    if wa is None or wb is None:
        return False
    return wa[0] < wb[1] and wb[0] < wa[1]


def earliest_normal_exam_day(exam_days: tuple[str, ...]) -> tuple[str, int] | None:
    """Return ``(day_str, jdn)`` for the earliest Ethiopian date in ``exam_days``, or None."""
    best: tuple[str, int] | None = None
    for d in exam_days:
        ed = try_parse_ethiopian_date(d)
        if ed is None:
            continue
        jdn = ethiopian_to_jdn(ed)
        if best is None or jdn < best[1]:
            best = (d, jdn)
    return best


def is_early_exam_date(day_str: str, exam_days: tuple[str, ...]) -> bool:
    """Return True if ``day_str`` is a valid non-Sunday Ethiopian date strictly before ``exam_days``.

    Officers may fix an individual exam before the normal exam period when class and
    teacher agree to take it early; Sundays are never allowed.
    """
    raw = (day_str or "").strip()
    if not raw:
        return False
    ed = try_parse_ethiopian_date(raw)
    if ed is None or ethiopian_weekday(ed) == "Sunday":
        return False
    earliest = earliest_normal_exam_day(exam_days)
    if earliest is None:
        return False
    jdn = ethiopian_to_jdn(ed)
    if jdn >= earliest[1]:
        return False
    normal_keys = {normalize_key(d) for d in exam_days}
    return normalize_key(raw) not in normal_keys


def same_exam_day(day_a: str, day_b: str) -> bool:
    """Compare two exam day strings by normalized key OR identical Ethiopian calendar date."""
    if normalize_key(day_a) == normalize_key(day_b):
        return True
    ea = try_parse_ethiopian_date(day_a)
    eb = try_parse_ethiopian_date(day_b)
    return ea is not None and eb is not None and ethiopian_to_jdn(ea) == ethiopian_to_jdn(eb)


def effective_exam_days(data: ExamImportData) -> tuple[str, ...]:
    """Return normal ``exam_days`` prefixed chronologically by any early pinned exam dates."""
    normal = tuple(data.settings.exam_days)
    early_by_jdn: dict[int, str] = {}
    for ex in data.exams:
        fday = (ex.fixed_day or "").strip()
        if fday and is_early_exam_date(fday, normal):
            ed = try_parse_ethiopian_date(fday)
            if ed is not None:
                jdn = ethiopian_to_jdn(ed)
                early_by_jdn.setdefault(jdn, fday)
    if not early_by_jdn:
        return normal
    early_sorted = tuple(early_by_jdn[j] for j in sorted(early_by_jdn))
    return early_sorted + normal


def exam_day_positions(exam_days: tuple[str, ...]) -> list[int]:
    """Return integer day positions: real Ethiopian JDN if all days parse, else 0..N-1."""
    parsed = [try_parse_ethiopian_date(d) for d in exam_days]
    if parsed and all(p is not None for p in parsed):
        return [ethiopian_to_jdn(p) for p in parsed if p is not None]
    return list(range(len(exam_days)))


def max_spaced_exams_in_days(exam_days: tuple[str, ...], min_rest_days: int) -> int:
    """Compute exact maximum number of exams one section can sit in ``exam_days`` with ``min_rest_days``."""
    if not exam_days:
        return 0
    min_gap = max(1, int(min_rest_days) + 1)
    positions = sorted(set(exam_day_positions(exam_days)))
    count = 0
    last_pos: int | None = None
    for pos in positions:
        if last_pos is None or (pos - last_pos) >= min_gap:
            count += 1
            last_pos = pos
    return count


def exam_summary(data: ExamImportData) -> dict[str, object]:
    common_groups = {
        normalize_key(e.common_group) for e in data.exams if e.common_group.strip()
    }
    return {
        "title": data.settings.title,
        "exam_kind": data.settings.exam_kind,
        "exam_days": list(data.settings.exam_days),
        "slots": len(data.slots),
        "rooms": len(data.rooms),
        "sections": len(data.sections),
        "invigilators": len(data.invigilators),
        "exams": len(data.exams),
        "common_groups": len(common_groups),
        "solver_time_limit_seconds": data.settings.solver_time_limit_seconds,
    }
