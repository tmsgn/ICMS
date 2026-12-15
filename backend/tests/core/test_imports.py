"""Tests for core preview-then-commit import framework and admin-only student import routes."""

from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook
from sqlalchemy import select

from app.core.audit import AuditLog
from app.core.imports import ImportBatch
from app.core.roles import ALL_ROLES, ROLE_ADMIN
from app.core.security import User, create_access_token, hash_password
from app.core.students import Student, StudentRepository


def _xlsx_bytes(rows: list[list[object]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _admin_headers(db) -> dict[str, str]:
    admin = User(
        username="admin_imp",
        email="admin_imp@bdu.edu.et",
        password_hash=hash_password("AdminPass!123"),
        role=ROLE_ADMIN,
        is_active=True,
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)
    return {"Authorization": f"Bearer {create_access_token(admin)}"}


def test_preview_does_not_save_and_confirm_saves_with_audit(sqlite_db, test_app) -> None:
    db, _LocalSession, _eng = sqlite_db
    _app, client = test_app
    headers = _admin_headers(db)

    raw = _xlsx_bytes(
        [
            ["student_id", "full_name", "department"],
            ["BDU1602534", "Abebe Kebede", "Computer Science"],
            [1602535, "Sara Tesfaye", "Software Engineering"],
            ["bdu/1602536", "Yonas Girma", "Information Technology"],
        ]
    )

    preview_resp = client.post(
        "/imports/students/preview",
        headers=headers,
        files={"file": ("students.xlsx", raw, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert preview_resp.status_code == 200, preview_resp.text
    preview = preview_resp.json()
    assert preview["status"] == "preview"
    assert preview["counts"]["total_rows"] == 3
    assert preview["counts"]["valid_rows"] == 3
    assert preview["counts"]["new"] == 3
    assert preview["errors"] == []
    assert preview["duplicates"] == []

    # Nothing saved to students table before confirm
    assert StudentRepository.list_all(db) == []

    confirm_resp = client.post(
        f"/imports/students/{preview['batch_id']}/confirm",
        headers=headers,
    )
    assert confirm_resp.status_code == 200, confirm_resp.text
    committed = confirm_resp.json()
    assert committed["status"] == "committed"
    assert committed["counts"]["created"] == 3

    saved_ids = [s.student_id for s in StudentRepository.list_all(db)]
    assert saved_ids == ["BDU1602534", "BDU1602535", "BDU1602536"]

    # Double-confirm rejected with 409
    again = client.post(f"/imports/students/{preview['batch_id']}/confirm", headers=headers)
    assert again.status_code == 409

    # Audit log recorded commit
    audits = list(db.scalars(select(AuditLog).where(AuditLog.action == "import_commit")))
    assert len(audits) == 1
    assert audits[0].entity_type == "students"


def test_errors_block_bad_rows_and_duplicates_are_reported(sqlite_db, test_app) -> None:
    db, _LocalSession, _eng = sqlite_db
    _app, client = test_app
    headers = _admin_headers(db)

    raw = _xlsx_bytes(
        [
            ["student_id", "full_name", "department"],
            ["BDU1602534", "Valid Student", "CS"],
            ["BAD-ID", "Broken Row", "CS"],
            ["1602534", "Duplicate Student", "CS"],
        ]
    )
    preview = client.post(
        "/imports/students/preview",
        headers=headers,
        files={"file": ("mixed.xlsx", raw, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).json()

    assert preview["counts"]["valid_rows"] == 1
    assert preview["counts"]["error_rows"] == 1
    assert preview["counts"]["duplicate_rows"] == 1
    assert len(preview["errors"]) == 1
    assert preview["errors"][0]["column"] == "student_id"
    assert len(preview["duplicates"]) == 1
    assert preview["duplicates"][0]["key"] == "BDU1602534"

    # Confirm saves ONLY the 1 valid non-duplicate row
    confirm = client.post(f"/imports/students/{preview['batch_id']}/confirm", headers=headers).json()
    assert confirm["counts"]["created"] == 1
    assert [s.student_id for s in StudentRepository.list_all(db)] == ["BDU1602534"]


def test_reimport_updates_and_adds_without_deleting_unless_explicit(sqlite_db, test_app) -> None:
    db, _LocalSession, _eng = sqlite_db
    _app, client = test_app
    headers = _admin_headers(db)

    first = _xlsx_bytes(
        [
            ["student_id", "full_name", "department"],
            ["BDU1602534", "Abebe Old", "CS"],
            ["BDU1602535", "Sara Keep", "SE"],
        ]
    )
    p1 = client.post(
        "/imports/students/preview",
        headers=headers,
        files={"file": ("v1.xlsx", first, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).json()
    client.post(f"/imports/students/{p1['batch_id']}/confirm", headers=headers)

    # Re-import omits BDU1602535, updates BDU1602534, adds BDU1602536
    second = _xlsx_bytes(
        [
            ["student_id", "full_name", "department"],
            ["BDU1602534", "Abebe New", "CS"],
            ["BDU1602536", "Yonas Added", "IT"],
        ]
    )
    p2 = client.post(
        "/imports/students/preview",
        headers=headers,
        files={"file": ("v2.xlsx", second, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).json()
    assert p2["counts"]["new"] == 1
    assert p2["counts"]["updated"] == 1
    assert len(p2["changed_values"]) == 1
    assert p2["changed_values"][0]["changes"]["full_name"] == {
        "old": "Abebe Old",
        "new": "Abebe New",
    }

    c2 = client.post(f"/imports/students/{p2['batch_id']}/confirm", headers=headers).json()
    assert c2["counts"]["created"] == 1
    assert c2["counts"]["updated"] == 1
    assert c2["counts"]["deleted"] == 0
    # Omitted student BDU1602535 is NOT deleted by default
    all_students = {s.student_id: s.full_name for s in StudentRepository.list_all(db)}
    assert all_students == {
        "BDU1602534": "Abebe New",
        "BDU1602535": "Sara Keep",
        "BDU1602536": "Yonas Added",
    }

    # Explicit allow_delete=true removes omitted students
    p3 = client.post(
        "/imports/students/preview",
        headers=headers,
        files={"file": ("v3.xlsx", second, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).json()
    c3 = client.post(
        f"/imports/students/{p3['batch_id']}/confirm?allow_delete=true", headers=headers
    ).json()
    assert c3["counts"]["deleted"] == 1
    assert sorted(s.student_id for s in StudentRepository.list_all(db)) == [
        "BDU1602534",
        "BDU1602536",
    ]


def test_cancel_preview_and_admin_only_permissions(sqlite_db, test_app) -> None:
    db, _LocalSession, _eng = sqlite_db
    _app, client = test_app

    # Non-admin roles get 403; anonymous gets 401
    raw = _xlsx_bytes([["student_id"], ["BDU1602534"]])
    assert (
        client.post(
            "/imports/students/preview",
            files={"file": ("s.xlsx", raw, "application/octet-stream")},
        ).status_code
        == 401
    )
    for role in ALL_ROLES:
        if role == ROLE_ADMIN:
            continue
        u = User(
            username=f"imp_{role}",
            email=None,
            password_hash=hash_password("Pass!123"),
            role=role,
            is_active=True,
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        resp = client.post(
            "/imports/students/preview",
            headers={"Authorization": f"Bearer {create_access_token(u)}"},
            files={"file": ("s.xlsx", raw, "application/octet-stream")},
        )
        assert resp.status_code == 403, role

    headers = _admin_headers(db)
    preview = client.post(
        "/imports/students/preview",
        headers=headers,
        files={"file": ("cancel.xlsx", raw, "application/octet-stream")},
    ).json()
    cancel = client.post(f"/imports/students/{preview['batch_id']}/cancel", headers=headers)
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "cancelled"
    assert db.get(ImportBatch, preview["batch_id"]).status == "cancelled"
    assert list(db.scalars(select(Student))) == []


def test_upload_limits_reject_non_xlsx_and_oversized_files(sqlite_db, test_app, monkeypatch) -> None:
    db, _LocalSession, _eng = sqlite_db
    _app, client = test_app
    headers = _admin_headers(db)

    # Non-.xlsx file rejected with 400
    bad_ext = client.post(
        "/imports/students/preview",
        headers=headers,
        files={"file": ("students.csv", b"student_id\nBDU1602534\n", "text/csv")},
    )
    assert bad_ext.status_code == 400
    assert ".xlsx" in bad_ext.json()["detail"]

    # Oversized file rejected with 413
    monkeypatch.setattr("app.core.imports.settings.MAX_UPLOAD_BYTES", 64)
    raw = _xlsx_bytes([["student_id"], ["BDU1602534"]])
    assert len(raw) > 64
    too_big = client.post(
        "/imports/students/preview",
        headers=headers,
        files={"file": ("big.xlsx", raw, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert too_big.status_code == 413
    assert "too large" in too_big.json()["detail"].lower()


def test_preview_expiry_and_cleanup_in_database(sqlite_db, test_app) -> None:
    from datetime import datetime, timedelta, timezone

    from app.core.imports import cleanup_expired_previews

    db, LocalSession, _eng = sqlite_db
    _app, client = test_app
    headers = _admin_headers(db)

    raw = _xlsx_bytes([["student_id"], ["BDU1602534"]])
    preview = client.post(
        "/imports/students/preview",
        headers=headers,
        files={"file": ("exp.xlsx", raw, "application/octet-stream")},
    ).json()
    batch_id = preview["batch_id"]
    assert preview["expires_at"] is not None

    # Verify stored in DB (readable from a brand-new session)
    with LocalSession() as fresh_db:
        stored = fresh_db.get(ImportBatch, batch_id)
        assert stored is not None
        assert stored.preview_payload is not None
        # Force expiry into the past
        stored.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        fresh_db.commit()

    # Confirming expired preview returns 410 Gone
    resp = client.post(f"/imports/students/{batch_id}/confirm", headers=headers)
    assert resp.status_code == 410
    assert "expired" in resp.json()["detail"].lower()

    # Second preview cleaned up by cleanup_expired_previews()
    preview2 = client.post(
        "/imports/students/preview",
        headers=headers,
        files={"file": ("exp2.xlsx", raw, "application/octet-stream")},
    ).json()
    with LocalSession() as fresh_db:
        b2 = fresh_db.get(ImportBatch, preview2["batch_id"])
        b2.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        fresh_db.commit()
        cleaned = cleanup_expired_previews(fresh_db)
        fresh_db.commit()
        assert cleaned == 1
        assert fresh_db.get(ImportBatch, preview2["batch_id"]).status == "expired"
        assert fresh_db.get(ImportBatch, preview2["batch_id"]).preview_payload is None


def test_per_importer_allowed_roles_enforced_on_preview_confirm_cancel(sqlite_db, test_app) -> None:
    from app.core.imports import ImportIssue, register_importer, unregister_importer
    from app.core.roles import ROLE_DORM_OFFICER, ROLE_TIMETABLE_OFFICER

    class _DummyTimetableImporter:
        kind = "dummy_tt_test"
        allowed_roles = (ROLE_TIMETABLE_OFFICER, ROLE_ADMIN)

        def parse(self, file_bytes: bytes, filename: str):
            return [{"_row": 2, "code": "CS101"}]

        def validate(self, row: dict) -> list[ImportIssue]:
            return []

        def apply(self, db, rows, batch, *, allow_delete: bool = False) -> dict[str, int]:
            return {"created": len(rows)}

    db, _LocalSession, _eng = sqlite_db
    _app, client = test_app
    register_importer(_DummyTimetableImporter())
    try:
        tt_user = User(
            username="tt_imp",
            email=None,
            password_hash=hash_password("Pass!123"),
            role=ROLE_TIMETABLE_OFFICER,
            is_active=True,
        )
        dorm_user = User(
            username="dorm_imp",
            email=None,
            password_hash=hash_password("Pass!123"),
            role=ROLE_DORM_OFFICER,
            is_active=True,
        )
        db.add_all([tt_user, dorm_user])
        db.commit()
        tt_hdr = {"Authorization": f"Bearer {create_access_token(tt_user)}"}
        dorm_hdr = {"Authorization": f"Bearer {create_access_token(dorm_user)}"}
        admin_hdr = _admin_headers(db)

        raw = _xlsx_bytes([["code"], ["CS101"]])
        files = {"file": ("tt.xlsx", raw, "application/octet-stream")}

        # Anonymous -> 401
        assert client.post("/imports/dummy_tt_test/preview", files=files).status_code == 401
        # Dorm officer -> 403
        assert client.post("/imports/dummy_tt_test/preview", headers=dorm_hdr, files=files).status_code == 403
        # Timetable officer -> 200 preview + 200 confirm
        p_tt = client.post("/imports/dummy_tt_test/preview", headers=tt_hdr, files=files)
        assert p_tt.status_code == 200
        bid = p_tt.json()["batch_id"]
        # Dorm officer cannot confirm or cancel timetable batch -> 403
        assert client.post(f"/imports/dummy_tt_test/{bid}/confirm", headers=dorm_hdr).status_code == 403
        assert client.post(f"/imports/dummy_tt_test/{bid}/cancel", headers=dorm_hdr).status_code == 403
        assert client.post(f"/imports/dummy_tt_test/{bid}/confirm", headers=tt_hdr).status_code == 200

        # Admin -> 200 preview + 200 cancel
        p_adm = client.post("/imports/dummy_tt_test/preview", headers=admin_hdr, files=files)
        assert p_adm.status_code == 200
        assert (
            client.post(
                f"/imports/dummy_tt_test/{p_adm.json()['batch_id']}/cancel", headers=admin_hdr
            ).status_code
            == 200
        )
    finally:
        unregister_importer("dummy_tt_test")
