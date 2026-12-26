"""Stage E4 tests: BDU exam Excel/PDF export layouts, dual-date footers, public exam routes, and full E2E."""

from __future__ import annotations

from datetime import date
from io import BytesIO
from pathlib import Path
import time

import pymupdf
import pytest
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base, build_engine, get_db
from app.core.faculties import get_or_create_default_faculty
import app.core.models  # noqa: F401
from app.core.roles import ALL_ROLES
from app.core.security import User, create_access_token, hash_password
from app.main import create_app
from app.modules.timetable.engine.ethiopian import format_ethiopian_date, gregorian_to_ethiopian
from app.modules.timetable.models import (
    TTCourse,
    TTDepartment,
    TTExamInvigilator,
    TTOffering,
    TTRoom,
    TTSection,
    TTTerm,
)
from tests.core.conftest import SyncASGIClient


@pytest.fixture
def e4_env(tmp_path: Path):
    db_file = tmp_path / "tt_exam_e4.db"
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
    computing = get_or_create_default_faculty(db)
    users: dict[str, dict] = {}
    for role in ALL_ROLES:
        u = User(
            username=f"e4_{role}",
            email=None,
            password_hash=hash_password("Pass!123"),
            role=role,
            faculty_id=computing.id if role == "timetable_officer" else None,
            is_active=True,
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        users[role] = {"user": u, "headers": {"Authorization": f"Bearer {create_access_token(u)}"}}
    try:
        yield db, SyncASGIClient(application), users
    finally:
        db.close()
        eng.dispose()


def _seed_and_generate_exam_version(db: Session, client: SyncASGIClient, headers: dict[str, str]) -> tuple[int, int]:
    """Seed 2 departments, 2 sections, 3 lecture offerings -> derive exams -> generate -> return (term_id, version_id)."""
    fac_id = get_or_create_default_faculty(db).id
    term = TTTerm(
        faculty_id=fac_id,
        name="BDU 2019 Semester I",
        academic_year="2019",
        semester="I",
        working_days=[1, 2, 3, 4, 5],
    )
    db.add(term)
    db.flush()
    d_cs = TTDepartment(faculty_id=fac_id, code="CS", name="Computer Science")
    d_se = TTDepartment(faculty_id=fac_id, code="SE", name="Software Engineering")
    db.add_all([d_cs, d_se])
    db.flush()

    s_cs = TTSection(term_id=term.id, department_id=d_cs.id, code="CS-2A", program="CS", year=2, enrollment=45)
    s_se = TTSection(term_id=term.id, department_id=d_se.id, code="SE-3A", program="SE", year=3, enrollment=40)
    r1 = TTRoom(term_id=term.id, code="HALL-1A", capacity=60, room_type="lecture")
    r2 = TTRoom(term_id=term.id, code="HALL-1B", capacity=60, room_type="lecture")
    c1 = TTCourse(term_id=term.id, code="CS201", name="Data Structures")
    c2 = TTCourse(term_id=term.id, code="CS202", name="Discrete Structures")
    c3 = TTCourse(term_id=term.id, code="SE301", name="Software Architecture")
    db.add_all([s_cs, s_se, r1, r2, c1, c2, c3])
    db.flush()

    off1 = TTOffering(
        term_id=term.id, course_id=c1.id, code="O-1", name="DS CS", session_type="lecture",
        consecutive_periods=2, weekly_frequency=1, required_room_type="lecture",
    )
    off1.sections = [s_cs]
    off2 = TTOffering(
        term_id=term.id, course_id=c2.id, code="O-2", name="DM CS", session_type="lecture",
        consecutive_periods=2, weekly_frequency=1, required_room_type="lecture",
    )
    off2.sections = [s_cs]
    off3 = TTOffering(
        term_id=term.id, course_id=c3.id, code="O-3", name="SA SE", session_type="lecture",
        consecutive_periods=2, weekly_frequency=1, required_room_type="lecture",
    )
    off3.sections = [s_se]
    db.add_all([off1, off2, off3])
    db.commit()

    # Derive exams from class offerings (Stage E3 -> E4 end-to-end flow)
    prev = client.post(f"/timetable/terms/{term.id}/exams/from-offerings/preview", headers=headers)
    assert prev.status_code == 200
    assert prev.json()["counts"]["exams"] == 3

    conf = client.post(f"/timetable/terms/{term.id}/exams/from-offerings/confirm", headers=headers)
    assert conf.status_code == 200

    # Attach an invigilator via setup update so we can assert public endpoints NEVER leak invigilators!
    setup = client.get(f"/timetable/terms/{term.id}/exams/setup", headers=headers).json()
    setup["invigilators"] = [{"name": "Secret Invigilator 99", "available_days": []}]
    for ex in setup["exams"]:
        ex["invigilators"] = ["Secret Invigilator 99"]
    save = client.post(f"/timetable/terms/{term.id}/exams/setup", headers=headers, json=setup)
    assert save.status_code == 200, save.text

    # Generate exam schedule
    gen = client.post(
        f"/timetable/terms/{term.id}/exams/generate",
        headers=headers,
        json={"time_limit_seconds": 15, "random_seed": 42},
    )
    assert gen.status_code == 202
    job_id = gen.json()["job_id"]
    deadline = time.time() + 15
    job_body = None
    while time.time() < deadline:
        job_body = client.get(f"/timetable/jobs/{job_id}", headers=headers).json()
        if job_body["status"] in {"done", "failed", "cancelled"}:
            break
        time.sleep(0.1)
    assert job_body is not None and job_body["status"] == "done", job_body
    return term.id, int(job_body["version_id"])


def test_e4_bdu_excel_pdf_layouts_dual_date_and_public_exam_e2e(e4_env) -> None:
    db, client, users = e4_env
    headers = users["timetable_officer"]["headers"]

    # 1. Before any exam version is published, public exam routes return 404
    assert client.get("/public/timetable/exams/departments").status_code == 404
    assert client.get("/public/timetable/exams/departments/CS/sections/CS-2A").status_code == 404

    term_id, version_id = _seed_and_generate_exam_version(db, client, headers)

    # 2. Still draft -> public exam routes MUST still return 404 (never leak drafts!)
    assert client.get("/public/timetable/exams/departments").status_code == 404
    assert client.get("/public/timetable/exams/departments/CS/sections/CS-2A").status_code == 404

    # 3. Invalid export layouts -> 422
    assert (
        client.get(f"/timetable/versions/{version_id}/export/exam-pdf?layout=bogus", headers=headers).status_code
        == 422
    )
    assert (
        client.get(f"/timetable/versions/{version_id}/export/exam-excel?layout=bogus", headers=headers).status_code
        == 422
    )

    # 4. Draft BDU PDF has DRAFT stamp, dual Ethiopian + Gregorian date footer, and bookmarks
    today = date.today()
    eth_today_str = format_ethiopian_date(gregorian_to_ethiopian(today))
    greg_today_str = today.strftime("%d %b %Y")

    pdf_draft_bdu = client.get(
        f"/timetable/versions/{version_id}/export/exam-pdf?layout=bdu", headers=headers
    )
    assert pdf_draft_bdu.status_code == 200
    doc_draft = pymupdf.open(stream=pdf_draft_bdu.content, filetype="pdf")
    try:
        assert doc_draft.page_count == 2  # 2 departments (Computer Science + Software Engineering)
        text_p1 = doc_draft[0].get_text()
        assert "DRAFT" in text_p1
        assert "Department" in text_p1
        assert "Course Code" in text_p1
        assert eth_today_str in text_p1
        assert greg_today_str in text_p1
        toc = doc_draft.get_toc()
        toc_titles = [t[1] for t in toc]
        assert "Computer Science" in toc_titles
        assert "Software Engineering" in toc_titles
    finally:
        doc_draft.close()

    # Check layout page counts: master (1), sections (2), full (3)
    pdf_master = client.get(
        f"/timetable/versions/{version_id}/export/exam-pdf?layout=master", headers=headers
    )
    pdf_sections = client.get(
        f"/timetable/versions/{version_id}/export/exam-pdf?layout=sections", headers=headers
    )
    pdf_full = client.get(
        f"/timetable/versions/{version_id}/export/exam-pdf?layout=full", headers=headers
    )
    assert pymupdf.open(stream=pdf_master.content, filetype="pdf").page_count == 1
    assert pymupdf.open(stream=pdf_sections.content, filetype="pdf").page_count == 2
    assert pymupdf.open(stream=pdf_full.content, filetype="pdf").page_count == 3

    # 5. Publish exam version -> DRAFT disappears on published PDF
    pub = client.post(f"/timetable/versions/{version_id}/publish", headers=headers)
    assert pub.status_code == 200
    assert pub.json()["status"] == "published"

    pdf_pub_bdu = client.get(
        f"/timetable/versions/{version_id}/export/exam-pdf?layout=bdu", headers=headers
    )
    assert pdf_pub_bdu.status_code == 200
    doc_pub = pymupdf.open(stream=pdf_pub_bdu.content, filetype="pdf")
    try:
        full_text = "\n".join(page.get_text() for page in doc_pub)
        assert "DRAFT" not in full_text
        assert eth_today_str in full_text
        assert greg_today_str in full_text
    finally:
        doc_pub.close()

    # 6. Export BDU Excel -> verify 9 columns, merged group cells, TEXT Ethiopian dates ('@'), dual date footer
    xl_bdu = client.get(
        f"/timetable/versions/{version_id}/export/exam-excel?layout=bdu", headers=headers
    )
    assert xl_bdu.status_code == 200
    wb = load_workbook(BytesIO(xl_bdu.content))
    try:
        ws = wb["BDU Exam Schedule"]
        hdrs = [ws.cell(1, c).value for c in range(1, 10)]
        assert hdrs == [
            "Department",
            "Year",
            "Sem.",
            "Sec",
            "Course Code",
            "Course Title",
            "Date",
            "Time",
            "Room",
        ]
        # CS-2A has 2 exams -> rows 2..3 merged on columns 1..4 (A2:A3, B2:B3, C2:C3, D2:D3)
        merged_refs = {str(rng) for rng in ws.merged_cells.ranges}
        assert "A2:A3" in merged_refs
        assert "B2:B3" in merged_refs
        assert "C2:C3" in merged_refs
        assert "D2:D3" in merged_refs

        # Date column stored strictly as text ('s', '@') so Excel cannot auto-convert
        for r in (2, 3, 4):
            c_date = ws.cell(r, 7)
            assert c_date.data_type == "s"
            assert c_date.number_format == "@"
            assert isinstance(c_date.value, str) and "/3/2019" in c_date.value
            c_time = ws.cell(r, 8)
            assert c_time.data_type == "s"
            assert c_time.number_format == "@"

        # Dual Ethiopian/Gregorian generation footer present below table
        footer_text = str(ws.cell(6, 1).value or "")
        assert eth_today_str in footer_text
        assert greg_today_str in footer_text
    finally:
        wb.close()

    # 7. Public unauthenticated exam endpoints work after publish and NEVER leak invigilators/internals
    depts_resp = client.get("/public/timetable/exams/departments")
    assert depts_resp.status_code == 200
    depts = depts_resp.json()
    assert {d["code"] for d in depts} == {"CS", "SE"}

    sec_resp = client.get("/public/timetable/exams/departments/CS/sections/CS-2A")
    assert sec_resp.status_code == 200
    sec_body = sec_resp.json()
    assert sec_body["term_name"] == "BDU 2019 Semester I"
    assert sec_body["department"]["code"] == "CS"
    assert sec_body["section"]["code"] == "CS-2A"
    assert len(sec_body["exams"]) == 2
    for row in sec_body["exams"]:
        assert set(row.keys()) == {
            "date",
            "date_display",
            "weekday",
            "time",
            "slot_label",
            "course_code",
            "course_title",
            "room",
            "is_early_exception",
        }
        assert "EC" in row["time"]
        assert "Hidar 2019" in row["date_display"]

    # Strictly NO invigilators, teachers, violations, seeds, settings, or user ids anywhere in response
    raw_json = sec_resp.text.lower()
    for forbidden in ("invigilator", "secret invigilator", "violation", "seed", "settings", "created_by", "published_by"):
        assert forbidden not in raw_json, f"Public exam payload leaked '{forbidden}': {sec_resp.text}"
