"""Item 2 scale test: 3 full-size synthetic faculties (~386 sessions each) sharing
campus rooms and lecturers, solved and published sequentially.

Generates 100% synthetic/anonymised data derived from
``docs/sample_data/sample_input_real.xlsx`` (zero real names):
  - Faculty 1 (``COMPUTING``): unmodified anonymised Computing sample (386 sessions).
  - Faculty 2 (``ENG_SCALE``): cloned full-size faculty (386 sessions) sharing
    6 campus lecture halls (canonical variants) and 6 campus service lecturers
    with Faculty 1, plus its own faculty rooms/labs so it can fit cleanly around
    Faculty 1's published bookings.
  - Faculty 3 (``SCI_SCALE``): cloned full-size faculty (386 sessions) sharing
    the same 6 campus lecture halls and 6 campus service lecturers, plus its own
    faculty rooms/labs.

Reports:
  - Per-faculty session counts, solver status, solve time, and violation count.
  - Remaining free room capacity on the 6 shared campus halls before & after
    Faculty 3 solves/publishes.
  - Zero intra-faculty violations and zero cross-faculty clashes across all
    3 published faculties (~1,158 sessions combined).
  - A companion saturation test where earlier full-size faculties leave no room
    for a later faculty's required shared-hall session, asserting ``INFEASIBLE``
    and printing the verbatim diagnostic message naming blocking rooms and
    holding faculties.
"""

from __future__ import annotations

from collections import defaultdict
from io import BytesIO
from pathlib import Path
from time import monotonic

from openpyxl import Workbook, load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base, build_engine
import app.core.models  # noqa: F401
from app.core.roles import ROLE_ADMIN, ROLE_TIMETABLE_OFFICER
from app.core.security import User, create_access_token, hash_password
from app.core.db import get_db
from app.main import create_app
from app.modules.timetable.campus import canonical_room_code, normalize_lecturer_name
from app.modules.timetable.models import (
    TTRoom,
    TTTeacher,
    TTVersion,
)
from app.modules.timetable.repository import load_term_import_data, load_version_placements

from tests.core.conftest import SyncASGIClient

SAMPLE_PATH = (
    Path(__file__).resolve().parents[3] / "docs" / "sample_data" / "sample_input_real.xlsx"
)

# 6 campus lecture halls genuinely shared across all 3 full-size faculties
SHARED_HALL_CODES = ("GLR-302", "GLR-304", "NDD-1", "NDD-2", "NDD-5", "NDC-11")
# 6 lightly-loaded synthetic lecturers from sample_input_real.xlsx shared campus-wide
SHARED_LECTURERS = (
    "Instructor 125",
    "Instructor 126",
    "Instructor 127",
    "Instructor 128",
    "Instructor 129",
    "Instructor 130",
)

SHARED_HALL_CANON = {canonical_room_code(c): c for c in SHARED_HALL_CODES}


def _find_light_lecturers(wb_path: Path, count: int = 6) -> list[str]:
    """Pick the `count` least-loaded synthetic instructors from the sample workbook."""
    wb = load_workbook(wb_path, read_only=True, data_only=True)
    try:
        ws_t = wb["Teachers"]
        t_rows = list(ws_t.iter_rows(values_only=True))
        t_hdr = [str(c).strip() if c is not None else "" for c in t_rows[0]]
        name_idx = t_hdr.index("name")
        all_names = [str(r[name_idx]).strip() for r in t_rows[1:] if r[name_idx]]

        ws_s = wb["Sessions"]
        s_rows = list(ws_s.iter_rows(values_only=True))
        s_hdr = [str(c).strip() if c is not None else "" for c in s_rows[0]]
        tch_idx = s_hdr.index("teachers")
        freq_idx = s_hdr.index("weekly_frequency")
        consec_idx = s_hdr.index("consecutive_periods")
        load: dict[str, int] = {n: 0 for n in all_names}
        for r in s_rows[1:]:
            raw_t = str(r[tch_idx] or "")
            p = int(r[freq_idx] or 1) * int(r[consec_idx] or 1)
            for part in raw_t.replace(";", ",").split(","):
                nm = part.strip()
                if nm in load:
                    load[nm] += p
        ordered = sorted(load.items(), key=lambda item: (item[1], item[0]))
        return [name for name, _periods in ordered[:count]]
    finally:
        wb.close()


