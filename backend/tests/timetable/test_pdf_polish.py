"""Tests for PDF export polish: teacher title de-dup, room type formatting, draft stamp, outline, and scope param."""

from __future__ import annotations

import re
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pymupdf
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base, build_engine, get_db
from app.core.faculties import get_or_create_default_faculty
import app.core.models  # noqa: F401
from app.core.roles import ROLE_TIMETABLE_OFFICER
from app.core.security import User, create_access_token, hash_password
from app.main import create_app
from app.modules.timetable.engine.keys import normalize_key
from app.modules.timetable.engine.models import Room, Teacher
from app.modules.timetable.engine.solver import SolveOptions, solve
from app.modules.timetable.engine.validator import validate
from app.modules.timetable.export import (
    ExportOptions,
    export_pdf,
    format_room_header,
    format_room_type,
    format_teacher_header,
    format_teacher_label,
)
from app.modules.timetable.importer import read_workbook
from app.modules.timetable.importers import upsert_import_data_into_term
from app.modules.timetable.models import TTTerm
from app.modules.timetable.repository import load_term_import_data, publish_version, save_solver_version
from app.modules.timetable.template import template_bytes

from tests.core.conftest import SyncASGIClient
from tests.timetable.engine.test_solver_validator import tiny_data, valid_placements


SAMPLE_REAL = Path(__file__).resolve().parents[3] / "docs" / "sample_data" / "sample_input_real.xlsx"


# ------------------------------------------------------- teacher title de-dup


@pytest.mark.parametrize(
    ("name", "title", "expected_label", "expected_suffix"),
    [
        ("Dr. Sample A", "Dr.", "Dr. Sample A", None),
        ("Dr Sample A", "Dr.", "Dr Sample A", None),
        ("Prof. Sample B", "Dr.", "Prof. Sample B", None),
        ("Prof. Sample B", "Prof.", "Prof. Sample B", None),
        ("Mr. Sample C", "Mr", "Mr. Sample C", None),
        ("Sample D", "Dr.", "Dr. Sample D", None),
        ("Instructor 001", "Lecturer", "Instructor 001", "Lecturer"),
        ("Dr. Sample E", "", "Dr. Sample E", None),
        ("Assistant Professor Sample F", "Assistant Professor", "Assistant Professor Sample F", None),
    ],
)
def test_format_teacher_label_deduplicates_and_respects_existing_honorific(
    name: str,
    title: str,
    expected_label: str,
    expected_suffix: str | None,
) -> None:
    label, suffix = format_teacher_label(name, title)
    assert label == expected_label
    assert suffix == expected_suffix


def test_teacher_headers_in_pdf_never_duplicate_or_conflict_honorifics() -> None:
    base = tiny_data()
    # Rename Alice -> "Dr. Alice" (title "Dr.") and Bob -> "Prof. Bob" (title "Dr.")
    sessions = tuple(
        replace(
            s,
            teachers=tuple(
                {"Alice": "Dr. Alice", "Bob": "Prof. Bob"}.get(t, t) for t in s.teachers
            ),
        )
        for s in base.sessions
    )
    teachers = {
        normalize_key("Dr. Alice"): Teacher("Dr. Alice", "Dr.", (1, 2, 3), None, None, 120, 600, 2),
        normalize_key("Prof. Bob"): Teacher("Prof. Bob", "Dr.", (1, 2, 3), None, None, 120, 600, 3),
        normalize_key("Carol"): Teacher("Carol", "Lecturer", (1, 2, 3), None, None, 120, 600, 4),
        normalize_key("Dave"): Teacher("Dave", "Mr.", (1, 2), None, None, 240, 400, 5),
    }
    data = replace(base, teachers=teachers, sessions=sessions)

    blob = export_pdf(
        data, valid_placements(), ExportOptions(sections=False, teachers=True, rooms=False)
    )
    with pymupdf.open(stream=blob, filetype="pdf") as doc:
        texts = [page.get_text() for page in doc]

    alice_page = next(t for t in texts if "Dr. Alice" in t)
    assert "Teacher: Dr. Alice |" in alice_page
    assert "| Dr." not in alice_page
    assert alice_page.count("Dr. Alice") >= 1

    bob_page = next(t for t in texts if "Prof. Bob" in t)
    assert "Teacher: Prof. Bob |" in bob_page
    assert "Dr." not in bob_page
    assert "| Prof." not in bob_page

    carol_page = next(t for t in texts if "Teacher: Carol" in t)
    assert "Teacher: Carol | Lecturer |" in carol_page

    dave_page = next(t for t in texts if "Mr. Dave" in t)
    assert "Teacher: Mr. Dave |" in dave_page
    assert "| Mr." not in dave_page


