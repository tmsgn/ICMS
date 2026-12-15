"""Canonical Bahir Dar University student ID normaliser (AGENTS.md rule 4).

Canonical form: ``BDU`` + 7 digits, uppercase, no spaces or slashes
(for example ``BDU1602534``).
"""

from __future__ import annotations

import math
import re
from typing import Any

_PREFIX_RE = re.compile(r"^(?:BDU)?\s*/?\s*(\d{7})$", re.IGNORECASE)


def normalise(raw: Any) -> str:
    """Normalise a raw student ID value to ``BDU`` + 7 digits.

    Accepts:
    - ``BDU1602534`` (any case)
    - ``1602534`` (with or without ``BDU`` prefix)
    - ``bdu 1602534`` (whitespace between prefix and digits, or surrounding whitespace)
    - ``BDU/1602534`` (slash separator, with optional spaces)
    - Numeric Excel cells: ``int`` (``1602534``) or whole-number ``float`` (``1602534.0``)

    Rejects booleans, empty values, non-integer floats, scientific/NaN/Inf,
    wrong prefix, or anything that does not resolve to exactly 7 digits.
    """
    if raw is None or isinstance(raw, bool):
        raise ValueError(f"Invalid student ID {raw!r}: expected BDU followed by 7 digits.")

    if isinstance(raw, int):
        if raw < 0:
            raise ValueError(f"Invalid student ID {raw!r}: negative numbers are not allowed.")
        digits = str(raw)
        if len(digits) != 7:
            raise ValueError(
                f"Invalid student ID {raw!r}: expected exactly 7 digits (got {len(digits)})."
            )
        return f"BDU{digits}"

    if isinstance(raw, float):
        if not math.isfinite(raw) or not raw.is_integer() or raw < 0:
            raise ValueError(
                f"Invalid student ID {raw!r}: numeric cell must be a 7-digit whole number."
            )
        digits = str(int(raw))
        if len(digits) != 7:
            raise ValueError(
                f"Invalid student ID {raw!r}: expected exactly 7 digits (got {len(digits)})."
            )
        return f"BDU{digits}"

    if not isinstance(raw, str):
        raise ValueError(f"Invalid student ID {raw!r}: unsupported type {type(raw).__name__}.")

    text = raw.strip()
    if not text:
        raise ValueError("Invalid student ID: value is blank.")

    # Handle stringified whole floats from spreadsheets like "1602534.0"
    if re.fullmatch(r"\d+\.0+", text):
        text = text.split(".", 1)[0]

    # Collapse internal spaces around optional slash after BDU prefix
    compact = re.sub(r"\s+", " ", text)
    match = _PREFIX_RE.fullmatch(compact)
    if not match:
        raise ValueError(
            f"Invalid student ID {raw!r}: must be 7 digits with optional 'BDU' prefix "
            "(e.g. 'BDU1602534', '1602534', 'BDU/1602534')."
        )
    return f"BDU{match.group(1)}"