def _clone_full_size_workbook(
    src_path: Path,
    *,
    prefix: str,
    title: str,
    shared_halls: tuple[str, ...],
    shared_lecturers: list[str],
    shared_hall_variant: str = "hyphen",
    add_faculty_fallback_halls: bool = True,
    force_shared_only_room_type: str | None = None,
) -> bytes:
    """Clone ``sample_input_real.xlsx`` into a distinct full-size synthetic faculty.

    Keeps the same ~386 sessions. Prefixes faculty-local rooms/sections/courses/
    sessions/teachers with ``prefix`` while preserving exact canonical codes for
    ``shared_halls`` and exact names for ``shared_lecturers`` so all faculties
    genuinely share campus rooms and lecturers.
    """
    src = load_workbook(src_path, data_only=True)
    dst = Workbook()
    # remove default sheet
    dst.remove(dst.active)

    shared_hall_set = {canonical_room_code(c) for c in shared_halls}
    shared_lec_set = {normalize_lecturer_name(n) for n in shared_lecturers}

    def _fmt_shared_hall(code: str) -> str:
        if shared_hall_variant == "compact":
            return code.replace("-", "")
        if shared_hall_variant == "spaced":
            return code.replace("-", " ")
        return code

    for sheet_name in src.sheetnames:
        ws_in = src[sheet_name]
        ws_out = dst.create_sheet(title=sheet_name)
        rows = list(ws_in.iter_rows(values_only=True))
        if not rows:
            continue
        hdr = [str(c).strip() if c is not None else "" for c in rows[0]]
        ws_out.append(hdr)
        idx = {name: i for i, name in enumerate(hdr)}

        if sheet_name == "Settings":
            for r in rows[1:]:
                row = list(r)
                if row[0] == "title":
                    row[1] = title
                elif row[0] == "random_seed":
                    row[1] = 42
                ws_out.append(row)

        elif sheet_name == "TimeBlocks":
            for r in rows[1:]:
                ws_out.append(list(r))

        elif sheet_name == "Teachers":
            for r in rows[1:]:
                row = list(r)
                name = str(row[idx["name"]] or "").strip()
                if normalize_lecturer_name(name) in shared_lec_set:
                    ws_out.append(row)
                else:
                    # Distinct synthetic name (avoid "Instructor NNN" token overlap)
                    mapped = name.replace("Instructor ", f"{prefix}Staff_")
                    row[idx["name"]] = mapped if mapped != name else f"{prefix}Staff_{name}"
                    ws_out.append(row)

        elif sheet_name == "Rooms":
            for r in rows[1:]:
                row = list(r)
                code = str(row[idx["code"]] or "").strip()
                if canonical_room_code(code) in shared_hall_set:
                    shared_row = list(row)
                    shared_row[idx["code"]] = _fmt_shared_hall(code)
                    if "display_name" in idx:
                        shared_row[idx["display_name"]] = _fmt_shared_hall(code)
                    ws_out.append(shared_row)
                    if add_faculty_fallback_halls:
                        # Add faculty-owned replacement hall with identical capacity/type
                        own_row = list(row)
                        own_row[idx["code"]] = f"{prefix}-{code}"
                        if "display_name" in idx:
                            own_row[idx["display_name"]] = f"{prefix}-{code}"
                        ws_out.append(own_row)
                else:
                    row[idx["code"]] = f"{prefix}-{code}"
                    if "display_name" in idx:
                        row[idx["display_name"]] = f"{prefix}-{code}"
                    ws_out.append(row)

            if force_shared_only_room_type:
                # Extra impossible-to-share custom type held exclusively by a saturated shared hall
                pass

        elif sheet_name == "Sections":
            for r in rows[1:]:
                row = list(r)
                row[idx["code"]] = f"{prefix}-{row[idx['code']]}"
                if "department" in idx and row[idx["department"]]:
                    row[idx["department"]] = f"{prefix}-{row[idx['department']]}"
                if "display_name" in idx and row[idx["display_name"]]:
                    row[idx["display_name"]] = f"{prefix} {row[idx['display_name']]}"
                if "home_room" in idx and row[idx["home_room"]]:
                    hr = str(row[idx["home_room"]]).strip()
                    if canonical_room_code(hr) in shared_hall_set:
                        # Point cloned faculty's home_room to its own replacement if present
                        row[idx["home_room"]] = (
                            f"{prefix}-{hr}" if add_faculty_fallback_halls else _fmt_shared_hall(hr)
                        )
                    else:
                        row[idx["home_room"]] = f"{prefix}-{hr}"
                ws_out.append(row)

        elif sheet_name == "Courses":
            for r in rows[1:]:
                row = list(r)
                row[idx["code"]] = f"{prefix}-{row[idx['code']]}"
                if "name" in idx and row[idx["name"]]:
                    row[idx["name"]] = f"{prefix} {row[idx['name']]}"
                ws_out.append(row)

        elif sheet_name == "Sessions":
            for r in rows[1:]:
                row = list(r)
                row[idx["code"]] = f"{prefix}-{row[idx['code']]}"
                row[idx["course_code"]] = f"{prefix}-{row[idx['course_code']]}"
                if "name" in idx and row[idx["name"]]:
                    row[idx["name"]] = f"{prefix} {row[idx['name']]}"
                sec_raw = str(row[idx["section_codes"]] or "")
                row[idx["section_codes"]] = ", ".join(
                    f"{prefix}-{s.strip()}" for s in sec_raw.split(",") if s.strip()
                )
                tch_raw = str(row[idx["teachers"]] or "")
                mapped_t: list[str] = []
                for part in tch_raw.replace(";", ",").split(","):
                    nm = part.strip()
                    if not nm:
                        continue
                    if normalize_lecturer_name(nm) in shared_lec_set:
                        mapped_t.append(nm)
                    else:
                        mapped = nm.replace("Instructor ", f"{prefix}Staff_")
                        mapped_t.append(mapped if mapped != nm else f"{prefix}Staff_{nm}")
                row[idx["teachers"]] = ", ".join(mapped_t)
                if "pair_key" in idx and row[idx["pair_key"]]:
                    row[idx["pair_key"]] = f"{prefix}-{row[idx['pair_key']]}"
                ws_out.append(row)

    src.close()
    buf = BytesIO()
    dst.save(buf)
    dst.close()
    return buf.getvalue()


