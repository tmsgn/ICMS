"""Part 3 tests: Exam PDF and Excel export from stored exam version (refused while violations exist)."""

from __future__ import annotations

import time
from io import BytesIO
from pathlib import Path

import pymupdf
import pytest
from openpyxl import load_workbook
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base, build_engine, get_db
from app.core.faculties import get_or_create_default_faculty
import app.core.models  # noqa: F401
from app.core.roles import ALL_ROLES, ROLE_ADMIN, ROLE_TIMETABLE_OFFICER
from app.core.security import User, create_access_token, hash_password
from app.main import create_app
from app.modules.timetable.models import TTViolation
from app.modules.timetable.template import template_bytes

from tests.core.conftest import SyncASGIClient


@pytest.fixture
def exam_env(tmp_path: Path):
    db_file = tmp_path / "tt_exam_export.db"
    eng = build_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=eng)
    Local = sessionmaker(bind=eng, autocommit=False, autoflush=False, expire_on_commit=False)
    application = create_app()

    def _override():
        s: Session = Local()
        try:
            yield s
        finally:
            s.close()

    application.dependency_overrides[get_db] = _override
    db = Local()
    try:
        yield db, SyncASGIClient(application)
    finally:
        db.close()
        eng.dispose()


def _hdr(db: Session, role: str, username: str) -> dict[str, str]:
    fac_id = get_or_create_default_faculty(db).id if role == ROLE_TIMETABLE_OFFICER else None
    u = User(
        username=username,
        email=None,
        password_hash=hash_password("Pass!123"),
        role=role,
        faculty_id=fac_id,
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return {"Authorization": f"Bearer {create_access_token(u)}"}


def test_exam_pdf_and_excel_export_from_stored_version_and_refused_on_violation(exam_env) -> None:
    db, client = exam_env
    hdr = _hdr(db, ROLE_TIMETABLE_OFFICER, "tt_ex")

    term_id = client.post("/timetable/terms", headers=hdr, json={"name": "Exam Export Term"}).json()["id"]
    files = {"file": ("t.xlsx", template_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    bid = client.post(f"/timetable/terms/{term_id}/import/preview", headers=hdr, files=files).json()["batch_id"]
    client.post(f"/timetable/terms/{term_id}/import/{bid}/confirm", headers=hdr)

    client.post(
        f"/timetable/terms/{term_id}/exams/setup",
        headers=hdr,
        json={
            "exam_days": ["Day 1", "Day 2", "Day 3"],
            "slots": [
                {"code": "MORNING", "label": "2:30-5:30 (Morning)", "sort_order": 0},
                {"code": "AFTERNOON", "label": "8:00-11:00 (Afternoon)", "sort_order": 1},
            ],
            "invigilators": [{"name": "Inv One", "available_days": []}],
            "exams": [
                {
                    "code": "EX-1",
                    "course_code": "SE301",
                    "course_name": "Database Systems",
                    "section_codes": ["SE-3A"],
                    "common_group": "CMN-1",
                    "invigilators": ["Inv One"],
                    "min_capacity": 60,
                },
                {
                    "code": "EX-2",
                    "course_code": "SE301",
                    "course_name": "Database Systems",
                    "section_codes": ["CS-3A"],
                    "common_group": "CMN-1",
                    "invigilators": [],
                    "min_capacity": 40,
                },
            ],
        },
    )
    gen = client.post(f"/timetable/terms/{term_id}/exams/generate", headers=hdr, json={"time_limit_seconds": 5, "random_seed": 1})
    job_id = gen.json()["job_id"]
    deadline = time.monotonic() + 15.0
    version_id = None
    while time.monotonic() < deadline:
        st = client.get(f"/timetable/jobs/{job_id}", headers=hdr).json()
        if st["status"] == "done":
            version_id = st["version_id"]
            break
        time.sleep(0.05)
    assert version_id is not None

    # 1. Valid exam PDF export
    pdf_resp = client.get(f"/timetable/versions/{version_id}/export/exam-pdf", headers=hdr)
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF")
    doc = pymupdf.open(stream=pdf_resp.content, filetype="pdf")
    try:
        assert doc.page_count == 3  # Master + SE-3A + CS-3A
        full = "\n".join(p.get_text() for p in doc)
        assert "Master Examination Schedule" in full
        assert "Database Systems" in full
        assert "Approved (0 violations)" in full
    finally:
        doc.close()

    # 2. Valid exam Excel export (Master layout includes faculty footer row)
    xl_resp = client.get(f"/timetable/versions/{version_id}/export/exam-excel", headers=hdr)
    assert xl_resp.status_code == 200
    wb = load_workbook(BytesIO(xl_resp.content))
    assert "Master Exam Schedule" in wb.sheetnames
    ws_master = wb["Master Exam Schedule"]
    assert ws_master.max_row == 5  # header + 2 rows + blank + faculty footer
    master_text = "\n".join(
        str(cell) for row in ws_master.iter_rows(values_only=True) for cell in row if cell is not None
    )
    assert "Faculty of Computing" in master_text
    assert "Master Exam Schedule" in master_text

    # Direct exporter check with a custom faculty name
    from app.modules.timetable.exam_export import export_exam_excel
    from app.modules.timetable.repository import load_exam_version_placements, load_term_exam_data
    exam_data = load_term_exam_data(db, term_id)
    exam_placements = load_exam_version_placements(db, version_id)
    civil_xl = export_exam_excel(
        exam_data,
        exam_placements,
        version=1,
        faculty_name="Civil & Water Resources",
    )
    wb_civil = load_workbook(BytesIO(civil_xl))
    civil_text = "\n".join(
        str(cell)
        for row in wb_civil["Master Exam Schedule"].iter_rows(values_only=True)
        for cell in row
        if cell is not None
    )
    assert "Civil & Water Resources" in civil_text

    # 3. RBAC: anonymous -> 401, other roles -> 403
    assert client.get(f"/timetable/versions/{version_id}/export/exam-pdf").status_code == 401
    assert client.get(f"/timetable/versions/{version_id}/export/exam-excel").status_code == 401
    for role in ALL_ROLES:
        if role in {ROLE_TIMETABLE_OFFICER, ROLE_ADMIN}:
            continue
        other_hdr = _hdr(db, role, f"ex_{role}")
        assert client.get(f"/timetable/versions/{version_id}/export/exam-pdf", headers=other_hdr).status_code == 403
        assert client.get(f"/timetable/versions/{version_id}/export/exam-excel", headers=other_hdr).status_code == 403

    # 4. Stored violation blocks both PDF and Excel exam exports (409)
    db.add(TTViolation(version_id=version_id, kind="common_course_sync", message="Out of sync"))
    db.commit()
    assert client.get(f"/timetable/versions/{version_id}/export/exam-pdf", headers=hdr).status_code == 409
    assert client.get(f"/timetable/versions/{version_id}/export/exam-excel", headers=hdr).status_code == 409


def test_exam_pdf_hides_empty_invigilator_column_per_table() -> None:
    """Omit Invigilator(s) column when all exams in a table have empty invigilators; keep it otherwise."""
    from app.modules.timetable.engine.exam import (
        ExamImportData,
        ExamInvigilator,
        ExamItem,
        ExamPlacement,
        ExamRoom,
        ExamSection,
        ExamSettings,
        ExamSlot,
    )
    from app.modules.timetable.engine.keys import normalize_key
    from app.modules.timetable.exam_export import export_exam_pdf

    slots = (ExamSlot("AM", "Morning", 0, 2, start_minute=510, duration_minutes=90),)
    rooms = {normalize_key("DBL-1"): ExamRoom("DBL-1", "Main", 60, 2)}
    sections = {
        normalize_key("CS-2A"): ExamSection("CS-2A", "CS", 2, 40, "CS-2A", 2, department="CS"),
        normalize_key("SE-2A"): ExamSection("SE-2A", "SE", 2, 40, "SE-2A", 3, department="SE"),
    }
    base_settings = ExamSettings(title="Semester Examination Schedule", exam_days=("Day 1", "Day 2"))

    # Case 1: ALL empty invigilators -> Master AND both section pages omit "Invigilator"
    empty_exams = (
        ExamItem("EX-1", "CS201", "Algorithms", ("CS-2A",), "", (), 40, 2),
        ExamItem("EX-2", "SE201", "Modeling", ("SE-2A",), "", (), 40, 3),
    )
    empty_placements = (
        ExamPlacement("EX-1", "Day 1", "AM", "DBL-1"),
        ExamPlacement("EX-2", "Day 2", "AM", "DBL-1"),
    )
    empty_data = ExamImportData(
        settings=base_settings,
        slots=slots,
        rooms=rooms,
        sections=sections,
        invigilators={},
        exams=empty_exams,
    )
    pdf_empty = export_exam_pdf(empty_data, empty_placements, layout="full")
    doc_empty = pymupdf.open(stream=pdf_empty, filetype="pdf")
    try:
        assert doc_empty.page_count == 3  # Master + CS-2A + SE-2A
        for page_idx, page in enumerate(doc_empty):
            txt = page.get_text()
            assert "Invigilator" not in txt, f"Page {page_idx + 1} unexpectedly showed Invigilator column: {txt}"
            assert "DBL-1" in txt
    finally:
        doc_empty.close()

    # Case 2: At least one non-empty invigilator -> Master & CS-2A show column + name; SE-2A omits it
    mixed_exams = (
        ExamItem("EX-1", "CS201", "Algorithms", ("CS-2A",), "", ("Inv Alpha",), 40, 2),
        ExamItem("EX-2", "SE201", "Modeling", ("SE-2A",), "", (), 40, 3),
    )
    mixed_data = ExamImportData(
        settings=base_settings,
        slots=slots,
        rooms=rooms,
        sections=sections,
        invigilators={normalize_key("Inv Alpha"): ExamInvigilator("Inv Alpha", (), 2)},
        exams=mixed_exams,
    )
    pdf_mixed = export_exam_pdf(mixed_data, empty_placements, layout="full")
    doc_mixed = pymupdf.open(stream=pdf_mixed, filetype="pdf")
    try:
        assert doc_mixed.page_count == 3
        master_txt = doc_mixed[0].get_text()
        cs_txt = doc_mixed[1].get_text()
        se_txt = doc_mixed[2].get_text()
        assert "Invigilator(s)" in master_txt and "Inv Alpha" in master_txt
        assert "Invigilator(s)" in cs_txt and "Inv Alpha" in cs_txt
        assert "Invigilator" not in se_txt
    finally:
        doc_mixed.close()
