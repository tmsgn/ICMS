"""Cell-level helpers shared by the dorm importers (inventory and, later, the student list)."""

from __future__ import annotations

from io import BytesIO
from typing import Any

from openpyxl import load_workbook

_SEX = {"m": "M", "male": "M", "f": "F", "female": "F"}
_YES = {"yes", "y", "true", "1"}
_NO = {"no", "n", "false", "0"}


def cell_text(value: Any) -> str | None:
    """Excel cell -> clean text. ``2016.0`` becomes ``"2016"``; blank becomes ``None``."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = " ".join(str(value).split())
    return text or None


def parse_sex(value: Any) -> str:
    key = (cell_text(value) or "").casefold()
    if key not in _SEX:
        raise ValueError("Sex must be M, F, Male or Female.")
    return _SEX[key]


def parse_yes_no(value: Any, default: bool) -> bool:
    text = cell_text(value)
    if text is None:
        return default
    key = text.casefold()
    if key in _YES:
        return True
    if key in _NO:
        return False
    raise ValueError("Use yes or no.")


def parse_positive_int(value: Any, *, maximum: int) -> int | None:
    """Blank -> None; ``6`` / ``6.0`` / ``"6"`` -> 6. Raises ValueError outside 1..maximum."""
    text = cell_text(value)
    if text is None:
        return None
    try:
        number = int(text)
    except ValueError as exc:
        raise ValueError("Must be a whole number.") from exc
    if not 1 <= number <= maximum:
        raise ValueError(f"Must be between 1 and {maximum}.")
    return number


def _clean_header(value: object) -> str:
    # Same cleaning as core's StudentListImporter: trim, lower-case, spaces -> underscores.
    return " ".join(str(value or "").strip().casefold().split()).replace(" ", "_")


def read_sheet(file_bytes: bytes, filename: str, required: tuple[str, ...]) -> list[dict[str, Any]]:
    """Read the first sheet into row dicts keyed by cleaned headers, with ``_row`` numbers."""
    if not filename.strip().lower().endswith(".xlsx"):
        raise ValueError("Only .xlsx Excel workbooks are accepted.")
    try:
        wb = load_workbook(BytesIO(file_bytes), data_only=True, read_only=True)
    except Exception as exc:  # openpyxl raises several types for a broken file
        raise ValueError("The file is not a readable Excel workbook.") from exc
    try:
        all_rows = [list(row) for row in wb.active.iter_rows(values_only=True)]
    finally:
        wb.close()
    if not all_rows:
        raise ValueError("The workbook is empty.")
    headers = [_clean_header(cell) for cell in all_rows[0]]
    for column in required:
        if column not in headers:
            raise ValueError(f"Required column '{column}' is missing.")
    parsed: list[dict[str, Any]] = []
    for row_num, raw in enumerate(all_rows[1:], start=2):
        if not any(cell is not None and str(cell).strip() != "" for cell in raw):
            continue
        item: dict[str, Any] = {"_row": row_num}
        for idx, header in enumerate(headers):
            if header:
                item[header] = raw[idx] if idx < len(raw) else None
        parsed.append(item)
    return parsed