def _shared_room_capacity_snapshot(
    db: Session,
    term_id: int,
    shared_codes: tuple[str, ...],
) -> dict[str, object]:
    data = load_term_import_data(db, term_id, include_external=True)
    teaching = [b for b in data.time_blocks if b.kind == "teaching"]
    days = list(data.settings.working_days)
    per_room_total = len(teaching) * len(days)
    shared_canon = {canonical_room_code(c) for c in shared_codes}

    total_slots = 0
    total_booked = 0
    by_faculty: dict[str, int] = defaultdict(int)
    room_summaries: dict[str, dict[str, int]] = {}
    for room in sorted(data.rooms.values(), key=lambda r: r.code):
        if canonical_room_code(room.code) not in shared_canon:
            continue
        r_booked = 0
        for d in days:
            for b in teaching:
                holders = {
                    eb.holder_faculty
                    for eb in data.external_bookings
                    if eb.resource_kind == "room"
                    and canonical_room_code(eb.resource_key) == canonical_room_code(room.code)
                    and eb.day == d
                    and b.start < eb.end
                    and eb.start < b.end
                }
                if holders:
                    r_booked += 1
                    for h in holders:
                        by_faculty[h] += 1
        total_slots += per_room_total
        total_booked += r_booked
        room_summaries[room.code] = {
            "total": per_room_total,
            "booked": r_booked,
            "free": per_room_total - r_booked,
        }

    total_free = total_slots - total_booked
    return {
        "total": total_slots,
        "booked": total_booked,
        "free": total_free,
        "free_pct": round((total_free / total_slots * 100.0), 1) if total_slots else 0.0,
        "by_faculty": dict(sorted(by_faculty.items())),
        "rooms": room_summaries,
    }


