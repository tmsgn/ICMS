"""Pure-Python exam scheduling dataclasses (no DB, no web, no openpyxl/reportlab)."""

from __future__ import annotations

from dataclasses import dataclass

from ..keys import normalize_key
from ..models import Issue


@dataclass(frozen=True)
class ExamSettings:
    title: str
    exam_days: tuple[str, ...]
    solver_time_limit_seconds: int = 60
    random_seed: int | None = None


@dataclass(frozen=True)
class ExamSlot:
    code: str
    label: str
    order: int
    row: int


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


@dataclass(frozen=True)
class ExamPlacement:
    exam_code: str
    day: str
    slot_code: str
    room_code: str


@dataclass(frozen=True)
class ExamImportData:
    settings: ExamSettings
    slots: tuple[ExamSlot, ...]
    rooms: dict[str, ExamRoom]
    sections: dict[str, ExamSection]
    invigilators: dict[str, ExamInvigilator]
    exams: tuple[ExamItem, ...]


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
