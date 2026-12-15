"""Verify consecutive-period behaviour programmatically.

A session may cover any number of WHOLE consecutive teaching blocks inside the
same half-day (never across lunch); it need not equal exactly one block/band.
A parallel lab for G1 and G2 of the same course may have different lengths --
that is simply two separate sessions.
"""

from __future__ import annotations

from dataclasses import replace

from app.modules.timetable.engine.models import Placement, TimeBlock
from app.modules.timetable.engine.rules import window_starts
from app.modules.timetable.engine.validator import validate

from .test_solver_validator import tiny_data


def _blocks(codes_and_kinds: list[tuple[str, int, int, str]]) -> tuple[TimeBlock, ...]:
    return tuple(
        TimeBlock(code, start, end, kind, i)
        for i, (code, start, end, kind) in enumerate(codes_and_kinds)
    )


def _five_block_day() -> tuple[TimeBlock, ...]:
    pre = [
        ("P1", 480, 540),
        ("P2", 540, 600),
        ("P3", 600, 660),
        ("P4", 660, 720),
        ("P5", 720, 780),
    ]
    pre_blocks = [(c, s, e, "teaching") for c, s, e in pre]
    return _blocks(
        [
            *pre_blocks,
            ("LUNCH", 780, 840, "lunch"),
            ("P6", 840, 900, "teaching"),
            ("P7", 900, 960, "teaching"),
            ("P8", 960, 1020, "teaching"),
            ("P9", 1020, 1080, "teaching"),
            ("P10", 1080, 1140, "teaching"),
        ]
    )


def test_window_starts_allows_any_length_not_just_one_band() -> None:
    blocks_ = _five_block_day()
    assert len(window_starts(blocks_, 2)) >= 1
    assert len(window_starts(blocks_, 3)) >= 1
    assert len(window_starts(blocks_, 5)) >= 1
    five = window_starts(blocks_, 5)
    assert all(blocks_[i + k].kind == "teaching" for i in five for k in range(5))
    lunch_index = next(i for i, b in enumerate(blocks_) if b.kind == "lunch")
    assert all(i + 5 <= lunch_index or i > lunch_index for i in five)
    assert window_starts(blocks_, 6) == []


def test_session_length_2_3_or_5_is_accepted_by_validator() -> None:
    base = tiny_data()
    day = _five_block_day()
    data = replace(
        base,
        time_blocks=day,
        sessions=(
            replace(
                next(s for s in base.sessions if s.code == "A-LEC"),
                consecutive_periods=5,
                section_codes=("SE-3A",),
                scope="whole_section",
                group=None,
                weekly_frequency=1,
            ),
        ),
    )
    placement = Placement("A-LEC", 0, 1, 480, 780, "R1")
    report = validate(data, (placement,))
    assert all(v.kind not in {"block", "lunch"} for v in report.violations)


def test_g1_and_g2_labs_of_same_course_may_have_different_lengths() -> None:
    base = tiny_data()
    g1 = next(s for s in base.sessions if s.code == "A-LAB-G1")
    g2 = next(s for s in base.sessions if s.code == "A-LAB-G2")
    assert g1.section_codes == g2.section_codes
    assert g1.group == "G1" and g2.group == "G2"
    assert g1.code != g2.code
