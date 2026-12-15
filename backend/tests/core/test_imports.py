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
