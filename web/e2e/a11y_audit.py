"""Automated axe-core accessibility audit across all 7 major BDU ICMS pages (Light Mode).

Starts an ephemeral FastAPI backend (seeded SQLite with template workbook + generated &
published class version) and Vite preview server, injects axe-core into headless Chromium,
audits:
  1. /                         (Public Landing)
  2. /login                    (Staff Login)
  3. /staff/timetable/terms    (Terms & Imports)
  4. /staff/timetable/generate (Generate & Versions)
  5. /staff/timetable/versions/1 (Timetable Viewer & Manual Adjust)
  6. /staff/timetable/exams    (Exam Schedule Structured Form)
  7. /timetable                (Public Published Timetable)

Fails with exit code 1 if any 'critical' or 'serious' axe violation is found.

Run from repo root:
    python web/e2e/a11y_audit.py
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
WEB_DIR = REPO_ROOT / "web"
AXE_JS = WEB_DIR / "node_modules" / "axe-core" / "axe.min.js"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_port(port: int, timeout_s: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.25)
    raise RuntimeError(f"Server on 127.0.0.1:{port} did not open within {timeout_s}s")


def _seed_published_template(db_url: str) -> None:
    """Seed one term, import blank template, generate class schedule, and publish it."""
    sys.path.insert(0, str(BACKEND_DIR))
    os.environ["DATABASE_URL"] = db_url
    from io import BytesIO
    from app.core.db import SessionLocal
    from app.core.faculties import get_or_create_default_faculty
    from app.modules.timetable.importer import read_workbook
    from app.modules.timetable.importers import upsert_import_data_into_term
    from app.modules.timetable.models import (
        TTExam,
        TTExamInvigilator,
        TTExamSlot,
        TTSection,
        TTTerm,
    )
    from app.modules.timetable.repository import (
        load_term_exam_data,
        load_term_import_data,
        publish_version,
        save_exam_version,
        save_solver_version,
        serialize_exam_import_data,
    )
    from app.modules.timetable.engine.exam import solve_exams, validate_exams
    from app.modules.timetable.engine.solver import SolveOptions, solve
    from app.modules.timetable.engine.validator import validate
    from app.modules.timetable.engine.versions import version_metrics
    from app.modules.timetable.template import template_bytes

    db = SessionLocal()
    try:
        faculty = get_or_create_default_faculty(db)
        term = TTTerm(
            name="BDU A11y Term",
            academic_year="2019 EC",
            semester="Semester I",
            faculty_id=faculty.id,
        )
        db.add(term)
        db.commit()
        db.refresh(term)
        parsed = read_workbook(BytesIO(template_bytes()))
        assert parsed.ok and parsed.data is not None
        upsert_import_data_into_term(db, term, parsed.data)
        db.commit()
        data = load_term_import_data(db, term.id)
        result = solve(data, SolveOptions(time_limit_seconds=10, random_seed=42))
        report = validate(data, result.placements)
        ver, _ = save_solver_version(
            db,
            term.id,
            result,
            report,
            seed=42,
            metrics=version_metrics(data, result.placements),
        )
        publish_version(db, ver.id)
        # Also create an editable draft v2 so interactive Move-to modal & mid-drag states can be audited
        save_solver_version(
            db,
            term.id,
            result,
            report,
            seed=43,
            metrics=version_metrics(data, result.placements),
        )
        # Seed a small exam setup + draft exam version (v3) for exam viewer & setup audits
        from sqlalchemy import select

        term.default_settings = {**(term.default_settings or {}), "exam_days": ["Day 1", "Day 2", "Day 3"]}
        s_am = TTExamSlot(term_id=term.id, code="AM", label="Morning (2:30-5:30 EC)", sort_order=0)
        s_pm = TTExamSlot(term_id=term.id, code="PM", label="Afternoon (8:00-11:00 EC)", sort_order=1)
        inv = TTExamInvigilator(term_id=term.id, name="Invigilator 1", available_days=[])
        db.add_all([s_am, s_pm, inv])
        db.flush()
        sec_se = db.scalar(select(TTSection).where(TTSection.term_id == term.id, TTSection.code == "SE-3A"))
        sec_cs = db.scalar(select(TTSection).where(TTSection.term_id == term.id, TTSection.code == "CS-3A"))
        if sec_se and sec_cs:
            ex1 = TTExam(
                term_id=term.id,
                code="EX-SE301",
                course_code="SE301",
                course_name="Database Systems",
                common_group="CMN-DB",
                min_capacity=40,
            )
            ex1.sections = [sec_se]
            ex1.invigilators = [inv]
            ex2 = TTExam(
                term_id=term.id,
                code="EX-SE302",
                course_code="SE302",
                course_name="Operating Systems",
                common_group="",
                min_capacity=30,
            )
            ex2.sections = [sec_cs]
            db.add_all([ex1, ex2])
            db.flush()
            ex_data = load_term_exam_data(db, term.id)
            ex_res = solve_exams(ex_data, time_limit_seconds=5, random_seed=1)
            ex_rep = validate_exams(ex_data, ex_res.placements)
            ex_ver, _ = save_exam_version(
                db,
                term.id,
                ex_res,
                ex_rep,
                exam_snapshot=serialize_exam_import_data(ex_data),
            )
            publish_version(db, ex_ver.id)
        db.commit()
    finally:
        db.close()


def _run_axe(page, name: str) -> dict:
    page.add_script_tag(path=str(AXE_JS))
    res = page.evaluate("async () => await window.axe.run(document, { resultTypes: ['violations', 'passes'] })")
    counts = {"critical": 0, "serious": 0, "moderate": 0, "minor": 0}
    details = []
    for v in res["violations"]:
        imp = v.get("impact") or "minor"
        counts[imp] = counts.get(imp, 0) + 1
        details.append(
            {
                "id": v["id"],
                "impact": imp,
                "help": v["help"],
                "nodes": [n.get("target") for n in v.get("nodes", [])[:4]],
            }
        )
    return {
        "page": name,
        "passes": len(res.get("passes", [])),
        "violations_total": len(res["violations"]),
        "counts": counts,
        "details": details,
    }


def main() -> None:
    assert AXE_JS.exists(), f"axe-core not found at {AXE_JS}"
    py = sys.executable
    api_port = _free_port()
    web_port = _free_port()
    api_url = f"http://127.0.0.1:{api_port}"
    web_url = f"http://127.0.0.1:{web_port}"

    with tempfile.TemporaryDirectory(prefix="icms_a11y_", ignore_cleanup_errors=True) as tmp:
        db_path = Path(tmp) / "icms_a11y.db"
        db_url = "sqlite:///" + str(db_path).replace("\\", "/")
        backend_env = {
            **os.environ,
            "DATABASE_URL": db_url,
            "CORS_ORIGINS": f"{web_url},http://localhost:{web_port}",
            "SEED_PASSWORD_TIMETABLE_OFFICER": "OfficerPass!123",
        }
        subprocess.run([py, "-m", "alembic", "upgrade", "head"], cwd=BACKEND_DIR, env=backend_env, check=True)
        subprocess.run([py, "-m", "app.core.seed"], cwd=BACKEND_DIR, env=backend_env, check=True)
        _seed_published_template(db_url)

        web_env = {**os.environ, "VITE_API_URL": api_url}
        npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
        subprocess.run([npm_cmd, "run", "build"], cwd=WEB_DIR, env=web_env, check=True)

        api_log = open(Path(tmp) / "api.log", "wb")
        web_log = open(Path(tmp) / "web.log", "wb")
        api_proc = subprocess.Popen(
            [py, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
            cwd=BACKEND_DIR,
            env=backend_env,
            stdout=api_log,
            stderr=subprocess.STDOUT,
        )
        web_proc = subprocess.Popen(
            [npm_cmd, "run", "preview", "--", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"],
            cwd=WEB_DIR,
            env=web_env,
            stdout=web_log,
            stderr=subprocess.STDOUT,
        )

        try:
            _wait_for_port(api_port, 30)
            _wait_for_port(web_port, 30)

            reports = []
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                page = ctx.new_page()

                # 1. Public Landing
                page.goto(f"{web_url}/", wait_until="domcontentloaded")
                page.get_by_role("heading", level=1).wait_for(timeout=10_000)
                reports.append(_run_axe(page, "/ (Landing)"))

                # 2. Public Timetable
                page.goto(f"{web_url}/timetable", wait_until="domcontentloaded")
                page.get_by_test_id("public-timetable-card").wait_for(timeout=10_000)
                reports.append(_run_axe(page, "/timetable (Public)"))

                # 2b. Public Exam Schedule (Desktop)
                page.goto(f"{web_url}/exams", wait_until="domcontentloaded")
                page.get_by_test_id("public-exam-card").wait_for(timeout=10_000)
                reports.append(_run_axe(page, "/exams (Public Desktop)"))

                # 2c. Public Exam Schedule (Phone width 390px)
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(150)
                reports.append(_run_axe(page, "/exams (Public Phone)"))
                page.set_viewport_size({"width": 1280, "height": 800})

                # 3. Login
                page.goto(f"{web_url}/login", wait_until="domcontentloaded")
                page.get_by_label("Username").wait_for(timeout=10_000)
                reports.append(_run_axe(page, "/login (Staff Login)"))

                # Sign in for staff pages
                page.get_by_label("Username").fill("timetable_officer")
                page.get_by_label("Password").fill("OfficerPass!123")
                page.get_by_role("button", name="Sign in").click()
                page.get_by_role("heading", name="Terms & Workbook Imports").wait_for(timeout=10_000)

                # 3b. First-login Spotlight Tour (Light Desktop + Phone)
                page.get_by_test_id("spotlight-tour").wait_for(timeout=5_000)
                page.wait_for_timeout(200)
                reports.append(_run_axe(page, "/staff/timetable/terms (Spotlight Tour Desktop)"))
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(200)
                reports.append(_run_axe(page, "/staff/timetable/terms (Spotlight Tour Phone)"))
                page.keyboard.press("Escape")
                page.get_by_test_id("spotlight-tour").wait_for(state="detached", timeout=5_000)
                reports.append(_run_axe(page, "/staff/timetable/terms (Phone Collapsed Menu)"))
                page.get_by_test_id("mobile-menu-btn").click()
                page.wait_for_timeout(150)
                reports.append(_run_axe(page, "/staff/timetable/terms (Phone Open Menu Drawer)"))
                page.keyboard.press("Escape")
                page.set_viewport_size({"width": 1280, "height": 800})
                page.wait_for_timeout(150)

                # 4. Terms & Imports
                reports.append(_run_axe(page, "/staff/timetable/terms"))

                # 5. Generate & Versions
                page.goto(f"{web_url}/staff/timetable/generate", wait_until="domcontentloaded")
                page.get_by_text("v1").first.wait_for(timeout=10_000)
                reports.append(_run_axe(page, "/staff/timetable/generate"))

                # 6. Timetable Viewer (Published v1)
                page.goto(f"{web_url}/staff/timetable/versions/1", wait_until="domcontentloaded")
                page.get_by_test_id("violation-panel").wait_for(timeout=10_000)
                page.locator("table.bdu-grid").wait_for(timeout=10_000)
                reports.append(_run_axe(page, "/staff/timetable/versions/1 (Published)"))

                # 6b. Timetable Viewer (Draft v2: Move-to Picker Open + Mid-Drag Light + Mid-Drag Dark)
                page.goto(f"{web_url}/staff/timetable/versions/2", wait_until="domcontentloaded")
                page.locator("#section-picker").wait_for(timeout=10_000)
                page.locator("#section-picker").select_option("SE-3A")
                page.locator("table.bdu-grid").wait_for(timeout=10_000)
                first_move_btn = page.locator("button.cell-move-btn").first
                first_move_btn.wait_for(timeout=10_000)
                first_move_btn.click()
                page.get_by_test_id("move-picker-modal").wait_for(timeout=10_000)
                page.wait_for_timeout(300)
                reports.append(_run_axe(page, "/staff/timetable/versions/2 (Move-to Picker Open)"))
                page.keyboard.press("Escape")
                page.get_by_test_id("move-picker-modal").wait_for(state="detached", timeout=5_000)

                # Start real drag on first draggable course card and hold mid-drag over an empty slot
                drag_el = page.locator(".cell-entry-draggable .cell-course").first
                box = drag_el.bounding_box()
                assert box is not None
                page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                page.mouse.down()
                page.mouse.move(box["x"] + box["width"] / 2 + 25, box["y"] + box["height"] / 2, steps=5)
                page.get_by_test_id("drag-inspector").wait_for(timeout=10_000)
                page.wait_for_timeout(350)
                reports.append(_run_axe(page, "/staff/timetable/versions/2 (Mid-Drag Light)"))
                page.mouse.up()
                page.wait_for_timeout(200)

                # Toggle Dark theme and audit Mid-Drag Dark too
                page.get_by_role("button", name="Dark").click()
                page.wait_for_timeout(150)
                box2 = drag_el.bounding_box()
                assert box2 is not None
                page.mouse.move(box2["x"] + box2["width"] / 2, box2["y"] + box2["height"] / 2)
                page.mouse.down()
                page.mouse.move(box2["x"] + box2["width"] / 2 + 25, box2["y"] + box2["height"] / 2, steps=5)
                page.get_by_test_id("drag-inspector").wait_for(timeout=10_000)
                page.wait_for_timeout(350)
                reports.append(_run_axe(page, "/staff/timetable/versions/2 (Mid-Drag Dark)"))
                page.mouse.up()
                page.get_by_role("button", name="Light").click()

                # 7. Exam Schedule (4-tab redesign: Schedule & Versions, Exams, Days/Slots/Halls, Import & Validate)
                page.goto(f"{web_url}/staff/timetable/exams", wait_until="domcontentloaded")
                page.get_by_role("heading", name="Exam Schedule", exact=True).wait_for(timeout=10_000)
                page.wait_for_timeout(300)
                reports.append(_run_axe(page, "/staff/timetable/exams (Schedule & Versions)"))

                # 7a. Exam Schedule - Exams tab (+ Edit modal)
                page.get_by_role("tab", name="Exams (").click()
                page.get_by_role("heading", name="Exams (").wait_for(timeout=10_000)
                page.wait_for_timeout(200)
                reports.append(_run_axe(page, "/staff/timetable/exams (Exams Tab)"))
                edit_btn = page.locator("button[aria-label^='Edit exam ']").first
                if edit_btn.count() > 0:
                    edit_btn.click()
                    page.get_by_test_id("exam-edit-modal").wait_for(timeout=10_000)
                    page.wait_for_timeout(200)
                    reports.append(_run_axe(page, "/staff/timetable/exams (Exam Edit Modal)"))
                    page.keyboard.press("Escape")
                    page.get_by_test_id("exam-edit-modal").wait_for(state="detached", timeout=5_000)

                # 7b. Exam Schedule - Days, Slots & Halls tab
                page.get_by_role("tab", name="Days, Slots & Halls").click()
                page.get_by_role("heading", name="Exam Days & Daily Shifts").wait_for(timeout=10_000)
                page.get_by_test_id("exam-halls-panel").wait_for(timeout=10_000)
                page.wait_for_timeout(200)
                reports.append(_run_axe(page, "/staff/timetable/exams (Days, Slots & Halls)"))

                # 7c. Exam Schedule - Import & Validate tab (Derive + Validate BDU Sheet)
                page.get_by_role("tab", name="Import & Validate").click()
                page.get_by_test_id("exam-import-tools").wait_for(timeout=10_000)
                page.get_by_role("tab", name="Validate BDU Sheet").click()
                page.get_by_test_id("exam-validate-sheet-panel").wait_for(timeout=10_000)
                reports.append(_run_axe(page, "/staff/timetable/exams (Validate BDU Sheet)"))

                # 7d. Exam Version Viewer (enriched grid with unused day/slot)
                page.goto(f"{web_url}/staff/timetable/versions/3", wait_until="domcontentloaded")
                page.get_by_role("heading", name="Exam Schedule Grid").wait_for(timeout=10_000)
                page.wait_for_timeout(200)
                reports.append(_run_axe(page, "/staff/timetable/versions/3 (Exam Viewer)"))

                # 7e. Exam Export Layout Picker Modal
                page.get_by_role("button", name="Export PDF").click()
                page.get_by_test_id("export-exam-modal").wait_for(timeout=10_000)
                reports.append(_run_axe(page, "/staff/timetable/versions/3 (Exam Export Modal)"))
                page.keyboard.press("Escape")
                page.get_by_test_id("export-exam-modal").wait_for(state="detached", timeout=5_000)

                # 8. Solver Settings Panel
                page.goto(f"{web_url}/staff/timetable/settings", wait_until="domcontentloaded")
                page.get_by_role("heading", name="Solver Settings").wait_for(timeout=10_000)
                page.get_by_label("Keep classes in home room").wait_for(timeout=10_000)
                reports.append(_run_axe(page, "/staff/timetable/settings"))

                ctx.close()
                browser.close()

            print(json.dumps(reports, indent=2))
            bad = sum(r["counts"]["critical"] + r["counts"]["serious"] for r in reports)
            if bad > 0:
                print(f"AXE_AUDIT_FAIL: {bad} critical/serious violation(s) found.")
                sys.exit(1)
            print(f"AXE_AUDIT_PASS: 0 critical, 0 serious across all {len(reports)} audited states.")
        finally:
            api_proc.terminate()
            web_proc.terminate()
            for proc in (api_proc, web_proc):
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
            api_log.close()
            web_log.close()


if __name__ == "__main__":
    main()
