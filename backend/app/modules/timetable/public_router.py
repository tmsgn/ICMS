"""Unauthenticated public read-only timetable endpoints (T9).

Rules:
- Returns ONLY the PUBLISHED version (never drafts).
- Never exposes violations, internal solver settings, seeds, or officer-only fields.
- Filters by section.department_id (term-wide published version).
- Section-only view (no public teacher view per TODO(rule) in 0002-timetable-port-plan.md).
- Returns 404 when no published timetable exists.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.db import get_db

from .engine.keys import normalize_key
from .export import section_cell_lines
from .layout import block_label, build_day_grid, section_display
from .models import TTDepartment, TTSection, TTTerm, TTVersion
from .repository import load_term_import_data, load_version_placements

public_router = APIRouter(prefix="/public/timetable", tags=["public-timetable"])


def _latest_published_version(db: Session, term_id: int | None) -> TTVersion | None:
    stmt = (
        select(TTVersion)
        .where(TTVersion.schedule_type == "class", TTVersion.status == "published")
        .order_by(TTVersion.published_at.desc(), TTVersion.id.desc())
    )
    if term_id is not None:
        stmt = stmt.where(TTVersion.term_id == term_id)
    return db.scalar(stmt)


@public_router.get("/departments")
def list_public_departments(
    term_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """List departments that have sections in a published timetable."""
    version = _latest_published_version(db, term_id)
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No published timetable is available.",
        )
    sections = list(
        db.scalars(
            select(TTSection)
            .options(selectinload(TTSection.department))
            .where(TTSection.term_id == version.term_id)
            .order_by(TTSection.code)
        )
    )
    by_dept: dict[int, dict[str, Any]] = {}
    for sec in sections:
        dept = sec.department
        if dept is None:
            continue
        entry = by_dept.setdefault(
            dept.id,
            {
                "id": dept.id,
                "code": dept.code,
                "name": dept.name,
                "sections": [],
            },
        )
        entry["sections"].append(
            {
                "code": sec.code,
                "display_name": sec.display_name or sec.code,
                "program": sec.program,
                "year": sec.year,
            }
        )
    return sorted(by_dept.values(), key=lambda item: item["name"])


@public_router.get("/departments/{department_code}/sections/{section_code}")
def get_public_section_timetable(
    department_code: str,
    section_code: str,
    term_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return the published read-only JSON grid for one department & section."""
    version = _latest_published_version(db, term_id)
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No published timetable is available.",
        )

    dept = db.scalar(
        select(TTDepartment).where(TTDepartment.code == department_code.strip().upper())
    )
    if dept is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department not found.")

    sec_row = db.scalar(
        select(TTSection).where(
            TTSection.term_id == version.term_id,
            TTSection.department_id == dept.id,
            TTSection.code == section_code.strip(),
        )
    )
    if sec_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found.")

    term = db.get(TTTerm, version.term_id)
    data = load_term_import_data(db, version.term_id)
    placements = load_version_placements(db, version.id)
    engine_section = data.sections[normalize_key(sec_row.code)]

    grid = build_day_grid(
        data,
        engine_section.code,
        placements,
        kind="section",
        header_section=section_display(engine_section),
        lines_fn=lambda d, s, p: section_cell_lines(d, s, p, engine_section),
    )

    days = list(grid.columns)
    n_cols = 1 + len(days)
    cells_by_pos: dict[tuple[int, int], dict[str, Any]] = {}
    covered: set[tuple[int, int]] = set()
    for cell in grid.cells:
        row = cell.start_block
        col = 1 + cell.col
        for r in range(row, row + cell.rowspan):
            for c in range(col, col + cell.colspan):
                covered.add((r, c))
        lines: list[str] = []
        for idx, entry in enumerate(cell.entries):
            if idx:
                lines.append("")
            lines.extend(entry.lines)
        cells_by_pos[(row, col)] = {
            "type": "session",
            "rowspan": cell.rowspan,
            "colspan": cell.colspan,
            "lines": lines,
        }

    rows: list[list[dict[str, Any]]] = []
    for row_idx, block in enumerate(data.time_blocks):
        label = block_label(data, block)
        if block.kind == "lunch":
            rows.append([{"type": "lunch", "colspan": n_cols, "label": "Lunch break", "time": label}])
            continue
        row_cells: list[dict[str, Any]] = [{"type": "time", "label": label}]
        for col in range(1, n_cols):
            if (row_idx, col) in cells_by_pos:
                row_cells.append(cells_by_pos[(row_idx, col)])
            elif (row_idx, col) not in covered:
                row_cells.append({"type": "empty"})
        rows.append(row_cells)

    # Strictly public payload: no violations, drafts, seeds, internal settings, or officer metadata.
    return {
        "term_name": term.name if term else "",
        "department": {"code": dept.code, "name": dept.name},
        "section": {
            "code": sec_row.code,
            "display_name": sec_row.display_name or sec_row.code,
            "program": sec_row.program,
            "year": sec_row.year,
        },
        "days": days,
        "rows": rows,
        "published_at": version.published_at.isoformat() if version.published_at else None,
    }
