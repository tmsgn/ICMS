"""Thorough tests for canonical student ID normalisation and StudentRepository upsert."""

from __future__ import annotations

import pytest

from app.core.student_id import normalise
from app.core.students import StudentRepository


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("BDU1602534", "BDU1602534"),
        ("bdu1602534", "BDU1602534"),
        ("Bdu1602534", "BDU1602534"),
        ("1602534", "BDU1602534"),
        ("  1602534  ", "BDU1602534"),
        ("bdu 1602534", "BDU1602534"),
        ("BDU   1602534", "BDU1602534"),
        ("BDU/1602534", "BDU1602534"),
        ("bdu/1602534", "BDU1602534"),
        ("BDU / 1602534", "BDU1602534"),
        (1602534, "BDU1602534"),
        (1602534.0, "BDU1602534"),
        ("1602534.0", "BDU1602534"),
        ("0123456", "BDU0123456"),
        ("BDU0123456", "BDU0123456"),
    ],
)
def test_normalise_valid_student_ids(raw: object, expected: str) -> None:
    assert normalise(raw) == expected


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "",
        "   ",
        True,
        False,
        123456,
        12345678,
        -1602534,
        1602534.5,
        float("nan"),
        float("inf"),
        "BDU123456",
        "BDU12345678",
        "AAU1602534",
        "BDU160253A",
        "BDU-1602534",
        "BDU//1602534",
        "160 2534",
        ["BDU1602534"],
    ],
)
def test_normalise_rejects_invalid_student_ids(bad: object) -> None:
    with pytest.raises(ValueError):
        normalise(bad)


def test_student_repository_upsert_create_update_unchanged(sqlite_db) -> None:
    db, _LocalSession, _eng = sqlite_db

    student, status1 = StudentRepository.upsert(
        db, student_id="bdu/1602534", full_name="Abebe Kebede", department="Computing"
    )
    assert status1 == "created"
    assert student.student_id == "BDU1602534"
    assert student.full_name == "Abebe Kebede"

    # Re-upsert same values with numeric Excel cell -> unchanged
    student2, status2 = StudentRepository.upsert(
        db, student_id=1602534.0, full_name="Abebe Kebede", department="Computing"
    )
    assert status2 == "unchanged"
    assert student2.id == student.id

    # Blank optional fields do not overwrite existing values
    student3, status3 = StudentRepository.upsert(
        db, student_id="1602534", full_name="", department=None
    )
    assert status3 == "unchanged"
    assert student3.full_name == "Abebe Kebede"
    assert student3.department == "Computing"

    # Changing department -> updated
    student4, status4 = StudentRepository.upsert(
        db, student_id="BDU 1602534", department="Software Engineering"
    )
    assert status4 == "updated"
    assert student4.department == "Software Engineering"
    assert len(StudentRepository.list_all(db)) == 1
