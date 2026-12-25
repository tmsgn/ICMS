"""Pure-Python exam scheduling dataclasses (no DB, no web, no openpyxl/reportlab)."""

from __future__ import annotations

from dataclasses import dataclass
import math

from ..ethiopian import ethiopian_to_jdn, try_parse_ethiopian_date
from ..keys import normalize_key
from ..models import Issue


@dataclass(frozen=True)
class ExamSettings:
    title: str
    exam_days: tuple[str, ...]
    solver_time_limit_seconds: int = 60
    random_seed: int | None = None
    exam_duration_minutes: int = 90
    w_exam_room_stability: int = 30
    w_exam_slot_balance: int = 5
    min_rest_days: int = 0
    min_rest_days_hard: bool = False
    seating_ratio: float = 1.0
    use_ethiopian_clock: bool = True
    semester: str = ""


@dataclass(frozen=True)
class ExamSlot:
    code: str
    label: str
    order: int
    row: int
    start_minute: int | None = None
    duration_minutes: int | None = None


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


def exam_day_positions(exam_days: tuple[str, ...]) -> list[int]:
    """Return integer day positions: real Ethiopian JDN if all days parse, else 0..N-1."""
    parsed = [try_parse_ethiopian_date(d) for d in exam_days]
    if parsed and all(p is not None for p in parsed):
        return [ethiopian_to_jdn(p) for p in parsed if p is not None]
    return list(range(len(exam_days)))


def exam_summary(data: ExamImportData) -> dict[str, object]:
    common_groups = {
        normalize_key(e.common_group) for e in data.exams if e.common_group.strip()
    }
    return {
        "title": data.settings.title,
        "exam_days": list(data.settings.exam_days),
        "slots": len(data.slots),
        "rooms": len(data.rooms),
        "sections": len(data.sections),
        "invigilators": len(data.invigilators),
        "exams": len(data.exams),
        "common_groups": len(common_groups),
        "solver_time_limit_seconds": data.settings.solver_time_limit_seconds,
    }
