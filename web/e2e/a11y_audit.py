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
    from app.modules.timetable.importer import read_workbook
    from app.modules.timetable.importers import upsert_import_data_into_term
    from app.modules.timetable.models import TTTerm
    from app.modules.timetable.repository import (
        load_term_import_data,
        publish_version,
        save_solver_version,
    )
    from app.modules.timetable.engine.solver import SolveOptions, solve
    from app.modules.timetable.engine.validator import validate
    from app.modules.timetable.engine.versions import version_metrics
    from app.modules.timetable.template import template_bytes

    db = SessionLocal()
    try:
        term = TTTerm(name="BDU A11y Term", academic_year="2019 EC", semester="Semester I")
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

                # 3. Login
                page.goto(f"{web_url}/login", wait_until="domcontentloaded")
                page.get_by_label("Username").wait_for(timeout=10_000)
                reports.append(_run_axe(page, "/login (Staff Login)"))

                # Sign in for staff pages
                page.get_by_label("Username").fill("timetable_officer")
                page.get_by_label("Password").fill("OfficerPass!123")
                page.get_by_role("button", name="Sign in").click()
                page.get_by_role("heading", name="Terms & Workbook Imports").wait_for(timeout=10_000)

                # 4. Terms & Imports
                reports.append(_run_axe(page, "/staff/timetable/terms"))

                # 5. Generate & Versions
                page.goto(f"{web_url}/staff/timetable/generate", wait_until="domcontentloaded")
                page.get_by_text("v1").first.wait_for(timeout=10_000)
                reports.append(_run_axe(page, "/staff/timetable/generate"))

                # 6. Timetable Viewer
                page.goto(f"{web_url}/staff/timetable/versions/1", wait_until="domcontentloaded")
                page.get_by_test_id("violation-panel").wait_for(timeout=10_000)
                page.locator("table.bdu-grid").wait_for(timeout=10_000)
                reports.append(_run_axe(page, "/staff/timetable/versions/1"))

                # 7. Exam Schedule
                page.goto(f"{web_url}/staff/timetable/exams", wait_until="domcontentloaded")
                page.get_by_role("heading", name="Exam Configuration").wait_for(timeout=10_000)
                reports.append(_run_axe(page, "/staff/timetable/exams"))

                ctx.close()
                browser.close()

            print(json.dumps(reports, indent=2))
            bad = sum(r["counts"]["critical"] + r["counts"]["serious"] for r in reports)
            if bad > 0:
                print(f"AXE_AUDIT_FAIL: {bad} critical/serious violation(s) found.")
                sys.exit(1)
            print("AXE_AUDIT_PASS: 0 critical, 0 serious across all 7 pages.")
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
