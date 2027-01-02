"""Task 13: the whole dorm flow over HTTP, as admin and then as a created proctor."""

from __future__ import annotations

import io

from openpyxl import load_workbook

from app.core.roles import ROLE_ADMIN

from .conftest import INVENTORY_HEADER, STUDENT_HEADER, auth, make_user, upload


def _ok(resp, code=200):
    assert resp.status_code == code, resp.text
    return resp.json()


def test_full_dorm_flow(dorm_env):
    _app, db, client = dorm_env
    h = auth(make_user(db, ROLE_ADMIN))

    # 1. inventory: 2 male blocks, 1 female block, 6 beds per room
    inv = [[blk, f"Block {blk}", sex, room, None, 6, None]
           for blk, sex in (("M1", "M"), ("M2", "M"), ("F1", "F")) for room in ("1", "2")]
    prev = _ok(upload(client, "/dorm/inventory/import/preview", INVENTORY_HEADER, inv, h))
    assert prev["errors"] == [] and prev["counts"]["new"] == 6
    _ok(client.post(f"/dorm/inventory/import/{prev['batch_id']}/confirm", headers=h))
    blocks = {b["code"]: b for b in _ok(client.get("/dorm/blocks", headers=h))}
    assert [blocks[c]["beds_total"] for c in ("M1", "M2", "F1")] == [12, 12, 12]

    # 2. a proctor for male block 1
    created = _ok(client.post("/dorm/proctors", json={"username": "proctor.m1", "full_name": "Proctor M1",
                                                      "block_ids": [blocks["M1"]["id"]]}, headers=h), 201)

    # 3. a cycle and 20 students: 2 batches, 3 departments, both sexes
    cycle = _ok(client.post("/dorm/cycles", json={"name": "2019 E.C. Semester 1", "academic_year": "2019",
                                                  "semester": "1"}, headers=h), 201)
    cid = cycle["id"]
    spec = ([("M", 2016, "Software Engineering")] * 6 + [("M", 2016, "Computer Science")] * 4
            + [("M", 2017, "Electrical Engineering")] * 3 + [("F", 2016, "Software Engineering")] * 4
            + [("F", 2017, "Computer Science")] * 3)
    rows = [[1601000 + i, f"Student {i}", sex, float(batch), dept, None] for i, (sex, batch, dept) in enumerate(spec)]
    prev = _ok(upload(client, f"/dorm/cycles/{cid}/students/import/preview", STUDENT_HEADER, rows, h))
    assert prev["counts"]["valid_rows"] == 20 and prev["resets_allocation"] is False
    _ok(client.post(f"/dorm/cycles/{cid}/students/import/{prev['batch_id']}/confirm", headers=h))

    # 4. generate
    gen = _ok(client.post(f"/dorm/cycles/{cid}/generate", headers=h))
    assert gen["status"] == "generated" and gen["summary"]["placed"] == 20
    view = _ok(client.get(f"/dorm/cycles/{cid}/allocation", headers=h))
    batches_in = {b["code"]: {bt for r in b["rooms"] for bt in r["batches"]} for b in view["blocks"]}
    assert batches_in == {"M1": {"2016"}, "M2": {"2017"}, "F1": {"2016", "2017"}}, "2017 males start a fresh block"
    assert view["summary"]["violations"] == 0
    assert _ok(client.get(f"/dorm/cycles/{cid}/unplaced", headers=h)) == []

    # 5. move one student to a free bed in the same block
    m1 = next(b for b in view["blocks"] if b["code"] == "M1")
    taken = next(bed for r in m1["rooms"] for bed in r["beds"] if bed["student"])
    free = next(bed for r in m1["rooms"] for bed in r["beds"] if not bed["student"])
    moved = _ok(client.post(f"/dorm/cycles/{cid}/move", json={"cycle_student_id": taken["student"]["cycle_student_id"],
                                                              "bed_id": free["id"]}, headers=h))
    assert moved["summary"]["placed"] == 20

    # 6. approve and publish
    assert _ok(client.post(f"/dorm/cycles/{cid}/approve", headers=h))["status"] == "approved"
    assert _ok(client.post(f"/dorm/cycles/{cid}/publish", headers=h))["status"] == "published"

    # 7. the proctor logs in, sees exactly one block, verifies a bed
    login = _ok(client.post("/auth/login", json={"username": "proctor.m1", "password": created["temporary_password"]}))
    ph = {"Authorization": f"Bearer {login['access_token']}"}
    mine = _ok(client.get("/dorm/proctor/blocks", headers=ph))
    assert [b["code"] for b in mine["blocks"]] == ["M1"] and mine["cycle"]["id"] == cid
    detail = _ok(client.get(f"/dorm/proctor/blocks/{mine['blocks'][0]['id']}", headers=ph))
    bed = next(b for r in detail["rooms"] for b in r["beds"] if b["student"])
    assert _ok(client.post(f"/dorm/proctor/beds/{bed['id']}/verify", json={"result": "present"}, headers=ph))["status"] == "verified"
    progress = {p["code"]: p for p in _ok(client.get(f"/dorm/cycles/{cid}/verification-progress", headers=h))}
    assert progress["M1"]["verified"] == 1 and progress["M1"]["unchecked"] == 9

    # 8. the portal export has one row per placement
    resp = client.get(f"/dorm/cycles/{cid}/export/portal", headers=h)
    assert resp.status_code == 200
    sheet = list(load_workbook(io.BytesIO(resp.content)).active.iter_rows(values_only=True))
    assert len(sheet) - 1 == gen["summary"]["placed"] == 20
    assert client.get("/dorm/proctor/notice-board", headers=ph).content.startswith(b"%PDF")
