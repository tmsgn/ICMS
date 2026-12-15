"""Real-data benchmark test (386 sessions, 30 sections, 136 teachers, 39 rooms)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from app.modules.timetable.engine.solver import SolveOptions, solve
from app.modules.timetable.engine.validator import validate

from ._workbook_loader import load_sample_workbook

SAMPLE_REAL = (
    Path(__file__).resolve().parents[4]
    / "docs"
    / "sample_data"
    / "sample_input_real.xlsx"
)


@pytest.fixture(scope="module")
def real_solved():
    assert SAMPLE_REAL.exists(), f"Missing real sample file at {SAMPLE_REAL}"
    data = load_sample_workbook(SAMPLE_REAL)
    result = solve(data, SolveOptions(time_limit_seconds=30, random_seed=1))
    return data, result


def test_real_data_dimensions_match_bdu_faculty(real_solved):
    data, _result = real_solved
    assert len(data.sessions) == 386
    assert len(data.sections) == 30
    assert len(data.teachers) == 136
    assert len(data.rooms) == 39


def test_real_data_solves_with_zero_violations(real_solved):
    data, result = real_solved
    assert result.status in {"OPTIMAL", "FEASIBLE"}, (
        result.status,
        result.diagnostics[:5],
    )
    expected_placements = sum(session.weekly_frequency for session in data.sessions)
    assert len(result.placements) == expected_placements
    report = validate(data, result.placements)
    assert report.ok, [
        f"[{v.kind}] {v.message}" for v in report.violations[:10]
    ]


def test_deliberately_broken_real_timetable_is_caught_by_validator(real_solved):
    data, result = real_solved
    assert len(result.placements) >= 2
    first = result.placements[0]
    # Force the second placement onto the exact same day/time/room as the first.
    broken_second = replace(
        result.placements[1],
        day=first.day,
        start=first.start,
        end=first.start + (result.placements[1].end - result.placements[1].start),
        room_code=first.room_code,
    )
    broken = (first, broken_second, *result.placements[2:])
    report = validate(data, broken)
    assert not report.ok
    assert report.count("room_clash") >= 1, report.as_dict()
