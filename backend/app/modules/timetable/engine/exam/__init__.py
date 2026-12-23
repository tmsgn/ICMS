"""Pure-Python exam scheduling engine (no importer, export, web, or DB imports)."""

from .adjust import ExamAdjustResult, move_exam, swap_exams
from .models import (
    ExamExternalBooking,
    ExamImportData,
    ExamImportResult,
    ExamInvigilator,
    ExamItem,
    ExamPlacement,
    ExamRoom,
    ExamSection,
    ExamSettings,
    ExamSlot,
    ExamSolveResult,
    effective_exam_capacity,
    exam_day_positions,
    exam_summary,
    slot_time_window,
    slots_overlap,
)
from .solver import solve_exams, solve_exams_joint
from .validator import EXAM_VALIDATOR_KINDS, validate_exams

__all__ = [
    "EXAM_VALIDATOR_KINDS",
    "ExamAdjustResult",
    "ExamExternalBooking",
    "ExamImportData",
    "ExamImportResult",
    "ExamInvigilator",
    "ExamItem",
    "ExamPlacement",
    "ExamRoom",
    "ExamSection",
    "ExamSettings",
    "ExamSlot",
    "ExamSolveResult",
    "exam_summary",
    "move_exam",
    "solve_exams",
    "solve_exams_joint",
    "swap_exams",
    "validate_exams",
]