def test_format_teacher_header_zero_sessions_note() -> None:
    label, header = format_teacher_header("Prof. Sample", "Dr.", 0, has_sessions=False)
    assert label == "Prof. Sample"
    assert header == "Teacher: Prof. Sample | 0 scheduled period(s) | no scheduled sessions"


# ------------------------------------------------------- room type Title Case


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("advanced_programming_lab", "Advanced Programming Lab"),
        ("lecture_hall", "Lecture Hall"),
        ("software_testing_lab", "Software Testing Lab"),
        ("data_science_lab", "Data Science Lab"),
        ("it_lab", "IT Lab"),
        ("", ""),
    ],
)
def test_format_room_type_title_case(raw: str, expected: str) -> None:
    assert format_room_type(raw) == expected


def test_room_pages_print_title_case_never_snake_case() -> None:
    base = tiny_data()
    rooms = {
        normalize_key("R1"): Room("R1", "Main", 60, "lecture_hall", ("PROJECTOR",), 2),
        normalize_key("R2"): Room("R2", "Lab", 40, "advanced_programming_lab", ("GPU", "PROJECTOR"), 3),
        normalize_key("R3"): Room("R3", "", 20, "software_testing_lab", ("GPU",), 4),
    }
    sessions = tuple(
        replace(s, required_room_type="advanced_programming_lab")
        if s.code in {"A-LAB-G1", "C-TUT"}
        else replace(s, required_room_type="software_testing_lab")
        if s.code == "A-LAB-G2"
        else s
        for s in base.sessions
    )
    data = replace(base, rooms=rooms, sessions=sessions)
    assert "|  |" not in format_room_header(rooms[normalize_key("R3")])

    blob = export_pdf(
        data, valid_placements(), ExportOptions(sections=False, teachers=False, rooms=True)
    )
    with pymupdf.open(stream=blob, filetype="pdf") as doc:
        full_text = "\n".join(page.get_text() for page in doc)

    assert "Lecture Hall" in full_text
    assert "Advanced Programming Lab" in full_text
    assert "Software Testing Lab" in full_text
    assert not re.search(r"\b[a-z]+_[a-z_]+\b", full_text), full_text


def test_real_sample_pdf_has_no_snake_case_room_types_and_valid_bookmarks() -> None:
    parsed = read_workbook(SAMPLE_REAL)
    assert parsed.ok and parsed.data is not None
    data = parsed.data
    solved = solve(data, SolveOptions(time_limit_seconds=30, random_seed=1))
    assert solved.status in {"OPTIMAL", "FEASIBLE"}, solved.diagnostics
    report = validate(data, solved.placements)
    assert report.ok

    blob = export_pdf(
        data,
        solved.placements,
        ExportOptions.from_scope("full"),
        version=1,
        report=report,
        is_draft=True,
    )
    used_rooms = {normalize_key(p.room_code) for p in solved.placements}
    with pymupdf.open(stream=blob, filetype="pdf") as doc:
        assert doc.page_count == len(data.sections) + len(data.teachers) + len(used_rooms)
        toc = doc.get_toc()
        top_levels = [title for level, title, _page in toc if level == 1]
        assert top_levels == ["Sections", "Teachers", "Rooms"]
        # Every page has DRAFT stamp
        for page in doc:
            assert "DRAFT" in page.get_text()
        # Room pages contain no snake_case room_type identifiers
        room_start_page = next(page for level, title, page in toc if level == 1 and title == "Rooms")
        for pno in range(room_start_page - 1, doc.page_count):
            header_line = doc[pno].get_text()
            for rtype in {r.room_type for r in data.rooms.values()}:
                assert rtype not in header_line, f"Raw room_type {rtype!r} leaked on page {pno + 1}"


