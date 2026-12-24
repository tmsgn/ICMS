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