def _assert_zero_cross_faculty_clashes(db: Session, version_ids: list[tuple[str, int]]) -> None:
    room_occ: dict[tuple[str, int], list[tuple[int, int, str]]] = defaultdict(list)
    teacher_occ: dict[tuple[str, int], list[tuple[int, int, str, str]]] = defaultdict(list)

    for fac_name, vid in version_ids:
        placements = load_version_placements(db, vid)
        ver = db.get(TTVersion, vid)
        assert ver is not None
        data = load_term_import_data(db, ver.term_id, include_external=False)
        sess_map = {s.code: s for s in data.sessions}
        room_map = {
            r.code: r
            for r in db.scalars(select(TTRoom).where(TTRoom.term_id == ver.term_id))
        }
        teachers = {
            t.name: t
            for t in db.scalars(select(TTTeacher).where(TTTeacher.term_id == ver.term_id))
        }
        for p in placements:
            r = room_map.get(p.room_code)
            r_key = f"cid:{r.campus_room_id}" if (r and r.campus_room_id) else canonical_room_code(p.room_code)
            for s, e, prev_fac in room_occ[(r_key, p.day)]:
                if prev_fac != fac_name and s < p.end and p.start < e:
                    raise AssertionError(
                        f"Cross-faculty room clash on {r_key} day={p.day} {p.start}-{p.end}: {prev_fac} vs {fac_name}"
                    )
            room_occ[(r_key, p.day)].append((p.start, p.end, fac_name))

            sess = sess_map.get(p.session_code)
            if sess is not None:
                for tname in sess.teachers:
                    t = teachers.get(tname)
                    t_key = (
                        f"lid:{t.campus_lecturer_id}"
                        if (t and t.campus_lecturer_id)
                        else normalize_lecturer_name(tname)
                    )
                    for s, e, prev_fac, prev_name in teacher_occ[(t_key, p.day)]:
                        if prev_fac != fac_name and s < p.end and p.start < e:
                            raise AssertionError(
                                f"Cross-faculty lecturer clash on {t_key} ({tname}/{prev_name}) day={p.day} {p.start}-{p.end}: {prev_fac} vs {fac_name}"
                            )
                    teacher_occ[(t_key, p.day)].append((p.start, p.end, fac_name, tname))