# ------------------------------------------------------- draft stamp & outline


def test_draft_stamp_present_only_when_unpublished() -> None:
    data = tiny_data()
    placements = valid_placements()

    draft_blob = export_pdf(data, placements, ExportOptions.from_scope("full"), version=1, is_draft=True)
    pub_blob = export_pdf(data, placements, ExportOptions.from_scope("full"), version=1, is_draft=False)

    with pymupdf.open(stream=draft_blob, filetype="pdf") as doc:
        assert doc.page_count == 10  # 3 sections + 4 teachers + 3 used rooms
        for page in doc:
            assert "DRAFT" in page.get_text()

    with pymupdf.open(stream=pub_blob, filetype="pdf") as doc:
        assert doc.page_count == 10
        for page in doc:
            assert "DRAFT" not in page.get_text()


def test_pdf_outline_bookmarks_link_to_matching_pages() -> None:
    data = tiny_data()
    placements = valid_placements()
    blob = export_pdf(data, placements, ExportOptions.from_scope("full"), version=1)

    with pymupdf.open(stream=blob, filetype="pdf") as doc:
        toc = doc.get_toc()
        top_entries = [(title, page) for level, title, page in toc if level == 1]
        assert top_entries == [("Sections", 1), ("Teachers", 4), ("Rooms", 8)]

        children = [(title, page) for level, title, page in toc if level == 2]
        assert len(children) == 10
        for title, page_no in children:
            page_text = doc[page_no - 1].get_text()
            assert title in page_text, f"Bookmark {title!r} -> page {page_no} missing label"

    for scope, expected_group, expected_count in (
        ("sections", "Sections", 3),
        ("teachers", "Teachers", 4),
        ("rooms", "Rooms", 3),
    ):
        scoped_blob = export_pdf(data, placements, ExportOptions.from_scope(scope))
        with pymupdf.open(stream=scoped_blob, filetype="pdf") as doc:
            assert doc.page_count == expected_count
            top = [title for level, title, _p in doc.get_toc() if level == 1]
            assert top == [expected_group]


# ------------------------------------------------------- API scope & draft tests


