"""Task 5: inventory import (preview, then confirm) and room/bed availability."""

from __future__ import annotations

import io

from openpyxl import load_workbook
from sqlalchemy import select

from app.core.audit import AuditLog
from app.core.roles import ROLE_DORM_OFFICER
from app.modules.dorm.models import DormBed, DormBlock, DormRoom
from app.modules.dorm.parsing import cell_text, parse_sex, parse_yes_no

from .conftest import allocate_bed, auth, make_user, xlsx_bytes

HEADER = ["block_code", "block_name", "sex", "room", "floor", "capacity", "available"]
BASIC = [
    ["B12", "Block 12", "M", 204, 2, 6, "yes"],
    ["B12", "Block 12", "M", 205, 2, None, None],
    ["G1", None, "Female", 101, 1, 4, "no"],
]


def _upload(client, headers, rows, *, header=HEADER, filename="inventory.xlsx"):
    files = {"file": (filename, xlsx_bytes([header, *rows]),
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    return client.post("/dorm/inventory/import/preview", files=files, headers=headers)


def _import(client, headers, rows, *, allow_delete=False, **kw):
    prev = _upload(client, headers, rows, **kw)
    assert prev.status_code == 200, prev.text
    body = prev.json()
    conf = client.post(f"/dorm/inventory/import/{body['batch_id']}/confirm",
                       params={"allow_delete": str(allow_delete).lower()}, headers=headers)
    return body, conf


def _officer(db):
    return auth(make_user(db, ROLE_DORM_OFFICER))


def _room(db, block, room):
    return db.scalar(select(DormRoom).join(DormBlock).where(DormBlock.code == block, DormRoom.code == room))


def _labels(db, room):
    return sorted((b.label for b in db.scalars(select(DormBed).where(DormBed.room_id == room.id))), key=int)


# ------------------------------------------------------------------ parsing helpers


def test_parsing_helpers():
    assert cell_text(2016.0) == "2016" and cell_text(204) == "204"
    assert cell_text("  Software   Eng ") == "Software Eng"
    assert cell_text(None) is None and cell_text("   ") is None
    assert cell_text(2.5) == "2.5"
    assert [parse_sex(v) for v in ("m", "Male", " FEMALE ", "f")] == ["M", "M", "F", "F"]
    for bad in ("x", "", None, "mf"):
        try:
            parse_sex(bad)
        except ValueError as exc:
            assert str(exc) == "Sex must be M, F, Male or Female."
        else:
            raise AssertionError(bad)
    assert parse_yes_no("Yes", True) is True and parse_yes_no("n", True) is False
    assert parse_yes_no(None, False) is False and parse_yes_no(1, False) is True
    assert parse_yes_no(0.0, True) is False


# ------------------------------------------------------------------ preview and confirm


def test_preview_then_confirm_creates_blocks_rooms_beds(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    prev = _upload(client, h, BASIC)
    assert prev.status_code == 200, prev.text
    assert prev.json()["counts"]["valid_rows"] == 3 and prev.json()["counts"]["new"] == 3
    assert db.scalar(select(DormBlock)) is None, "preview must not write domain rows"

    conf = client.post(f"/dorm/inventory/import/{prev.json()['batch_id']}/confirm", headers=h)
    assert conf.status_code == 200, conf.text
    c = conf.json()["counts"]
    assert (c["blocks_created"], c["rooms_created"], c["beds_created"]) == (2, 3, 16)
    blocks = {b.code: b for b in db.scalars(select(DormBlock))}
    assert set(blocks) == {"B12", "G1"}
    assert blocks["B12"].sex == "M" and blocks["G1"].sex == "F"
    assert blocks["G1"].name == "G1", "block_name defaults to the code"
    assert blocks["B12"].sort_order < blocks["G1"].sort_order, "row order sets block order"
    assert _room(db, "B12", "205").capacity == 6
    assert _room(db, "G1", "101").is_available is False
    assert _labels(db, _room(db, "B12", "204")) == ["1", "2", "3", "4", "5", "6"]
    assert _room(db, "B12", "204").floor == "2"
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "import_commit"))
    assert audit is not None and audit.entity_type == "dorm_inventory"


def test_numeric_room_cell_becomes_text(dorm_env):
    _app, db, client = dorm_env
    _body, conf = _import(client, _officer(db), [["B12", None, "M", 204.0, None, 6.0, None]])
    assert conf.status_code == 200, conf.text
    room = db.scalar(select(DormRoom))
    assert room.code == "204" and room.capacity == 6


def test_headers_are_cleaned_and_missing_required_column_is_400(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    messy = [" Block Code ", "SEX", "Room", "Capacity"]
    prev = _upload(client, h, [["B1", "m", "1", 2]], header=messy)
    assert prev.status_code == 200, prev.text
    bad = _upload(client, h, [["B1", "1"]], header=["block_code", "room"])
    assert bad.status_code == 400 and bad.json()["detail"] == "Required column 'sex' is missing."


def test_bad_uploads_are_400(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    assert _upload(client, h, BASIC, filename="inv.csv").status_code == 400
    files = {"file": ("inv.xlsx", b"not a workbook", "application/octet-stream")}
    assert client.post("/dorm/inventory/import/preview", files=files, headers=h).status_code == 400
    files = {"file": ("inv.xlsx", b"", "application/octet-stream")}
    assert client.post("/dorm/inventory/import/preview", files=files, headers=h).status_code == 400


def test_row_errors_are_reported_and_skipped(dorm_env):
    _app, db, client = dorm_env
    rows = [
        ["B1", None, "X", "1", None, 2, None],      # bad sex
        [None, None, "M", "2", None, 2, None],      # missing block code
        ["B1", None, "M", None, None, 2, None],     # missing room
        ["B1", None, "M", "3", None, 0, None],      # capacity must be positive
        ["B1", None, "M", "4", None, "six", None],  # capacity not a number
        ["B1", None, "M", "5", None, 2, "maybe"],   # bad available
        ["B1", None, "M", "6", None, 2, None],      # fine
        ["b1", None, "M", "6 ", None, 2, None],     # duplicate of the row above (case, space)
    ]
    body, conf = _import(client, _officer(db), rows)
    errs = {(e["row"], e["column"]) for e in body["errors"]}
    assert errs == {(2, "sex"), (3, "block_code"), (4, "room"), (5, "capacity"), (6, "capacity"),
                    (7, "available")}
    assert [d["row"] for d in body["duplicates"]] == [9]
    assert conf.status_code == 200
    assert [r.code for r in db.scalars(select(DormRoom))] == ["6"]


def test_block_sex_change_is_preview_error(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, BASIC)
    body, conf = _import(client, h, [["B12", None, "F", 204, None, 6, None], ["G1", None, "F", 102, None, 4, None]])
    assert [(e["row"], e["column"], e["message"]) for e in body["errors"]] == [
        (2, "sex", "Block B12 is male; sex blocks never change.")]
    assert body["counts"]["valid_rows"] == 1 and body["counts"]["error_rows"] == 1
    assert body["counts"]["new"] == 1
    assert conf.status_code == 200
    assert db.scalar(select(DormBlock).where(DormBlock.code == "B12")).sex == "M"
    assert _room(db, "G1", "102") is not None


def test_conflicting_sex_inside_file(dorm_env):
    _app, db, client = dorm_env
    body, _conf = _import(client, _officer(db), [["B12", None, "M", 1, None, 2, None],
                                                  ["B12", None, "F", 2, None, 2, None],
                                                  ["B12", None, "M", 3, None, 2, None]])
    assert [(e["row"], e["column"]) for e in body["errors"]] == [(3, "sex")]
    assert "B12" in body["errors"][0]["message"]
    assert sorted(r.code for r in db.scalars(select(DormRoom))) == ["1", "3"]


def test_capacity_reduction_below_allocated_bed_refused(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, BASIC)
    bed6 = db.scalar(select(DormBed).where(DormBed.room_id == _room(db, "B12", "204").id, DormBed.label == "6"))
    allocate_bed(db, bed6.id, status="draft")
    body, _conf = _import(client, h, [["B12", None, "M", 204, None, 4, None]])
    assert [(e["row"], e["column"]) for e in body["errors"]] == [(2, "capacity")]
    assert _labels(db, _room(db, "B12", "204")) == ["1", "2", "3", "4", "5", "6"]


def test_capacity_shrink_and_grow_adjusts_beds(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, BASIC)
    bed2 = db.scalar(select(DormBed).where(DormBed.room_id == _room(db, "B12", "204").id, DormBed.label == "2"))
    allocate_bed(db, bed2.id, status="generated")          # below the new capacity: no conflict
    _b, conf = _import(client, h, [["B12", None, "M", 204, None, 3, None]])
    assert conf.status_code == 200 and conf.json()["counts"]["beds_removed"] == 3
    assert _labels(db, _room(db, "B12", "204")) == ["1", "2", "3"]
    _b, conf = _import(client, h, [["B12", None, "M", 204, None, 10, None]])
    assert conf.json()["counts"]["beds_created"] == 7
    assert _labels(db, _room(db, "B12", "204")) == [str(i) for i in range(1, 11)]


def test_shrink_keeps_beds_used_by_closed_cycles_as_unavailable(dorm_env):
    """History in a closed cycle still points at the bed, so it is retired, not deleted."""
    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, BASIC)
    room = _room(db, "B12", "204")
    bed6 = db.scalar(select(DormBed).where(DormBed.room_id == room.id, DormBed.label == "6"))
    allocate_bed(db, bed6.id, status="closed")
    _b, conf = _import(client, h, [["B12", None, "M", 204, None, 4, None]])
    assert conf.status_code == 200, conf.text
    db.expire_all()
    beds = {b.label: b for b in db.scalars(select(DormBed).where(DormBed.room_id == room.id))}
    assert set(beds) == {"1", "2", "3", "4", "6"} and beds["6"].is_available is False


def test_blank_cells_keep_existing_values_on_reimport(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, [["B12", "Block Twelve", "M", 204, 2, 8, "no"]])
    body, _c = _import(client, h, [["B12", None, "M", 204, None, None, None]])
    assert body["counts"]["unchanged"] == 1
    room = _room(db, "B12", "204")
    db.refresh(room)
    assert (room.capacity, room.is_available, room.floor) == (8, False, "2")
    assert db.scalar(select(DormBlock)).name == "Block Twelve"


def test_diff_reports_changed_values(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, BASIC)
    body, _c = _import(client, h, [["B12", "Block 12", "M", 204, 3, 6, "yes"],
                                   ["B12", "Block 12", "M", 205, 2, 6, None],
                                   ["B12", "Block 12", "M", 206, 2, 6, None]])
    assert (body["counts"]["new"], body["counts"]["updated"], body["counts"]["unchanged"]) == (1, 1, 1)
    assert body["changed_values"] == [{"row": 2, "key": "b12|204", "changes": {"floor": {"old": "2", "new": "3"}}}]


def test_reimport_updates_never_deletes_by_default(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, BASIC)
    _b, conf = _import(client, h, [["B12", None, "M", 204, None, 6, None]])
    assert conf.json()["counts"]["rooms_deleted"] == 0
    assert _room(db, "B12", "205") is not None and _room(db, "G1", "101") is not None


def test_allow_delete_removes_unallocated_rooms(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, BASIC)
    _b, conf = _import(client, h, [["B12", None, "M", 204, None, 6, None]], allow_delete=True)
    assert conf.status_code == 200, conf.text
    c = conf.json()["counts"]
    assert (c["rooms_deleted"], c["blocks_deleted"]) == (2, 1)
    assert _room(db, "B12", "205") is None
    assert [b.code for b in db.scalars(select(DormBlock))] == ["B12"]


def test_allow_delete_refuses_allocated_room(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, BASIC)
    bed = db.scalar(select(DormBed).where(DormBed.room_id == _room(db, "B12", "205").id))
    allocate_bed(db, bed.id, status="generated")
    _b, conf = _import(client, h, [["B12", None, "M", 204, None, 6, None]], allow_delete=True)
    assert conf.status_code == 409
    assert "205" in conf.json()["detail"]
    db.expire_all()
    assert _room(db, "B12", "205") is not None and _room(db, "G1", "101") is not None


def test_confirm_rechecks_conflicts_that_appear_after_preview(dorm_env):
    """A bed allocated between preview and confirm must still block the shrink."""
    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, BASIC)
    prev = _upload(client, h, [["B12", None, "M", 204, None, 4, None]]).json()
    assert prev["errors"] == []
    bed6 = db.scalar(select(DormBed).where(DormBed.room_id == _room(db, "B12", "204").id, DormBed.label == "6"))
    allocate_bed(db, bed6.id, status="draft")
    conf = client.post(f"/dorm/inventory/import/{prev['batch_id']}/confirm", headers=h)
    assert conf.status_code == 409
    # the generic core route goes through the same apply() and is refused too
    prev2 = _upload(client, h, [["B12", None, "M", 204, None, 6, None], ["B12", None, "F", 999, None, 1, None]]).json()
    assert len(prev2["errors"]) == 1


def test_confirm_and_cancel_errors(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    assert client.post("/dorm/inventory/import/9999/confirm", headers=h).status_code == 404
    prev = _upload(client, h, BASIC).json()
    assert client.post(f"/dorm/inventory/import/{prev['batch_id']}/cancel", headers=h).status_code == 200
    assert client.post(f"/dorm/inventory/import/{prev['batch_id']}/confirm", headers=h).status_code == 409
    assert db.scalar(select(DormBlock)) is None


def test_template_has_expected_headers(dorm_env):
    _app, db, client = dorm_env
    resp = client.get("/dorm/inventory/template", headers=_officer(db))
    assert resp.status_code == 200
    ws = load_workbook(io.BytesIO(resp.content)).active
    rows = list(ws.iter_rows(values_only=True))
    assert list(rows[0]) == HEADER and len(rows) == 2


# ------------------------------------------------------------------ blocks listing and availability


def test_list_blocks_counts(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, BASIC)
    bed = db.scalar(select(DormBed).where(DormBed.room_id == _room(db, "B12", "204").id, DormBed.label == "1"))
    assert client.request("PATCH", f"/dorm/beds/{bed.id}", json={"is_available": False}, headers=h).status_code == 200
    blocks = client.get("/dorm/blocks", headers=h).json()
    assert [b["code"] for b in blocks] == ["B12", "G1"]
    b12, g1 = blocks
    assert (b12["beds_total"], b12["beds_usable"], b12["proctor_count"]) == (12, 11, 0)
    assert (g1["beds_total"], g1["beds_usable"]) == (4, 0), "an unavailable room has no usable beds"
    assert [r["code"] for r in b12["rooms"]] == ["204", "205"]
    assert [x["label"] for x in b12["rooms"][0]["beds"]] == ["1", "2", "3", "4", "5", "6"]


def test_patch_bed_unavailable_refused_when_published(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, BASIC)
    room = _room(db, "B12", "204")
    bed = db.scalar(select(DormBed).where(DormBed.room_id == room.id, DormBed.label == "1"))
    allocate_bed(db, bed.id, status="published")
    assert client.request("PATCH", f"/dorm/beds/{bed.id}", json={"is_available": False}, headers=h).status_code == 409
    assert client.request("PATCH", f"/dorm/rooms/{room.id}", json={"is_available": False}, headers=h).status_code == 409
    # making it available again is always allowed
    assert client.request("PATCH", f"/dorm/beds/{bed.id}", json={"is_available": True}, headers=h).status_code == 200


def test_patch_allowed_for_draft_allocation_and_audited(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, BASIC)
    room = _room(db, "B12", "205")
    bed = db.scalar(select(DormBed).where(DormBed.room_id == room.id))
    allocate_bed(db, bed.id, status="draft")
    resp = client.request("PATCH", f"/dorm/rooms/{room.id}", json={"is_available": False}, headers=h)
    assert resp.status_code == 200 and resp.json()["is_available"] is False
    actions = {a.action for a in db.scalars(select(AuditLog))}
    assert "dorm_room_availability" in actions


def test_patch_missing_or_bad_body(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    assert client.request("PATCH", "/dorm/beds/9999", json={"is_available": False}, headers=h).status_code == 404
    assert client.request("PATCH", "/dorm/rooms/9999", json={"is_available": False}, headers=h).status_code == 404
    _import(client, h, BASIC)
    room = _room(db, "B12", "204")
    assert client.request("PATCH", f"/dorm/rooms/{room.id}", json={}, headers=h).status_code == 422


# ------------------------------------------------------------------ review follow-ups


def test_allow_delete_refused_when_preview_rejected_rows(dorm_env):
    """A typo in one row must not make its room look 'missing' and get deleted."""
    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, [["B1", None, "M", 101, None, 2, None], ["B1", None, "M", 102, None, 2, None]])
    body, conf = _import(client, h, [["B1", None, "M", 101, None, 2, None], ["B1", None, "M", 102, None, "abc", None]],
                         allow_delete=True)
    assert len(body["errors"]) == 1
    assert conf.status_code == 409 and "rejected 1 row" in conf.json()["detail"]
    assert _room(db, "B1", "102") is not None
    # a conflict row (sex change) counts too
    body, conf = _import(client, h, [["B1", None, "M", 101, None, 2, None], ["B1", None, "F", 102, None, 2, None]],
                         allow_delete=True)
    assert conf.status_code == 409 and _room(db, "B1", "102") is not None
    # without allow_delete the valid rows still go in
    _b, conf = _import(client, h, [["B1", None, "M", 101, None, 3, None], ["B1", None, "M", 102, None, "abc", None]])
    assert conf.status_code == 200


def test_import_cannot_switch_off_a_locked_room(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, BASIC)
    bed = db.scalar(select(DormBed).where(DormBed.room_id == _room(db, "B12", "204").id))
    allocate_bed(db, bed.id, status="approved")
    body, _c = _import(client, h, [["B12", None, "M", 204, None, None, "no"]])
    assert [(e["row"], e["column"]) for e in body["errors"]] == [(2, "available")]
    db.expire_all()
    assert _room(db, "B12", "204").is_available is True


def test_retired_beds_come_back_when_capacity_grows(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, [["B1", None, "M", 101, None, 3, None]])
    room = _room(db, "B1", "101")
    bed3 = db.scalar(select(DormBed).where(DormBed.room_id == room.id, DormBed.label == "3"))
    bed1 = db.scalar(select(DormBed).where(DormBed.room_id == room.id, DormBed.label == "1"))
    allocate_bed(db, bed3.id, status="closed")
    client.request("PATCH", f"/dorm/beds/{bed1.id}", json={"is_available": False}, headers=h)   # broken bed
    _b, conf = _import(client, h, [["B1", None, "M", 101, None, 2, None]])
    assert conf.json()["counts"]["beds_retired"] == 1
    _b, conf = _import(client, h, [["B1", None, "M", 101, None, 3, None]])
    assert conf.json()["counts"]["beds_restored"] == 1 and conf.json()["counts"]["beds_created"] == 0
    db.expire_all()
    avail = {b.label: b.is_available for b in db.scalars(select(DormBed).where(DormBed.room_id == room.id))}
    assert avail == {"1": False, "2": True, "3": True}, "the officer's broken bed stays off"


def test_long_text_cells_are_row_errors(dorm_env):
    _app, db, client = dorm_env
    body, conf = _import(client, _officer(db), [["B1", "N" * 121, "M", 1, None, 2, None],
                                                 ["B1", None, "M", 2, "F" * 17, 2, None],
                                                 ["B" * 33, None, "M", 3, None, 2, None],
                                                 ["B1", None, "M", "R" * 33, None, 2, None]])
    assert {(e["row"], e["column"]) for e in body["errors"]} == {(2, "block_name"), (3, "floor"),
                                                                  (4, "block_code"), (5, "room")}


def test_generic_core_route_cannot_apply_a_conflicting_batch(dorm_env):
    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, BASIC)
    files = {"file": ("inv.xlsx", xlsx_bytes([HEADER, ["B12", None, "F", 204, None, 6, None]]), "application/octet-stream")}
    prev = client.post("/imports/dorm_inventory/preview", files=files, headers=h)
    assert prev.status_code == 200
    conf = client.post(f"/imports/dorm_inventory/{prev.json()['batch_id']}/confirm", headers=h)
    assert conf.status_code == 409
    assert db.scalar(select(DormBlock).where(DormBlock.code == "B12")).sex == "M"


def test_deleting_a_block_reports_dropped_proctor_assignments(dorm_env):
    from app.core.roles import ROLE_DORM_PROCTOR
    from app.modules.dorm.models import DormProctorBlock

    _app, db, client = dorm_env
    h = _officer(db)
    _import(client, h, BASIC)
    g1 = db.scalar(select(DormBlock).where(DormBlock.code == "G1"))
    p = make_user(db, ROLE_DORM_PROCTOR)
    db.add(DormProctorBlock(user_id=p.id, block_id=g1.id))
    db.commit()
    _b, conf = _import(client, h, [["B12", None, "M", 204, None, 6, None], ["B12", None, "M", 205, None, 6, None]],
                       allow_delete=True)
    assert conf.status_code == 200, conf.text
    assert conf.json()["counts"]["proctor_assignments_removed"] == 1
