# Timetable Module

Class and exam timetable generation, independent validation, manual adjustment, and BDU-style PDF/Excel rendering for Bahir Dar University.

## Package Layout

- `engine/` — Pure-Python class timetable solver (two-phase OR-Tools CP-SAT), 18-kind independent validator, manual move/swap helpers, seed/version utilities. Zero FastAPI, SQLAlchemy, openpyxl, or ReportLab imports.
- `engine/exam/` — Pure-Python exam schedule solver (OR-Tools CP-SAT) and 11-kind independent validator. Zero importer, export, web, or database imports.
- `layout.py` / `export.py` — Pure rendering layer (grid span builder, BDU-style ReportLab PDF and openpyxl Excel exporters). Refuses export whenever the independent validator finds any violation.

## Setup

Create a fresh virtual environment, install only this module's requirements, and run the test suite from `backend/`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r app/modules/timetable/requirements.txt
$env:PYTHONPATH = "."
python -m pytest -q
```

On macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r app/modules/timetable/requirements.txt
PYTHONPATH=. python -m pytest -q
```

## Known Limitations

- **Exam scheduling per section (cross-section students not tracked)**: Exams are scheduled at the **section** level (at most one exam per section per day; common courses synchronized across sections). Individual students taking courses from multiple sections (for example, retaking a course or taking an add/drop course with another section) are not individually tracked for same-day exam conflicts.
- **Fixed ten-period day**: BDU band mode assumes a 10-period teaching day (5 periods before lunch + lunch + 5 periods after lunch, grouped into 2+3 morning and 2+3 afternoon bands). The engine computes bands dynamically from `TimeBlock` inputs, so day structures can change via data without solver edits.
- **Assumed laboratory rooms and projectors**: Laboratory room counts/capacities (60 seats) and lecture-hall projector availability in the sample dataset are assumptions until confirmed by the BDU Faculty of Computing.
- **No proof of global optimality on large inputs**: On the full 30-section / 386-session faculty dataset, CP-SAT produces clash-free `FEASIBLE` timetables quickly, but the lower bound remains weak; officers compare versions by objective and quality metrics rather than expecting `OPTIMAL`.
