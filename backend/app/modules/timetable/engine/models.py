"""Plain in-memory dataclasses for one timetable problem. No database, no ORM, no web."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Issue:
    """One import error or warning, located exactly where the user can fix it."""

    sheet: str
    row: int
    column: str
    message: str

    def as_dict(self) -> dict[str, object]:
        return {
            "sheet": self.sheet,
            "row": self.row,
            "column": self.column,
            "message": self.message,
        }


@dataclass(frozen=True)
class Settings:
    title: str
    working_days: tuple[int, ...]
    solver_time_limit_seconds: int = 120
    ethiopian_time_labels: bool = False
    band_mode: bool = False
    # Objective weights (optional Settings keys; defaults match BDU calibration)
    w_gap: int = 10
    w_day_length: int = 1
    w_home_room: int = 120
    w_afternoon: int = 20
    # Soft morning/start-early weight (optimisation phase only)
    w_start: int = 8
    # Hard rule: at most one lab block per section per half-day (both phases)
    one_lab_per_half_day: bool = True
    # Deprecated legacy keys: still accepted so old workbooks load, ignored by solver.
    regen_tolerance_percent: int = 5
    regen_min_change_percent: int = 10
    random_seed: int | None = None  # blank = new random seed; used by first Generate
    # Soft room-stability weights (optimisation phase only; never cause infeasibility)
    w_extra_room: int = 80
    w_room_switch: int = 60
    # Engineering timetable band flexibility (safe defaults preserve strict Computing band mode)
    allow_single_period_in_band_mode: bool = True
    allow_cross_band_sessions: bool = False


@dataclass(frozen=True)
class TimeBlock:
    code: str
    start: int  # minutes since midnight
    end: int
    kind: str  # "teaching" or "lunch"
    row: int
    band: int | None = None  # band-mode group number; lunch has none
    label: str = ""  # printed time label; falls back to start-end


@dataclass(frozen=True)
class Teacher:
    name: str
    title: str
    available_days: tuple[int, ...]
    available_from: int | None
    available_to: int | None
    max_minutes_per_day: int | None
    max_minutes_per_week: int | None
    row: int
    # Optional university staff ID; used only for exact campus-lecturer linking.
    staff_id: str = ""


@dataclass(frozen=True)
class ReservedSlot:
    """One section-level blocked slot (e.g. Lab Prep / Seminar / Reserved)."""

    day: int  # 1 = Monday .. 6 = Saturday
    start: int  # minutes since midnight
    end: int
    label: str = "Reserved"


@dataclass(frozen=True)
class Room:
    code: str
    building: str
    capacity: int
    room_type: str
    features: tuple[str, ...]
    row: int
    display_name: str = ""
    room_types: tuple[str, ...] = ()

    @property
    def effective_room_types(self) -> tuple[str, ...]:
        """Deduplicated union of ``room_type`` and ``room_types`` preserving first spelling."""
        out: list[str] = []
        seen: set[str] = set()
        for raw in (self.room_type, *self.room_types):
            val = (raw or "").strip()
            norm = " ".join(val.casefold().split())
            if val and norm not in seen:
                seen.add(norm)
                out.append(val)
        return tuple(out)


@dataclass(frozen=True)
class Section:
    code: str
    program: str
    department: str
    year: int
    enrollment: int
    group1_enrollment: int
    group2_enrollment: int
    row: int
    display_name: str = ""
    home_room: str = ""  # optional room code; SOFT preference only
    home_rooms: tuple[str, ...] = ()  # optional multiple home room codes; SOFT preference
    reserved_slots: tuple[ReservedSlot, ...] = ()

    @property
    def effective_home_rooms(self) -> tuple[str, ...]:
        """Deduplicated union of ``home_room`` and ``home_rooms`` preserving first spelling."""
        out: list[str] = []
        seen: set[str] = set()
        for raw in (self.home_room, *self.home_rooms):
            val = (raw or "").strip()
            norm = " ".join(val.casefold().split())
            if val and norm not in seen:
                seen.add(norm)
                out.append(val)
        return tuple(out)


@dataclass(frozen=True)
class Course:
    code: str
    name: str
    credits: int | None
    row: int


@dataclass(frozen=True)
class Session:
    code: str
    course_code: str
    name: str
    session_type: str
    weekly_frequency: int
    consecutive_periods: int
    scope: str  # "whole_section" or "group"
    section_codes: tuple[str, ...]
    group: str | None  # "G1" or "G2" when scope == "group"
    teachers: tuple[str, ...]
    min_capacity: int
    required_room_type: str
    required_features: tuple[str, ...]
    row: int
    possible_starts: tuple[str, ...] = ()
    pair_key: str = ""  # non-empty key; exactly 2 sessions share it = a lab pair
    parallel_lab_key: str = ""  # non-empty key; sessions share exact same (day, start, end) in different rooms
    teacher_roles: tuple[tuple[str, str], ...] = ()  # ((teacher_name, "instructor" | "ta"), ...)
    instructor_attends_lab: bool = True  # TODO(rule): book instructor for full lab unless False & TA present

    @property
    def duration_minutes(self) -> int:
        return self.consecutive_periods * 60

    @property
    def weekly_periods(self) -> int:
        return self.consecutive_periods * self.weekly_frequency

    def effective_booked_teachers(self) -> tuple[str, ...]:
        """Teachers actually hard-clashed and workload-counted for this session.

        For lab/practical sessions where ``instructor_attends_lab`` is False and
        at least one listed teacher has role ``"ta"``, only the TA(s) are booked
        (while ``teachers`` still retains all names for schedule display).
        """
        if self.session_type.casefold() in {"lab", "prac", "practical"} and not self.instructor_attends_lab:
            role_map = {
                " ".join(name.casefold().split()): (role or "").strip().casefold()
                for name, role in self.teacher_roles
            }
            ta_teachers = tuple(
                name
                for name in self.teachers
                if role_map.get(" ".join(name.casefold().split())) == "ta"
            )
            if ta_teachers:
                return ta_teachers
        return self.teachers

    def occupied_groups(self) -> tuple[str, ...]:
        """Student-group keys this session occupies, e.g. ``('SE-3A G1',)``."""
        if self.scope == "whole_section":
            return tuple(
                f"{section} {group}"
                for section in self.section_codes
                for group in ("G1", "G2")
            )
        return tuple(f"{section} {self.group}" for section in self.section_codes)


@dataclass(frozen=True)
class Placement:
    """One scheduled occurrence. This is the only thing the validator trusts."""

    session_code: str
    occurrence: int  # 0-based
    day: int  # 1 = Monday
    start: int  # minutes since midnight
    end: int
    room_code: str


@dataclass(frozen=True)
class ExternalBooking:
    """One slot occupied by another faculty's published schedule."""

    resource_kind: str  # "room" | "teacher"
    resource_key: str  # local room code or teacher name (normalized key)
    day: int  # 1 = Monday .. 6 = Saturday
    start: int  # minutes since midnight
    end: int
    holder_faculty: str
    schedule_type: str  # "class" | "exam"
    label: str = ""


@dataclass(frozen=True)
class ImportData:
    settings: Settings
    time_blocks: tuple[TimeBlock, ...]
    teachers: dict[str, Teacher]
    rooms: dict[str, Room]
    sections: dict[str, Section]
    courses: dict[str, Course]
    sessions: tuple[Session, ...]
    external_bookings: tuple[ExternalBooking, ...] = ()

    @property
    def teaching_blocks(self) -> tuple[TimeBlock, ...]:
        return tuple(block for block in self.time_blocks if block.kind == "teaching")

    @property
    def group_keys(self) -> tuple[str, ...]:
        return tuple(
            f"{section.code} {group}"
            for section in self.sections.values()
            for group in ("G1", "G2")
        )


@dataclass(frozen=True)
class ImportResult:
    data: ImportData | None
    errors: tuple[Issue, ...]
    warnings: tuple[Issue, ...] = ()
    provided_settings_keys: frozenset[str] = frozenset()

    @property
    def ok(self) -> bool:
        return self.data is not None and not self.errors
