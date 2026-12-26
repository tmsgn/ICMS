"""End-to-end Playwright smoke test for the ICMS Timetable web dashboard.

Starts a temporary FastAPI backend (seeded SQLite) and Vite preview server,
walks through login -> create term -> import sample workbook -> generate ->
0 violations -> publish -> unauthenticated public /timetable grid (plus
expired-session redirect check), and cleans up both servers and the temp DB.

Run from repo root:
    python web/e2e/smoke_timetable.py
"""

from __future__ import annotations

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
SAMPLE_XLSX = REPO_ROOT / "docs" / "sample_data" / "sample_input_real.xlsx"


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


def main() -> None:
    assert SAMPLE_XLSX.exists(), f"Missing sample workbook: {SAMPLE_XLSX}"
    py = sys.executable
    api_port = _free_port()
    web_port = _free_port()
    api_url = f"http://127.0.0.1:{api_port}"
    web_url = f"http://127.0.0.1:{web_port}"

    with tempfile.TemporaryDirectory(prefix="icms_pw_e2e_", ignore_cleanup_errors=True) as tmp:
        db_path = Path(tmp) / "icms_e2e.db"
        db_url = "sqlite:///" + str(db_path).replace("\\", "/")

        backend_env = {
            **os.environ,
            "DATABASE_URL": db_url,
            "CORS_ORIGINS": f"{web_url},http://localhost:{web_port}",
            "SEED_PASSWORD_TIMETABLE_OFFICER": "OfficerPass!123",
            "SEED_PASSWORD_CAFETERIA_OFFICER": "CafePass!123",
        }

        subprocess.run([py, "-m", "alembic", "upgrade", "head"], cwd=BACKEND_DIR, env=backend_env, check=True)
        subprocess.run([py, "-m", "app.core.seed"], cwd=BACKEND_DIR, env=backend_env, check=True)

        # Build web bundle pointed at this ephemeral backend URL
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

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                context = browser.new_context(viewport={"width": 1280, "height": 800})
                page = context.new_page()
                console_errors: list[str] = []
                page.on("pageerror", lambda err: console_errors.append(str(err)))

                # 1. Expired/invalid token in sessionStorage redirects to /login?expired=1
                page.goto(f"{web_url}/login", wait_until="domcontentloaded")
                page.evaluate("window.sessionStorage.setItem('icms_access_token', 'expired.invalid.jwt')")
                page.goto(f"{web_url}/staff/timetable/terms", wait_until="domcontentloaded")
                page.get_by_text("Your session expired").wait_for(timeout=10_000)

                # 2. Log in as timetable_officer
                page.get_by_label("Username").fill("timetable_officer")
                page.get_by_label("Password").fill("OfficerPass!123")
                page.get_by_role("button", name="Sign in").click()
                page.get_by_role("heading", name="Terms & Workbook Imports").wait_for(timeout=10_000)

                # First-login spotlight tour opens once; skip cleanly
                page.get_by_test_id("spotlight-tour").wait_for(timeout=5_000)
                page.get_by_test_id("tour-skip-btn").click()
                page.get_by_test_id("spotlight-tour").wait_for(state="detached", timeout=5_000)

                # 3. Create term
                page.get_by_label("Term Name").fill("BDU E2E 2019 Sem I")
                page.get_by_label("Academic Year").fill("2019 EC")
                page.get_by_role("button", name="Create Term").click()
                page.get_by_text("BDU E2E 2019 Sem I").first.wait_for(timeout=10_000)

                # 4. Import sample workbook (preview -> confirm)
                page.locator("#workbook-file").set_input_files(str(SAMPLE_XLSX))
                page.get_by_role("button", name="Upload & Preview").click()
                page.get_by_test_id("import-preview-panel").wait_for(timeout=15_000)
                page.get_by_text("Valid — Ready to Confirm").wait_for(timeout=5_000)
                page.get_by_role("button", name="Confirm Import").click()
                page.get_by_text("committed").first.wait_for(timeout=15_000)

                # 5. Generate class timetable and wait for done
                page.get_by_role("link", name="Generate & Versions", exact=True).first.click()
                page.get_by_label("Time Limit (seconds)", exact=True).fill("20")
                page.get_by_role("button", name="Generate", exact=True).click()
                page.get_by_test_id("job-status-panel").get_by_text("done", exact=True).wait_for(timeout=90_000)

                # 6. Open version, verify 0 violations, publish
                page.get_by_role("link", name="Open", exact=True).first.click()
                page.get_by_test_id("violation-panel").get_by_text("0 violations").first.wait_for(timeout=10_000)
                page.get_by_role("button", name="Publish", exact=True).click()
                page.get_by_text("Version published").wait_for(timeout=10_000)

                # 7. Fresh unauthenticated context opens landing page (/), then /timetable, and verifies print media
                public_ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                public_page = public_ctx.new_page()
                public_page.goto(f"{web_url}/", wait_until="domcontentloaded")
                public_page.get_by_role("link", name="View Published Timetable").click()
                public_page.get_by_test_id("public-timetable-card").wait_for(timeout=10_000)
                public_page.get_by_text("3:50-4:30").first.wait_for(timeout=5_000)
                public_page.get_by_text("Lunch break").first.wait_for(timeout=5_000)

                # Verify print stylesheet hides .no-print header while keeping BDU grid visible
                public_page.emulate_media(media="print")
                assert not public_page.locator("header.site-header").is_visible(), "Header should be hidden in print media"
                assert public_page.locator("table.bdu-grid").is_visible(), "BDU grid should remain visible in print media"
                public_ctx.close()

                # 8. Scenario #2 (Exam E2E): derive exam list from class offerings -> generate -> 0 violations -> publish -> public /exams
                page.goto(f"{web_url}/staff/timetable/exams", wait_until="domcontentloaded")
                page.get_by_role("tab", name="Import & Validate").click()
                page.get_by_test_id("exam-import-tools").wait_for(timeout=10_000)
                page.get_by_role("tab", name="Derive from Offerings").click()
                page.get_by_role("button", name="Preview Exam List from Offerings").click()
                page.get_by_test_id("exam-offerings-preview").wait_for(timeout=15_000)
                page.get_by_role("button", name="Confirm & Save").click()
                page.get_by_text("derived from class offerings").wait_for(timeout=15_000)

                page.get_by_role("tab", name="Schedule & Versions").click()
                # Computing has cross-year Discrete Mathematics (Years 2 & 3); officer chooses 4:00 EC (EX4)
                cg_panel = page.get_by_test_id("cross-year-common-panel")
                cg_panel.wait_for(timeout=10_000)
                dm_select = cg_panel.get_by_label("Choose time for CMN-DISC-MATH")
                dm_select.select_option("EX4")
                dm_select.locator("xpath=..").get_by_role("button", name="Apply Time").click()
                cg_panel.get_by_text("All times set").wait_for(timeout=10_000)

                page.get_by_label("Time Limit (seconds)").fill("20")
                page.get_by_role("button", name="Generate Exam Schedule").click()
                page.get_by_test_id("exam-job-panel").get_by_text("done", exact=True).wait_for(timeout=60_000)
                page.get_by_role("link", name="Open Exam Version").click()
                page.get_by_test_id("violation-panel").get_by_text("0 violations").first.wait_for(timeout=10_000)
                page.get_by_role("button", name="Publish", exact=True).click()
                page.get_by_text("Version published").wait_for(timeout=10_000)

                # Fresh unauthenticated context opens public /exams and verifies section exams without invigilators
                pub_exam_ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                pub_exam_page = pub_exam_ctx.new_page()
                pub_exam_page.goto(f"{web_url}/exams", wait_until="domcontentloaded")
                pub_exam_page.get_by_test_id("public-exam-card").wait_for(timeout=10_000)
                card_text = pub_exam_page.get_by_test_id("public-exam-card").inner_text()
                assert "Hidar 2019" in card_text, f"Expected Ethiopian date in public exam card: {card_text[:200]}"
                assert "invigilator" not in card_text.lower(), "Public exam page must never show invigilators"
                pub_exam_ctx.close()

                assert not console_errors, f"Uncaught page errors: {console_errors}"
                context.close()
                browser.close()
                print("PLAYWRIGHT_SMOKE_PASS: 2/2 scenarios passed (Class E2E: expired-session, login, term, import, generate, 0 violations, publish, public /timetable; Exam E2E: derive from offerings, generate, 0 violations, publish, public /exams)")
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
