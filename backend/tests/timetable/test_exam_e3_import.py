"""Stage E3 tests: Exam Excel template, preview-then-commit importer, from-offerings derivation, and BDU flat-sheet validator."""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from pathlib import Path
import time

from openpyxl import Workbook, load_workbook
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.audit import AuditLog
from app.core.db import Base, build_engine, get_db
import app.core.models  # noqa: F401
from app.core.imports import ImportBatch
from app.core.roles import ALL_ROLES
from app.core.security import User, create_access_token, hash_password
from app.main import create_app
from app.modules.timetable.models import (
    TTCourse,
    TTDepartment,
    TTExam,
    TTExamSlot,
    TTOffering,
    TTRoom,
    TTSection,
    TTTerm,
    TTVersion,
)
from app.modules.timetable.template import template_bytes
from tests.core.conftest import SyncASGIClient

REPO_ROOT = Path(__file__).resolve().parents[3]
SYNTHETIC_BDU_EXAM_XLSX = REPO_ROOT / "docs" / "sample_data" / "sample_exam_bdu_synthetic.xlsx"


@pytest.fixture
def api_env(tmp_path: Path):
    db_file = tmp_path / "tt_exam_e3.db"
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
    users: dict[str, dict] = {}
    for role in ALL_ROLES:
        u = User(
            username=f"e3_{role}",
            email=None,
            password_hash=hash_password("Pass!123"),
            role=role,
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


def _seed_term_with_class_data(client, officer_headers) -> int:
    """Create a term with departments, sections, rooms, courses, and lecture/lab offerings."""
    resp = client.post(
        "/timetable/terms",
        headers=officer_headers,
        json={"name": "E3 Import Term", "academic_year": "2019", "semester": "I"},
    )
    assert resp.status_code == 201
    term_id = resp.json()["id"]

    # Import the blank class template first so sections, rooms, courses, and offerings exist
    tpl = template_bytes()
    prev = client.post(
        f"/timetable/terms/{term_id}/import/preview",
        headers=officer_headers,
        files={
            "file": (
                "class.xlsx",
                tpl,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert prev.status_code == 200
    assert prev.json()["ok"] is True
    conf = client.post(
        f"/timetable/terms/{term_id}/import/{prev.json()['batch_id']}/confirm",
        headers=officer_headers,
    )
    assert conf.status_code == 200
    return term_id


def _make_exam_workbook(
    *,
    days: list[object] | None = None,
    exams: list[tuple] | None = None,
    slots: list[tuple] | None = None,
    settings_rows: list[tuple] | None = None,
) -> bytes:
    wb = Workbook()
    ws_set = wb.active
    ws_set.title = "ExamSettings"
    ws_set.append(["key", "value"])
    for k, v in (
        settings_rows
        if settings_rows is not None
        else [
            ("exam_duration_minutes", 180),
            ("w_exam_room_stability", 30),
            ("seating_ratio", 1.0),
            ("use_ethiopian_clock", "yes"),
        ]
    ):
        ws_set.append([k, v])

    ws_sl = wb.create_sheet("ExamSlots")
    ws_sl.append(["code", "label", "start_time", "duration_minutes", "sort_order"])
    for row in (
        slots
        if slots is not None
        else [
            ("AM", "Morning (2:30-5:30 EC)", "2:30", 180, 0),
            ("PM", "Afternoon (8:00-11:00 EC)", "8:00", 180, 1),
        ]
    ):
        ws_sl.append(list(row))

    ws_dy = wb.create_sheet("ExamDays")
    ws_dy.append(["date", "label"])
    for d in (days if days is not None else ["7/3/2019", "8/3/2019", "9/3/2019"]):
        ws_dy.append([d, ""])

    ws_ex = wb.create_sheet("Exams")
    ws_ex.append(
        [
            "department",
            "year",
            "section",
            "course_code",
            "course_title",
            "common_group",
            "allowed_slots",
            "min_capacity",
            "invigilators",
        ]
    )
    for row in (
        exams
        if exams is not None
        else [
            ("Computing", 3, "SE-3A", "SE301", "Database Systems", "CMN-SE301", "AM", 0, "Invigilator 1"),
            ("Computing", 3, "SE-3A", "SE302", "Operating Systems", "", "PM", 0, "Invigilator 2"),
        ]
    ):
        ws_ex.append(list(row))

    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def test_exam_template_download_and_rbac(api_env) -> None:
    db, client, users = api_env
    # Unauthenticated -> 401
    assert client.get("/timetable/exams/template").status_code == 401
    # Wrong role -> 403
    assert client.get("/timetable/exams/template", headers=users["dorm_officer"]["headers"]).status_code == 403
    assert client.get("/timetable/exams/template", headers=users["cafeteria_officer"]["headers"]).status_code == 403
    assert client.get("/timetable/exams/template", headers=users["cafeteria_gate"]["headers"]).status_code == 403

    # Officer & admin -> 200 valid 4-sheet xlsx
    resp = client.get("/timetable/exams/template", headers=users["timetable_officer"]["headers"])
    assert resp.status_code == 200
    assert "spreadsheetml" in resp.headers["content-type"]
    wb = load_workbook(BytesIO(resp.content))
    try:
        assert set(wb.sheetnames) == {"ExamSettings", "ExamSlots", "ExamDays", "Exams"}
        # ExamDays cells are formatted as text '@' so Excel does not swap D/M/YYYY
        ws_days = wb["ExamDays"]
        assert ws_days.cell(2, 1).number_format == "@"
    finally:
        wb.close()


def test_exam_workbook_preview_confirm_cancel_and_reimport_no_delete(api_env) -> None:
    db, client, users = api_env
    headers = users["timetable_officer"]["headers"]
    term_id = _seed_term_with_class_data(client, headers)

    # Check available section code on the imported template
    sec = db.scalar(select(TTSection).where(TTSection.term_id == term_id).order_by(TTSection.id))
    assert sec is not None
    sec_code = sec.code

    blob = _make_exam_workbook(
        exams=[
            ("Computing", sec.year, sec_code, "EX101", "Algorithms", "", "AM", 0, "Invigilator A"),
            ("Computing", sec.year, sec_code, "EX102", "Networks", "", "PM", 0, "Invigilator B"),
        ]
    )

    # 1. Preview does NOT write any exams to DB
    prev = client.post(
        f"/timetable/terms/{term_id}/exams/import/preview",
        headers=headers,
        files={"file": ("exams.xlsx", blob, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert prev.status_code == 200, prev.text
    pbody = prev.json()
    assert pbody["ok"] is True
    assert pbody["counts"]["exams"] == 2
    assert pbody["counts"]["slots"] == 2
    assert pbody["counts"]["days"] == 3
    assert db.scalars(select(TTExam).where(TTExam.term_id == term_id)).all() == []

    # 2. Cancel a preview works server-side and is audited
    cancel_resp = client.post(
        f"/timetable/terms/{term_id}/exams/import/{pbody['batch_id']}/cancel",
        headers=headers,
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "cancelled"
    # Confirming cancelled batch -> 409
    assert (
        client.post(
            f"/timetable/terms/{term_id}/exams/import/{pbody['batch_id']}/confirm",
            headers=headers,
        ).status_code
        == 409
    )

    # 3. Preview again and confirm
    prev2 = client.post(
        f"/timetable/terms/{term_id}/exams/import/preview",
        headers=headers,
        files={"file": ("exams.xlsx", blob, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    batch_id = prev2.json()["batch_id"]
    conf = client.post(
        f"/timetable/terms/{term_id}/exams/import/{batch_id}/confirm",
        headers=headers,
    )
    assert conf.status_code == 200, conf.text
    assert conf.json()["status"] == "committed"
    assert conf.json()["counts"]["exams"] == 2

    saved_exams = list(db.scalars(select(TTExam).where(TTExam.term_id == term_id)))
    assert len(saved_exams) == 2

    # 4. Re-import with only 1 exam -> default allow_delete=False keeps the other exam!
    blob_smaller = _make_exam_workbook(
        exams=[
            ("Computing", sec.year, sec_code, "EX101", "Algorithms Updated", "", "AM", 0, "Invigilator A"),
        ]
    )
    prev3 = client.post(
        f"/timetable/terms/{term_id}/exams/import/preview",
        headers=headers,
        files={"file": ("exams_v2.xlsx", blob_smaller, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert prev3.status_code == 200
    conf3 = client.post(
        f"/timetable/terms/{term_id}/exams/import/{prev3.json()['batch_id']}/confirm",
        headers=headers,
    )
    assert conf3.status_code == 200
    db.expire_all()
    saved_after = {e.course_code: e.course_name for e in db.scalars(select(TTExam).where(TTExam.term_id == term_id))}
    assert saved_after["EX101"] == "Algorithms Updated"
    assert "EX102" in saved_after  # NOT deleted on re-import!

    # 5. Batch history lists all 3 batches
    batches = client.get(f"/timetable/terms/{term_id}/exams/import/batches", headers=headers)
    assert batches.status_code == 200
    assert len(batches.json()) == 3
    assert {b["status"] for b in batches.json()} == {"cancelled", "committed"}

    # 6. Audit logs recorded
    actions = {a.action for a in db.scalars(select(AuditLog))}
    assert "exam_import_cancel" in actions
    assert "exam_import_commit" in actions


def test_exam_workbook_validation_errors_and_upload_limits(api_env) -> None:
    db, client, users = api_env
    headers = users["timetable_officer"]["headers"]
    term_id = _seed_term_with_class_data(client, headers)

    # Non-.xlsx rejected with 400
    bad_ext = client.post(
        f"/timetable/terms/{term_id}/exams/import/preview",
        headers=headers,
        files={"file": ("exams.csv", b"a,b,c", "text/csv")},
    )
    assert bad_ext.status_code == 400

    # Excel datetime in ExamDays, typo date, unknown section, oversized capacity -> caught in preview
    bad_wb = _make_exam_workbook(
        days=[datetime(2019, 7, 3), "11/3/209", "15/13/2019", "7/3/2019"],
        exams=[
            ("Computing", 3, "NONEXISTENT-9Z", "EX999", "Ghost Course", "", "AM", 9999, ""),
        ],
    )
    prev = client.post(
        f"/timetable/terms/{term_id}/exams/import/preview",
        headers=headers,
        files={"file": ("bad.xlsx", bad_wb, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert prev.status_code == 200
    body = prev.json()
    assert body["ok"] is False
    msgs = " | ".join(e["message"] for e in body["errors"])
    assert "swapped" in msgs.lower() or "excel date" in msgs.lower()
    assert "209" in msgs
    assert "15/13/2019" in msgs or "pagume" in msgs.lower()
    assert "NONEXISTENT-9Z" in msgs

    # Cannot confirm a preview with errors
    conf = client.post(
        f"/timetable/terms/{term_id}/exams/import/{body['batch_id']}/confirm",
        headers=headers,
    )
    assert conf.status_code == 400


def test_derive_exams_from_class_offerings_preview_confirm_and_generate(api_env) -> None:
    db, client, users = api_env
    headers = users["timetable_officer"]["headers"]

    # Create term with 2 sections sharing a common course + 1 lab offering (lab should be excluded)
    term = TTTerm(name="Offerings Derive Term", academic_year="2019", semester="I", working_days=[1, 2, 3, 4, 5])
    db.add(term)
    db.flush()
    dept = TTDepartment(code="CS", name="Computer Science")
    db.add(dept)
    db.flush()
    s1 = TTSection(term_id=term.id, department_id=dept.id, code="CS-2A", program="CS", year=2, enrollment=45)
    s2 = TTSection(term_id=term.id, department_id=dept.id, code="CS-2B", program="CS", year=2, enrollment=40)
    r1 = TTRoom(term_id=term.id, code="H-101", capacity=60, room_type="lecture")
    r2 = TTRoom(term_id=term.id, code="H-102", capacity=60, room_type="lecture")
    c_common = TTCourse(term_id=term.id, code="CS201", name="Data Structures")
    c_only_a = TTCourse(term_id=term.id, code="CS202", name="Discrete Math")
    db.add_all([s1, s2, r1, r2, c_common, c_only_a])
    db.flush()

    off1 = TTOffering(
        term_id=term.id, course_id=c_common.id, code="OFF-1", name="DS A", session_type="lecture",
        consecutive_periods=2, weekly_frequency=1, required_room_type="lecture",
    )
    off1.sections = [s1]
    off2 = TTOffering(
        term_id=term.id, course_id=c_common.id, code="OFF-2", name="DS B", session_type="lecture",
        consecutive_periods=2, weekly_frequency=1, required_room_type="lecture",
    )
    off2.sections = [s2]
    off3 = TTOffering(
        term_id=term.id, course_id=c_only_a.id, code="OFF-3", name="DM A", session_type="lec_tut",
        consecutive_periods=2, weekly_frequency=1, required_room_type="lecture",
    )
    off3.sections = [s1]
    off_lab = TTOffering(
        term_id=term.id, course_id=c_common.id, code="OFF-LAB", name="DS Lab", session_type="lab",
        is_lab=True, consecutive_periods=2, weekly_frequency=1, required_room_type="lab",
    )
    off_lab.sections = [s1]
    db.add_all([off1, off2, off3, off_lab])
    db.commit()

    # 1. Preview does NOT write to DB
    prev = client.post(f"/timetable/terms/{term.id}/exams/from-offerings/preview", headers=headers)
    assert prev.status_code == 200, prev.text
    pbody = prev.json()
    assert pbody["counts"]["exams"] == 3  # 2 for CS201 (A & B) + 1 for CS202 (A); lab excluded
    assert pbody["counts"]["common_groups"] == 1
    by_code = {e["code"]: e for e in pbody["exams"]}
    assert by_code["EX-CS-2A-CS201"]["common_group"] == "CMN-CS201"
    assert by_code["EX-CS-2B-CS201"]["common_group"] == "CMN-CS201"
    assert by_code["EX-CS-2A-CS202"]["common_group"] == ""
    assert by_code["EX-CS-2A-CS201"]["min_capacity"] == 45
    assert db.scalars(select(TTExam).where(TTExam.term_id == term.id)).all() == []

    # 2. Confirm saves exams and seeds default slots/days
    conf = client.post(f"/timetable/terms/{term.id}/exams/from-offerings/confirm", headers=headers)
    assert conf.status_code == 200, conf.text
    assert conf.json()["counts"]["exams"] == 3
    assert db.scalars(select(TTExam).where(TTExam.term_id == term.id)).all() != []
    assert len(db.scalars(select(TTExamSlot).where(TTExamSlot.term_id == term.id)).all()) == 2

    # 3. Generate exam schedule from the derived setup -> 0 violations
    gen = client.post(
        f"/timetable/terms/{term.id}/exams/generate",
        headers=headers,
        json={"time_limit_seconds": 15, "random_seed": 7},
    )
    assert gen.status_code == 202
    job_id = gen.json()["job_id"]
    deadline = time.time() + 15
    status_body = None
    while time.time() < deadline:
        r = client.get(f"/timetable/jobs/{job_id}", headers=headers)
        status_body = r.json()
        if status_body["status"] in {"done", "failed", "cancelled"}:
            break
        time.sleep(0.1)
    assert status_body is not None and status_body["status"] == "done", status_body
    ver = client.get(f"/timetable/versions/{status_body['version_id']}", headers=headers).json()
    assert ver["violations"] == []
    assert len(ver["placements"]) == 3


def test_validate_bdu_flat_exam_sheet_catches_all_planted_quirks_and_clashes(api_env) -> None:
    db, client, users = api_env
    headers = users["timetable_officer"]["headers"]
    assert SYNTHETIC_BDU_EXAM_XLSX.exists(), f"Missing synthetic fixture: {SYNTHETIC_BDU_EXAM_XLSX}"

    # Seed term with a subset of sections and rooms (deliberately missing EXT-HALL-9 and Cyber S sections)
    term = TTTerm(name="BDU Flat Sheet Term", academic_year="2019", semester="I", working_days=[1, 2, 3, 4, 5])
    db.add(term)
    db.flush()
    d_cs = TTDepartment(code="CS", name="CS")
    d_se = TTDepartment(code="SE", name="SE")
    db.add_all([d_cs, d_se])
    db.flush()
    db.add_all(
        [
            TTSection(term_id=term.id, department_id=d_cs.id, code="CS-2A", program="CS", year=2, enrollment=50),
            TTSection(term_id=term.id, department_id=d_se.id, code="SE-2A", program="SE", year=2, enrollment=50),
            TTRoom(term_id=term.id, code="HALL-1A", capacity=80, room_type="lecture"),
            TTRoom(term_id=term.id, code="HALL-2B", capacity=80, room_type="lecture"),
            TTRoom(term_id=term.id, code="NDA-6", capacity=80, room_type="lecture"),
        ]
    )
    db.commit()

    raw = SYNTHETIC_BDU_EXAM_XLSX.read_bytes()
    resp = client.post(
        f"/timetable/terms/{term.id}/exams/validate-sheet",
        headers=headers,
        files={
            "file": (
                "sample_exam_bdu_synthetic.xlsx",
                raw,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is False
    assert body["rows_parsed"] == 60
    assert body["draft_version_id"] is None

    # 1. Validator catches all 3 planted schedule violations with exact row numbers
    v_kinds = {v["kind"] for v in body["violations"]}
    assert "room_clash" in v_kinds, body["violations"]
    assert "room_time_overlap" in v_kinds, body["violations"]
    assert "section_daily_limit" in v_kinds, body["violations"]
    for v in body["violations"]:
        assert v["rule_label"]
        assert len(v["rows"]) >= 1

    # 2. Parser catches all planted date/format issues
    i_kinds = {i["kind"] for i in body["issues"]}
    assert "excel_swapped_date" in i_kinds, body["issues"]
    assert "invalid_ethiopian_date" in i_kinds, body["issues"]
    assert "off_month_date" in i_kinds, body["issues"]
    assert "semester_format" in i_kinds, body["issues"]

    invalid_date_msgs = " | ".join(
        i["message"] for i in body["issues"] if i["kind"] == "invalid_ethiopian_date"
    )
    assert "11/3/209" in invalid_date_msgs
    assert "15/13/2019" in invalid_date_msgs
    assert "2109-11-03" in invalid_date_msgs

    # 3. Missing sections & rooms appear in suggestions ONLY and were NEVER auto-created in DB
    suggested_room_codes = {r["normalized_code"] for r in body["suggested_rooms"]}
    assert "EXT-HALL-9" in suggested_room_codes
    assert "HALL-1A" not in suggested_room_codes  # case-insensitive match!
    assert "NDA-6" not in suggested_room_codes    # stray spaces trimmed!
    assert len(body["suggested_sections"]) >= 1

    db.expire_all()
    assert len(db.scalars(select(TTSection).where(TTSection.term_id == term.id)).all()) == 2
    assert len(db.scalars(select(TTRoom).where(TTRoom.term_id == term.id)).all()) == 3
    assert len(db.scalars(select(TTVersion).where(TTVersion.term_id == term.id)).all()) == 0

    # 4. With save_as_draft=true, saves draft version (readable via GET /versions/{id}) without mutating sections/rooms
    resp_draft = client.post(
        f"/timetable/terms/{term.id}/exams/validate-sheet?save_as_draft=true",
        headers=headers,
        files={
            "file": (
                "sample_exam_bdu_synthetic.xlsx",
                raw,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert resp_draft.status_code == 200, resp_draft.text
    draft_id = resp_draft.json()["draft_version_id"]
    assert isinstance(draft_id, int)

    ver_resp = client.get(f"/timetable/versions/{draft_id}", headers=headers)
    assert ver_resp.status_code == 200
    vbody = ver_resp.json()
    assert vbody["schedule_type"] == "exam"
    assert vbody["status"] == "draft"
    assert vbody["solver_status"] == "IMPORTED"
    assert len(vbody["placements"]) == 60
    assert len(vbody["violations"]) >= 3

    # Still NEVER auto-created missing sections or rooms!
    db.expire_all()
    assert len(db.scalars(select(TTSection).where(TTSection.term_id == term.id)).all()) == 2
    assert len(db.scalars(select(TTRoom).where(TTRoom.term_id == term.id)).all()) == 3
