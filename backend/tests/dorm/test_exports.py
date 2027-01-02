"""Task 12: portal and unplaced Excel exports, notice-board PDF."""

from __future__ import annotations

import io

from openpyxl import load_workbook
from sqlalchemy import select

from app.core.roles import ROLE_DORM_OFFICER
from app.modules.dorm.exports import PORTAL_COLUMNS
from app.modules.dorm.models import DormBlock, DormCycle

from .conftest import auth, import_inventory, import_students, make_user, new_cycle, seeded_cycle, students

INV = [["B1", None, "M", "10", None, 2, None], ["B1", None, "M", "2", None, 2, None],
       ["B2", None, "M", "301", None, 4, None]]


def _approved(dorm_env, rows, *, status="approved"):
    _app, db, client = dorm_env
    h = auth(make_user(db, ROLE_DORM_OFFICER))
    cid = seeded_cycle(client, h, INV, rows, generate=True)
    client.post(f"/dorm/cycles/{cid}/approve", headers=h)
    if status == "published":
        client.post(f"/dorm/cycles/{cid}/publish", headers=h)
    return db, client, h, cid


def _sheet(content):
    return [list(r) for r in load_workbook(io.BytesIO(content)).active.iter_rows(values_only=True)]


def test_portal_columns_and_rows(dorm_env):
    db, client, h, cid = _approved(dorm_env, students(6, "M", "2016", "SE"))
    resp = client.get(f"/dorm/cycles/{cid}/export/portal", headers=h)
    assert resp.status_code == 200
    assert resp.headers["content-disposition"] == f'attachment; filename="dorm-portal-{cid}.xlsx"'
    rows = _sheet(resp.content)
    assert tuple(rows[0]) == PORTAL_COLUMNS
    assert len(rows) - 1 == 6
    assert all(str(r[0]).startswith("BDU") for r in rows[1:])
    assert rows[1][2] == "M" and rows[1][3] == "2016" and rows[1][4] == "SE"


def test_portal_natural_order(dorm_env):
    """Room '10' was imported first, but the export lists room 2 before room 10."""
    db, client, h, cid = _approved(dorm_env, students(8, "M", "2016", "SE"))
    rows = _sheet(client.get(f"/dorm/cycles/{cid}/export/portal", headers=h).content)[1:]
    order = [(r[5], r[6], r[7]) for r in rows]
    blocks_rooms = list(dict.fromkeys((b, rm) for b, rm, _ in order))
    assert blocks_rooms == [("B1", "2"), ("B1", "10"), ("B2", "301")]
    assert [bed for b, rm, bed in order if rm == "301"] == ["1", "2", "3", "4"]


def test_unplaced_export_reasons(dorm_env):
    db, client, h, cid = _approved(dorm_env, students(10, "M", "2016", "SE"))   # 8 beds
    resp = client.get(f"/dorm/cycles/{cid}/export/unplaced", headers=h)
    assert resp.headers["content-disposition"] == f'attachment; filename="dorm-unplaced-{cid}.xlsx"'
    rows = _sheet(resp.content)
    assert rows[0] == ["student_id", "full_name", "sex", "batch", "department", "reason"]
    assert [r[5] for r in rows[1:]] == ["No free bed in male blocks (batch 2016)"] * 2


def test_notice_board_pdf_starts_with_pdf_magic(dorm_env):
    db, client, h, cid = _approved(dorm_env, students(3, "M", "2016", "SE"), status="published")
    resp = client.get(f"/dorm/cycles/{cid}/export/notice-board", headers=h)
    assert resp.status_code == 200 and resp.content.startswith(b"%PDF")
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.headers["content-disposition"] == f'attachment; filename="dorm-notice-board-{cid}.pdf"'
    name = db.get(DormCycle, cid).name
    assert f"Block B1".encode() in resp.content and name.encode() in resp.content


def test_proctor_notice_board_only_own_blocks(dorm_env):
    db, client, h, cid = _approved(dorm_env, students(8, "M", "2016", "SE"), status="published")
    b1 = db.scalar(select(DormBlock).where(DormBlock.code == "B1"))
    created = client.post("/dorm/proctors", json={"username": "p.b1", "full_name": "P", "block_ids": [b1.id]},
                          headers=h).json()
    tok = client.post("/auth/login", json={"username": "p.b1", "password": created["temporary_password"]}).json()
    ph = {"Authorization": f"Bearer {tok['access_token']}"}
    resp = client.get("/dorm/proctor/notice-board", headers=ph)
    assert resp.status_code == 200 and resp.content.startswith(b"%PDF")
    assert b"Block B1" in resp.content and b"Block B2" not in resp.content