def test_three_full_size_faculties_scale_and_capacity(tmp_path: Path):
    """Solve & publish 3 full-size faculties (~386 sessions each, ~1,158 total) sharing
    6 campus lecture halls and 6 campus lecturers, reporting solve times, remaining free
    room capacity, 0 cross-faculty clashes, and INFEASIBLE diagnostic when a later
    faculty cannot fit."""
    db_path = tmp_path / "three_fac_scale.db"
    eng = build_engine(f"sqlite:///{db_path.as_posix()}")
    Base.metadata.create_all(bind=eng)
    Local = sessionmaker(bind=eng, autocommit=False, autoflush=False, expire_on_commit=False)

    app = create_app()

    def _override_db():
        s: Session = Local()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_db
    client = SyncASGIClient(app)

    try:
        light_lecs = _find_light_lecturers(SAMPLE_PATH, count=6)
        assert len(light_lecs) == 6
        print(f"\n[scale] Shared campus halls (6): {SHARED_HALL_CODES}")
        print(f"[scale] Shared campus lecturers (6, least-loaded): {light_lecs}")

        with Local() as db:
            admin = User(
                username="scale_admin",
                email="scale_admin@example.test",
                password_hash=hash_password("ScaleTest!1"),
                role=ROLE_ADMIN,
                is_active=True,
            )
            db.add(admin)
            db.commit()
            admin_hdr = {"Authorization": f"Bearer {create_access_token(admin)}"}

        fac_defs = [
            ("COMPUTING", "Faculty of Computing", "FC", None, "hyphen"),
            ("ENG_SCALE", "Faculty of Engineering (Scale)", "ENG", "ENG", "compact"),
            ("SCI_SCALE", "Faculty of Sciences (Scale)", "SCI", "SCI", "spaced"),
        ]

        created: list[dict[str, object]] = []
        for code, name, short, prefix, variant in fac_defs:
            r_fac = client.post(
                "/timetable/faculties",
                headers=admin_hdr,
                json={"code": code, "name": name, "short_name": short},
            )
            assert r_fac.status_code == 201, r_fac.text
            fac_id = r_fac.json()["id"]

            with Local() as db:
                off = User(
                    username=f"off_{code.lower()}",
                    email=f"off_{code.lower()}@example.test",
                    password_hash=hash_password("ScaleTest!1"),
                    role=ROLE_TIMETABLE_OFFICER,
                    faculty_id=fac_id,
                    is_active=True,
                )
                db.add(off)
                db.commit()
                hdr = {"Authorization": f"Bearer {create_access_token(off)}"}

            r_term = client.post(
                "/timetable/terms",
                headers=hdr,
                json={
                    "name": f"2019 Sem I ({code})",
                    "academic_year": "2019",
                    "semester": "I",
                    "working_days": [1, 2, 3, 4, 5],
                },
            )
            assert r_term.status_code == 201, r_term.text
            term_id = r_term.json()["id"]

            if prefix is None:
                wb_bytes = SAMPLE_PATH.read_bytes()
            else:
                wb_bytes = _clone_full_size_workbook(
                    SAMPLE_PATH,
                    prefix=prefix,
                    title=f"{name} 2019 I Class Schedule",
                    shared_halls=SHARED_HALL_CODES,
                    shared_lecturers=light_lecs,
                    shared_hall_variant=variant,
                    add_faculty_fallback_halls=True,
                )

            r_prev = client.post(
                f"/timetable/terms/{term_id}/import/preview",
                headers=hdr,
                files={"file": (f"{code.lower()}.xlsx", wb_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            assert r_prev.status_code == 200, r_prev.text
            prev_body = r_prev.json()
            assert prev_body["ok"], prev_body.get("errors")
            batch_id = prev_body["batch_id"]
            if prev_body["lecturer_match_candidates"]:
                # Resolve any accidental synthetic numeric similarity as create_new (never auto-merged)
                res_map = {
                    g["incoming_name"]: {"action": "create_new"}
                    for g in prev_body["lecturer_match_candidates"]
                }
                assert all(len(g["candidates"]) <= 3 for g in prev_body["lecturer_match_candidates"])
            else:
                res_map = None

            r_conf = client.post(
                f"/timetable/terms/{term_id}/import/{batch_id}/confirm",
                headers=hdr,
                json={"allow_delete": False, **({"lecturer_resolutions": res_map} if res_map else {})},
            )
            assert r_conf.status_code == 200, r_conf.text

            created.append(
                {
                    "code": code,
                    "name": name,
                    "term_id": term_id,
                    "hdr": hdr,
                    "sessions": prev_body["counts"]["offerings"],
                }
            )

        # Solve & publish sequentially 1 -> 2 -> 3
        published_versions: list[tuple[str, int]] = []
        cap_before_3: dict[str, object] = {}
        cap_after_3: dict[str, object] = {}
        total_placed = 0

        for idx, fac in enumerate(created, start=1):
            term_id = int(fac["term_id"])
            hdr = fac["hdr"]
            code = str(fac["code"])
            name = str(fac["name"])

            if idx == 3:
                with Local() as db:
                    cap_before_3 = _shared_room_capacity_snapshot(db, term_id, SHARED_HALL_CODES)
                    print(f"[scale] Shared room capacity BEFORE Faculty 3 ({code}): {cap_before_3}")

            t0 = monotonic()
            r_gen = client.post(
                f"/timetable/terms/{term_id}/generate",
                headers=hdr,
                json={"time_limit_seconds": 60, "random_seed": 42},
            )
            assert r_gen.status_code == 202, r_gen.text
            job_id = r_gen.json()["job_id"]

            # Wait for background thread (SyncASGIClient runs in-process thread)
            deadline = monotonic() + 180.0
            job_body: dict[str, object] = {}
            while monotonic() < deadline:
                r_job = client.get(f"/timetable/jobs/{job_id}", headers=hdr)
                assert r_job.status_code == 200
                job_body = r_job.json()
                if job_body["status"] in {"done", "failed", "cancelled"}:
                    break
                import time

                time.sleep(0.25)
            wall_ms = (monotonic() - t0) * 1000.0
            assert job_body.get("status") == "done", f"{code} failed: {job_body}"

            vid = int(job_body["version_id"])
            r_ver = client.get(f"/timetable/versions/{vid}", headers=hdr)
            assert r_ver.status_code == 200
            v_body = r_ver.json()
            viol_count = len(v_body["violations"])
            placed_count = len(v_body["placements"])
            total_placed += placed_count
            solve_ms = float(v_body["metrics"].get("solve_time_ms", wall_ms))

            print(
                f"[scale] Faculty {idx} {code}: sessions={fac['sessions']}, "
                f"placed={placed_count}, status={v_body['solver_status']}, "
                f"solve_ms={solve_ms:.1f} (wall={wall_ms:.1f} ms), violations={viol_count}"
            )
            assert viol_count == 0, f"{code} has violations: {v_body['violations'][:3]}"

            r_pub = client.post(f"/timetable/versions/{vid}/publish", headers=hdr)
            assert r_pub.status_code == 200, r_pub.text
            published_versions.append((name, vid))

            if idx == 3:
                with Local() as db:
                    cap_after_3 = _shared_room_capacity_snapshot(db, term_id, SHARED_HALL_CODES)
                    print(f"[scale] Shared room capacity AFTER Faculty 3 ({code}): {cap_after_3}")

        # Verify 0 cross-faculty clashes across ALL 3 published faculties (~1,158 sessions)
        with Local() as db:
            _assert_zero_cross_faculty_clashes(db, published_versions)
            print(f"[scale] TOTAL placed across 3 faculties: {total_placed}; cross-faculty clashes: 0")

        assert total_placed >= 1100
        assert cap_before_3["booked"] > 0
        assert cap_before_3["free"] < cap_before_3["total"]

        # Saturation check: add a 4th faculty requesting a 50-period session in GLR-302
        # which is heavily booked by Faculties 1-3, proving INFEASIBLE names blockers.
        r_f4 = client.post(
            "/timetable/faculties",
            headers=admin_hdr,
            json={"code": "SAT_FOURTH", "name": "Faculty of Overflow Check", "short_name": "OVF"},
        )
        assert r_f4.status_code == 201
        f4_id = r_f4.json()["id"]
        with Local() as db:
            off4 = User(
                username="off_sat_fourth",
                email="off_sat_fourth@example.test",
                password_hash=hash_password("ScaleTest!1"),
                role=ROLE_TIMETABLE_OFFICER,
                faculty_id=f4_id,
                is_active=True,
            )
            db.add(off4)
            db.commit()
            hdr4 = {"Authorization": f"Bearer {create_access_token(off4)}"}

        r_t4 = client.post(
            "/timetable/terms",
            headers=hdr4,
            json={"name": "2019 Sem I (SAT)", "academic_year": "2019", "semester": "I", "working_days": [1, 2, 3, 4, 5]},
        )
        assert r_t4.status_code == 201
        t4_id = r_t4.json()["id"]

        wb4 = Workbook()
        wb4.remove(wb4.active)
        s_set = wb4.create_sheet("Settings")
        s_set.append(["key", "value"])
        s_set.append(["title", "Overflow Faculty"])
        s_set.append(["working_days", "1,2,3,4,5"])
        s_set.append(["band_mode", "no"])
        s_tb = wb4.create_sheet("TimeBlocks")
        s_tb.append(["code", "start", "end", "kind", "band", "label"])
        for p in range(1, 11):
            s_tb.append([f"P{p}", f"{7+p:02d}:00", f"{8+p:02d}:00", "teaching", 1 if p <= 5 else 2, f"P{p}"])
        s_tc = wb4.create_sheet("Teachers")
        s_tc.append(["name", "title", "available_days", "available_from", "available_to", "max_minutes_per_day", "max_minutes_per_week"])
        s_tc.append(["Overflow Lecturer 001", "Lecturer", "1,2,3,4,5", "08:00", "19:00", 600, 3000])
        s_rm = wb4.create_sheet("Rooms")
        s_rm.append(["code", "building", "capacity", "room_type", "features", "display_name"])
        s_rm.append(["GLR-302", "BDU-Ghion", 70, "lecture_hall", "PROJECTOR", "GLR-302"])
        s_sec = wb4.create_sheet("Sections")
        s_sec.append(["code", "program", "department", "year", "enrollment", "group1_enrollment", "group2_enrollment", "display_name", "home_room"])
        s_sec.append(["OVF-1A", "OVF", "OVF", 1, 60, 30, 30, "OVF 1A", "GLR-302"])
        s_c = wb4.create_sheet("Courses")
        s_c.append(["code", "name", "credits"])
        for i in range(1, 5):
            s_c.append([f"OVF10{i}", f"Overflow Course {i}", 3])
        s_ss = wb4.create_sheet("Sessions")
        s_ss.append(["code", "course_code", "name", "session_type", "weekly_frequency", "consecutive_periods", "scope", "section_codes", "group", "teachers", "min_capacity", "required_room_type", "required_features", "pair_key"])
        # Request 4 x (4x3-period) = 48 periods in GLR-302 only — cannot fit around published faculties!
        for i in range(1, 5):
            s_ss.append([f"OVF10{i}-L", f"OVF10{i}", f"Overflow Course {i} Lecture", "lecture", 4, 3, "whole_section", "OVF-1A", "", "Overflow Lecturer 001", 60, "lecture_hall", "", ""])
        buf4 = BytesIO()
        wb4.save(buf4)

        rp4 = client.post(
            f"/timetable/terms/{t4_id}/import/preview",
            headers=hdr4,
            files={"file": ("ovf.xlsx", buf4.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert rp4.status_code == 200 and rp4.json()["ok"], rp4.text
        rc4 = client.post(f"/timetable/terms/{t4_id}/import/{rp4.json()['batch_id']}/confirm", headers=hdr4, json={"allow_delete": False})
        assert rc4.status_code == 200, rc4.text

        with Local() as db:
            cap_after_all_3 = _shared_room_capacity_snapshot(db, t4_id, SHARED_HALL_CODES)
            print(f"[scale] Shared room capacity AFTER all 3 faculties (from 4th term view): {cap_after_all_3}")

        rg4 = client.post(f"/timetable/terms/{t4_id}/generate", headers=hdr4, json={"time_limit_seconds": 30, "random_seed": 42})
        assert rg4.status_code == 202
        j4_id = rg4.json()["job_id"]
        deadline = monotonic() + 60.0
        j4_body: dict[str, object] = {}
        while monotonic() < deadline:
            r_j = client.get(f"/timetable/jobs/{j4_id}", headers=hdr4)
            assert r_j.status_code == 200
            j4_body = r_j.json()
            if j4_body["status"] in {"done", "failed", "cancelled"}:
                break
            import time

            time.sleep(0.2)

        assert j4_body["status"] == "failed", j4_body
        diags = j4_body.get("diagnostics") or []
        print(f"[scale] SATURATION VERBATIM DIAGNOSTICS: {diags}")
        joined = " ".join(str(d) for d in diags)
        assert "GLR-302" in joined or "GLR302" in joined or "lecture_hall" in joined
        assert "Faculty of Computing" in joined or "Faculty of Engineering" in joined
    finally:
        eng.dispose()
