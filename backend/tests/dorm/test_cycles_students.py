"""Task 7: cycles, settings and the per-cycle student import."""

from __future__ import annotations

from sqlalchemy import func, select

from app.core.roles import ROLE_DORM_OFFICER
from app.core.students import Student
from app.modules.dorm.models import DEFAULT_CYCLE_SETTINGS, DormAllocation, DormCycle, DormCycleStudent

from .conftest import (
    STUDENT_HEADER,
    auth,
    import_students,
    make_user,
    new_cycle,
    seeded_cycle,
    students,
    upload,
    xlsx_bytes,
)

INV = [["B1", None, "M", "101", None, 6, None], ["G1", None, "F", "201", None, 6, None]]


def _officer(db):
    return auth(make_user(db, ROLE_DORM_OFFICER))


def _status(db, cycle_id):
    db.expire_all()
    return db.get(DormCycle, cycle_id).status


def _set_status(db, cycle_id, status):
    db.get(DormCycle, cycle_id).status = status
    db.commit()


def test_create_cycle_defaults(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    resp = client.post("/dorm/cycles", json={"name": " 2019 Sem 1 ", "academic_year": "2019", "semester": "1"}, headers=h)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert (body["name"], body["status"], body["settings"]) == ("2019 Sem 1", "draft", DEFAULT_CYCLE_SETTINGS)
    assert body["settings_changed_since_run"] is False and body["student_count"] == 0
    assert client.get(f"/dorm/cycles/{body['id']}", headers=h).json()["id"] == body["id"]
    assert [c["id"] for c in client.get("/dorm/cycles", headers=h).json()] == [body["id"]]


def test_duplicate_cycle_name_409(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    new_cycle(client, h, "Sem 1")
    resp = client.post("/dorm/cycles", json={"name": "Sem 1", "academic_year": "2019", "semester": "1"}, headers=h)
    assert resp.status_code == 409
    resp = client.post("/dorm/cycles", json={"name": "sem 1", "academic_year": "2019", "semester": "1"}, headers=h)
    assert resp.status_code == 409, "names compare case-insensitively"


def test_bad_cycle_input_422_and_missing_404(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    for body in ({"name": "  ", "academic_year": "2019", "semester": "1"},
                 {"name": "x" * 121, "academic_year": "2019", "semester": "1"},
                 {"name": "ok", "academic_year": "", "semester": "1"}):
        assert client.post("/dorm/cycles", json=body, headers=h).status_code == 422, body
    assert client.get("/dorm/cycles/9999", headers=h).status_code == 404


def test_student_import_normalises_and_upserts(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    db.add(Student(student_id="BDU1601234", full_name="Old Name", department="Old Dept"))
    db.commit()
    cycle_id = new_cycle(client, h)
    rows = [["bdu1601234", "Abebe Kebede", "male", 2016.0, " Software   Engineering ", None],
            [1601235, "Sara Alemu", "female", "2016", "Software Engineering", "Regular"],
            ["BDU/1601236", "Kidus Tesfaye", "M", 2017, "Computer Science", None]]
    prev, conf = import_students(client, h, cycle_id, rows)
    assert prev["counts"]["valid_rows"] == 3 and prev["resets_allocation"] is False
    assert conf.status_code == 200, conf.text
    c = conf.json()["counts"]
    assert (c["students"], c["regular"], c["excluded"], c["allocation_cleared"]) == (3, 3, 0, False)
    cs = {db.get(Student, r.student_pk).student_id: r for r in db.scalars(select(DormCycleStudent))}
    assert set(cs) == {"BDU1601234", "BDU1601235", "BDU1601236"}
    assert cs["BDU1601234"].batch == "2016" and cs["BDU1601234"].sex == "M"
    assert cs["BDU1601235"].sex == "F" and cs["BDU1601236"].batch == "2017"
    assert cs["BDU1601234"].department == "Software Engineering"
    updated = db.scalar(select(Student).where(Student.student_id == "BDU1601234"))
    db.refresh(updated)
    assert (updated.full_name, updated.department) == ("Abebe Kebede", "Software Engineering")
    listing = client.get(f"/dorm/cycles/{cycle_id}/students", headers=h).json()
    assert [s["student_id"] for s in listing] == ["BDU1601234", "BDU1601235", "BDU1601236"]
    assert listing[0]["full_name"] == "Abebe Kebede" and listing[0]["status"] == "regular"


def test_student_row_errors_skipped(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = new_cycle(client, h)
    rows = [["BDU1600001", "No Sex", None, "2016", "SE", None],
            ["XYZ", "Bad Id", "M", "2016", "SE", None],
            ["BDU1600003", "No Batch", "M", None, "SE", None],
            ["BDU1600004", "Good", "M", "2016", "SE", None],
            ["bdu 1600004", "Duplicate", "M", "2016", "SE", None],
            ["BDU1600006", "Bad Status", "M", "2016", "SE", "maybe"],
            ["BDU1600007", None, "M", "2016", "SE", None],
            ["BDU1600008", "No Dept", "M", "2016", "  ", None]]
    prev, conf = import_students(client, h, cycle_id, rows)
    assert {(e["row"], e["column"]) for e in prev["errors"]} == {
        (2, "sex"), (3, "student_id"), (4, "batch"), (7, "status"), (8, "full_name"), (9, "department")}
    assert [d["row"] for d in prev["duplicates"]] == [6]
    assert conf.status_code == 200
    assert db.scalar(select(func.count()).select_from(DormCycleStudent)) == 1


def test_missing_required_column_400(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = new_cycle(client, h)
    resp = upload(client, f"/dorm/cycles/{cycle_id}/students/import/preview",
                  ["student_id", "full_name", "sex", "department"], [["BDU1600001", "A", "M", "SE"]], h)
    assert resp.status_code == 400 and resp.json()["detail"] == "Required column 'batch' is missing."


def test_status_excluded_kept_but_excluded(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = new_cycle(client, h)
    rows = students(2, "M", "2016", "SE") + students(1, "M", "2016", "SE", status="Excluded")
    _prev, conf = import_students(client, h, cycle_id, rows)
    assert (conf.json()["counts"]["regular"], conf.json()["counts"]["excluded"]) == (2, 1)
    assert sorted(r.status for r in db.scalars(select(DormCycleStudent))) == ["excluded", "regular", "regular"]


def test_reimport_replaces_the_list(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = new_cycle(client, h)
    import_students(client, h, cycle_id, students(3, "M", "2016", "SE"))
    second = students(2, "F", "2017", "CS")
    import_students(client, h, cycle_id, second)
    listing = client.get(f"/dorm/cycles/{cycle_id}/students", headers=h).json()
    assert [s["student_id"] for s in listing] == [r[0] for r in second]
    assert db.scalar(select(func.count()).select_from(Student)) == 5, "students stay in the shared table"


def test_reimport_after_generate_clears_allocation(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = seeded_cycle(client, h, INV, students(3, "M", "2016", "SE"), generate=True)
    assert _status(db, cycle_id) == "generated"
    assert db.scalar(select(func.count()).select_from(DormAllocation)) == 3
    new_rows = students(2, "M", "2016", "SE")
    prev, conf = import_students(client, h, cycle_id, new_rows)
    assert prev["resets_allocation"] is True
    assert conf.status_code == 200 and conf.json()["counts"]["allocation_cleared"] is True
    assert _status(db, cycle_id) == "draft"
    assert db.scalar(select(func.count()).select_from(DormAllocation)) == 0
    assert len(client.get(f"/dorm/cycles/{cycle_id}/students", headers=h).json()) == 2


def test_import_refused_when_approved(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = new_cycle(client, h)
    import_students(client, h, cycle_id, students(2, "M", "2016", "SE"))
    _set_status(db, cycle_id, "approved")
    resp = upload(client, f"/dorm/cycles/{cycle_id}/students/import/preview", STUDENT_HEADER,
                  students(1, "M", "2016", "SE"), h)
    assert resp.status_code == 409, "refused at preview already"
    _set_status(db, cycle_id, "draft")
    prev = upload(client, f"/dorm/cycles/{cycle_id}/students/import/preview", STUDENT_HEADER,
                  students(1, "M", "2016", "SE"), h).json()
    _set_status(db, cycle_id, "approved")   # approved between preview and confirm
    conf = client.post(f"/dorm/cycles/{cycle_id}/students/import/{prev['batch_id']}/confirm", headers=h)
    assert conf.status_code == 409
    assert db.scalar(select(func.count()).select_from(DormCycleStudent)) == 2


def test_generic_route_without_cycle_refused(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    files = {"file": ("s.xlsx", xlsx_bytes([STUDENT_HEADER, *students(1, "M", "2016", "SE")]), "application/octet-stream")}
    prev = client.post("/imports/dorm_students/preview", files=files, headers=h)
    assert prev.status_code == 200
    conf = client.post(f"/imports/dorm_students/{prev.json()['batch_id']}/confirm", headers=h)
    assert conf.status_code in (400, 409)
    assert "uploaded from a dorm cycle" in conf.json()["detail"]
    assert db.scalar(select(DormCycleStudent)) is None and db.scalar(select(Student)) is None


def test_batch_id_from_other_cycle_404(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    c1, c2 = new_cycle(client, h), new_cycle(client, h)
    prev = upload(client, f"/dorm/cycles/{c1}/students/import/preview", STUDENT_HEADER,
                  students(1, "M", "2016", "SE"), h).json()
    assert client.post(f"/dorm/cycles/{c2}/students/import/{prev['batch_id']}/confirm", headers=h).status_code == 404
    assert client.post(f"/dorm/cycles/{c2}/students/import/{prev['batch_id']}/cancel", headers=h).status_code == 404
    inv = upload(client, "/dorm/inventory/import/preview",
                 ["block_code", "sex", "room"], [["B9", "M", "1"]], h).json()
    assert client.post(f"/dorm/cycles/{c1}/students/import/{inv['batch_id']}/confirm", headers=h).status_code == 404
    assert client.post(f"/dorm/cycles/{c1}/students/import/{prev['batch_id']}/confirm", headers=h).status_code == 200


def test_settings_patch_only_when_editable(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = new_cycle(client, h)
    body = {"batch_order": [" 2017 ", "2016", "2017", ""], "department_order": ["SE"],
            "fresh_block_per_batch": False, "allow_batch_overflow": True}
    resp = client.request("PATCH", f"/dorm/cycles/{cycle_id}/settings", json=body, headers=h)
    assert resp.status_code == 200, resp.text
    assert resp.json()["settings"] == {"batch_order": ["2017", "2016"], "department_order": ["SE"],
                                       "fresh_block_per_batch": False, "allow_batch_overflow": True}
    assert client.request("PATCH", f"/dorm/cycles/{cycle_id}/settings", json={"bogus": 1}, headers=h).status_code == 422
    _set_status(db, cycle_id, "approved")
    assert client.request("PATCH", f"/dorm/cycles/{cycle_id}/settings", json=body, headers=h).status_code == 409


def test_settings_changed_since_run_flag(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = seeded_cycle(client, h, INV, students(2, "M", "2016", "SE"), generate=True)
    assert client.get(f"/dorm/cycles/{cycle_id}", headers=h).json()["settings_changed_since_run"] is False
    resp = client.request("PATCH", f"/dorm/cycles/{cycle_id}/settings",
                          json={"fresh_block_per_batch": False}, headers=h)
    assert resp.json()["settings_changed_since_run"] is True and resp.json()["status"] == "generated"


def test_student_template(dorm_env):
    import io

    from openpyxl import load_workbook

    _app, db, client = dorm_env
    resp = client.get("/dorm/students/template", headers=_officer(db))
    rows = list(load_workbook(io.BytesIO(resp.content)).active.iter_rows(values_only=True))
    assert list(rows[0]) == STUDENT_HEADER and len(rows) == 2


def test_confirm_refused_if_cycle_was_generated_after_preview(dorm_env):
    """The preview promised no reset; a run made since then must not be wiped silently."""
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = seeded_cycle(client, h, INV, students(2, "M", "2016", "SE"))
    prev = upload(client, f"/dorm/cycles/{cycle_id}/students/import/preview", STUDENT_HEADER,
                  students(3, "M", "2016", "SE"), h).json()
    assert prev["resets_allocation"] is False
    assert client.post(f"/dorm/cycles/{cycle_id}/generate", headers=h).status_code == 200
    conf = client.post(f"/dorm/cycles/{cycle_id}/students/import/{prev['batch_id']}/confirm", headers=h)
    assert conf.status_code == 409 and "Upload the file again" in conf.json()["detail"]
    assert _status(db, cycle_id) == "generated"
    assert db.scalar(select(func.count()).select_from(DormAllocation)) == 2


def test_cancel_and_confirm_of_a_finished_batch_answer_409(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    cycle_id = new_cycle(client, h)
    prev, conf = import_students(client, h, cycle_id, students(1, "M", "2016", "SE"))
    assert conf.status_code == 200
    assert client.post(f"/dorm/cycles/{cycle_id}/students/import/{prev['batch_id']}/confirm", headers=h).status_code == 409
    assert client.post(f"/dorm/cycles/{cycle_id}/students/import/{prev['batch_id']}/cancel", headers=h).status_code == 409