def test_proctor_notice_board_without_published_cycle_409(dorm_env):
    db, client, h, cid = _approved(dorm_env, students(2, "M", "2016", "SE"))
    created = client.post("/dorm/proctors", json={"username": "p.x", "full_name": "P"}, headers=h).json()
    tok = client.post("/auth/login", json={"username": "p.x", "password": created["temporary_password"]}).json()
    assert client.get("/dorm/proctor/notice-board",
                      headers={"Authorization": f"Bearer {tok['access_token']}"}).status_code == 409


def test_exports_409_in_draft(dorm_env):
    _app, db, client = dorm_env
    h = auth(make_user(db, ROLE_DORM_OFFICER))
    import_inventory(client, h, INV)
    cid = new_cycle(client, h)
    import_students(client, h, cid, students(2, "M", "2016", "SE"))
    for kind in ("portal", "unplaced", "notice-board"):
        assert client.get(f"/dorm/cycles/{cid}/export/{kind}", headers=h).status_code == 409, kind
    client.post(f"/dorm/cycles/{cid}/generate", headers=h)
    assert client.get(f"/dorm/cycles/{cid}/export/portal", headers=h).status_code == 409, "generated is not enough"
    assert client.get("/dorm/cycles/9999/export/portal", headers=h).status_code == 404


def test_export_with_no_placements_is_header_only(dorm_env):
    db, client, h, cid = _approved(dorm_env, students(2, "F", "2016", "SE"))   # no female blocks
    rows = _sheet(client.get(f"/dorm/cycles/{cid}/export/portal", headers=h).content)
    assert len(rows) == 1
    assert client.get(f"/dorm/cycles/{cid}/export/notice-board", headers=h).content.startswith(b"%PDF")


def test_notice_board_survives_markup_in_names(dorm_env):
    """ReportLab Paragraph parses markup; a cycle named '2019 <b & E.C.' must not crash the PDF."""
    _app, db, client = dorm_env
    h = auth(make_user(db, ROLE_DORM_OFFICER))
    import_inventory(client, h, [["<B&1>", None, "M", "<10>", None, 2, None]])
    resp = client.post("/dorm/cycles", json={"name": "2019 <b & E.C.", "academic_year": "2019", "semester": "1"},
                       headers=h)
    cid = resp.json()["id"]
    import_students(client, h, cid, students(2, "M", "2016", "R&D <lab>"))
    client.post(f"/dorm/cycles/{cid}/generate", headers=h)
    client.post(f"/dorm/cycles/{cid}/approve", headers=h)
    pdf = client.get(f"/dorm/cycles/{cid}/export/notice-board", headers=h)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert b"E.C." in pdf.content


def test_formula_like_text_stays_text(dorm_env):
    _app, db, client = dorm_env
    h = auth(make_user(db, ROLE_DORM_OFFICER))
    import_inventory(client, h, INV)
    cid = new_cycle(client, h)
    # an Excel text cell can hold "=..." (typed as '=1+1); build the upload with explicit text cells
    from openpyxl import Workbook

    from .conftest import STUDENT_HEADER

    wb = Workbook()
    ws = wb.active
    ws.append(STUDENT_HEADER)
    ws.append(["BDU1609001", "x", "M", "2016", "x", None])
    for col, text in ((2, '=HYPERLINK("http://x","a")'), (5, "=1+1")):
        ws.cell(row=2, column=col).value = text
        ws.cell(row=2, column=col).data_type = "s"
    buf = io.BytesIO()
    wb.save(buf)
    files = {"file": ("s.xlsx", buf.getvalue(), "application/octet-stream")}
    prev = client.post(f"/dorm/cycles/{cid}/students/import/preview", files=files, headers=h).json()
    assert prev["counts"]["valid_rows"] == 1, prev
    assert client.post(f"/dorm/cycles/{cid}/students/import/{prev['batch_id']}/confirm", headers=h).status_code == 200
    client.post(f"/dorm/cycles/{cid}/generate", headers=h)
    client.post(f"/dorm/cycles/{cid}/approve", headers=h)
    ws = load_workbook(io.BytesIO(client.get(f"/dorm/cycles/{cid}/export/portal", headers=h).content)).active
    name, dept = ws.cell(row=2, column=2), ws.cell(row=2, column=5)
    assert (name.data_type, dept.data_type) == ("s", "s")
    assert name.value == '=HYPERLINK("http://x","a")' and dept.value == "=1+1"