def test_api_pdf_export_scope_filtering_422_and_draft_stamp(tmp_path: Path) -> None:
    db_file = tmp_path / "tt_pdf_polish.db"
    eng = build_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=eng)
    Local = sessionmaker(bind=eng, autocommit=False, autoflush=False, expire_on_commit=False)
    app = create_app()

    def _override():
        s: Session = Local()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override
    db = Local()
    try:
        computing = get_or_create_default_faculty(db)
        user = User(
            username="pdf_officer",
            email=None,
            password_hash=hash_password("Pass!123"),
            role=ROLE_TIMETABLE_OFFICER,
            faculty_id=computing.id,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        headers = {"Authorization": f"Bearer {create_access_token(user)}"}

        parsed = read_workbook(BytesIO(template_bytes()))
        assert parsed.ok and parsed.data is not None
        term = TTTerm(faculty_id=computing.id, name="PDF Polish Term", academic_year="2019 EC", semester="1", created_by=user.id)
        db.add(term)
        db.commit()
        db.refresh(term)
        upsert_import_data_into_term(db, term, parsed.data)
        db.commit()

        loaded = load_term_import_data(db, term.id)
        solved = solve(loaded, SolveOptions(time_limit_seconds=10, random_seed=1))
        report = validate(loaded, solved.placements)
        assert report.ok
        ver, _ = save_solver_version(db, term.id, solved, report, seed=1, created_by=user.id)
        db.commit()

        n_sections = len(loaded.sections)
        n_teachers = len(loaded.teachers)
        n_used_rooms = len({normalize_key(p.room_code) for p in solved.placements})

        client = SyncASGIClient(app)

        # Default (no scope) -> full, draft stamped
        r_default = client.get(f"/timetable/versions/{ver.id}/export/pdf", headers=headers)
        assert r_default.status_code == 200
        with pymupdf.open(stream=r_default.content, filetype="pdf") as doc:
            assert doc.page_count == n_sections + n_teachers + n_used_rooms
            assert all("DRAFT" in p.get_text() for p in doc)
            assert [t for lvl, t, _p in doc.get_toc() if lvl == 1] == ["Sections", "Teachers", "Rooms"]

        # Explicit scopes
        for scope, expected_pages, expected_group in (
            ("full", n_sections + n_teachers + n_used_rooms, ["Sections", "Teachers", "Rooms"]),
            ("sections", n_sections, ["Sections"]),
            ("teachers", n_teachers, ["Teachers"]),
            ("rooms", n_used_rooms, ["Rooms"]),
        ):
            r = client.get(f"/timetable/versions/{ver.id}/export/pdf?scope={scope}", headers=headers)
            assert r.status_code == 200, (scope, r.status_code, r.text)
            with pymupdf.open(stream=r.content, filetype="pdf") as doc:
                assert doc.page_count == expected_pages
                assert [t for lvl, t, _p in doc.get_toc() if lvl == 1] == expected_group

        # Invalid scope -> 422
        r_bad = client.get(f"/timetable/versions/{ver.id}/export/pdf?scope=invalid", headers=headers)
        assert r_bad.status_code == 422

        # Publish -> DRAFT stamp disappears
        publish_version(db, ver.id)
        db.commit()
        r_pub = client.get(f"/timetable/versions/{ver.id}/export/pdf?scope=sections", headers=headers)
        assert r_pub.status_code == 200
        with pymupdf.open(stream=r_pub.content, filetype="pdf") as doc:
            assert doc.page_count == n_sections
            assert all("DRAFT" not in p.get_text() for p in doc)
    finally:
        db.close()
        eng.dispose()


def test_duplicate_room_names_disambiguated_in_pdf_and_excel() -> None:
    from openpyxl import load_workbook
    from app.modules.timetable.export import export_excel

    base = tiny_data()
    rooms = {
        normalize_key("R1"): Room("R1", "Main", 60, "lecture_hall", ("PROJECTOR",), 2, display_name="Korea Dual-Use Lab"),
        normalize_key("R2"): Room("R2", "Lab", 40, "project_lab", ("GPU", "PROJECTOR"), 3, display_name="Database Lab"),
        normalize_key("R3"): Room("R3", "Lab", 20, "project_lab", ("GPU",), 4, display_name="Database Lab"),
    }
    data = replace(base, rooms=rooms)
    placements = valid_placements()

    # PDF (Sections + Teachers + Rooms)
    blob = export_pdf(data, placements, ExportOptions.from_scope("full"), version=1)
    with pymupdf.open(stream=blob, filetype="pdf") as doc:
        toc = doc.get_toc()
        room_bookmarks = [title for level, title, _page in toc if level == 2 and title in {
            "Korea Dual-Use Lab", "Database Lab (R2)", "Database Lab (R3)"
        }]
        assert room_bookmarks == ["Korea Dual-Use Lab", "Database Lab (R2)", "Database Lab (R3)"]
        full_text = "\n".join(page.get_text() for page in doc)
        assert "Database Lab (R2)" in full_text
        assert "Database Lab (R3)" in full_text
        assert "Room: Database Lab (R2)" in full_text
        assert "Room: Database Lab (R3)" in full_text
        assert "Room: Korea Dual-Use Lab" in full_text
        # No bare ambiguous "Room: Database Lab |" header anywhere
        assert "Room: Database Lab |" not in full_text

    # Excel (section sheet + Teachers/Rooms summary sheets)
    xl_blob = export_excel(data, placements, version=1)
    wb = load_workbook(BytesIO(xl_blob))
    room_col = [str(row[0].value or "") for row in wb["Rooms"].iter_rows(min_row=2)]
    assert "Database Lab (R2)" in room_col
    assert "Database Lab (R3)" in room_col
    assert "Korea Dual-Use Lab" in room_col
    assert "Database Lab" not in room_col
    teacher_room_col = [str(row[7].value or "") for row in wb["Teachers"].iter_rows(min_row=2)]
    assert "Database Lab (R2)" in teacher_room_col
    assert "Database Lab (R3)" in teacher_room_col
    assert "Database Lab" not in teacher_room_col
