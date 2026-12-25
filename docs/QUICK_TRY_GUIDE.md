# ICMS Quick Try Guide (Windows)

One-page walkthrough for running ICMS locally and trying the **Class Timetable** and **Exam Schedule** end to end on the Computing sample. No passwords are stored in any file.

## Start and Stop
- **Start:** Double-click `start-icms.bat` in the project folder. On first run it migrates `backend\icms.db`, creates the staff accounts, prints **one-time passwords** in the launcher window (copy `timetable_officer`), starts the backend (`http://localhost:8000`) and web app (`http://localhost:5173`), and opens your browser.
- **Stop:** Double-click `stop-icms.bat`.
- **Forgot the generated password?** Run `stop-icms.bat`, delete `backend\icms.db`, and run `start-icms.bat` again to get a fresh one-time password.

## Part 1 — Class Timetable
1. **Log in:** Click **Staff Sign In** on the landing page, enter **Username** `timetable_officer` and the one-time **Password** printed by `start-icms.bat`, then click **Sign in**. You land on **Terms & Imports**.
2. **Create a term:** Under **Create Academic Term**, fill **Term Name** (e.g. `2019 EC Semester I (Computing)`), **Academic Year** (`2019`), **Semester** (`I`), leave Mon–Fri checked, and click **Create Term**.
3. **Import the Computing workbook:** Click the file dropzone, pick `docs\sample_data\sample_input_real.xlsx`, and click **Upload & Preview**. Confirm **Errors** is `0`. *(If any similar lecturer matches appear, click **Treat all remaining as new** or **Link all exact matches**.)* Click **Confirm Import**.
4. **Generate:** Click **Generate & Versions** in the sidebar. Leave **Time Limit (seconds)** as-is (`180` from the Computing workbook — or lower it to `60` for a quicker try) and click **Generate**. When the job finishes, click **Open** on the version row.
5. **Move one class:** In the grid, drag a session card onto a green cell — **or** use **Manual Review & Adjust** → **Move Session**, select **Session Placement**, **Target Day**, **Target Start Period**, and a room under **Target Room**, then click **Apply Move**. Confirm `0 violations` in the confirmation banner and **Manual Edit History**.
6. **Publish:** In the top action bar, click **Publish**. *(Disabled while violations exist; changes to **Unpublish** once published.)*
7. **Export the PDF:** Click **Export PDF**, select **Full timetable** (or **Sections only**, **Teachers only**, **Rooms only**), and click **Download PDF**.
8. **Student view (no login):** Click **Public Timetable** in the sidebar to view the **Published Class Timetable**.

## Part 2 — Exam Schedule
1. **Open Exam Schedule:** Click **Exam Schedule** in the sidebar. Confirm your Computing term is selected.
2. **Load exams:** Open the **Import & Validate** tab.
   - *Built-in (recommended):* Click **Derive from Offerings** → **Preview Exam List from Offerings** → review/uncheck non-exam courses → click **Confirm & Save … Exam(s)**. *(This also sets up default exam days and Morning/Afternoon slots automatically.)*
   - *Optional workbook import:* On **Import Exam Workbook**, pick a 4-sheet `.xlsx` (e.g. `04_Computing_Mid_Exam_Workbook.xlsx`), click **Upload & Preview**, then **Confirm Import**.
3. **Generate:** Open the **Schedule & Versions** tab and click **Generate Exam Schedule**. When done, click **Open Exam Version** (or **Open** in the versions table).
4. **Move one exam:** Click **Move / Swap** on any exam card. On **Move Exam**, choose **Day**, slot, and room, then click **Apply Move** *(or switch to **Swap With Another Exam** and click **Swap Exams**)*.
5. **Publish:** Click **Publish** in the top action bar. *(Changes to **Unpublish** once published.)*
6. **Export the PDF:** Click **Export PDF**, choose **BDU Official Flat Table** (or **Full (Master + Per-Section)**, **Master Schedule Only**, **Per-Section Pages Only**), and click **Download PDF**.
7. **Student view (no login):** Open `http://localhost:5173/exams` to view the **Published Exam Schedule**.

*(When finished, double-click `stop-icms.bat` to stop both servers cleanly.)*
