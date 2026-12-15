"""Seed generation helpers shared by timetable solver runs."""

from __future__ import annotations

import secrets


def draw_seed(exclude: set[int] | None = None) -> int:
    """Draw a fresh seed in ``[0, 2**31)``, avoiding already-used seeds."""
    used = exclude or set()
    while True:
        seed = secrets.randbelow(2**31)
        if seed not in used:
            return seed


def next_cli_seed(base: int, version_number: int) -> int:
    """Deterministic sequence: version 1 uses ``base`` and version k uses ``base + k - 1``."""
    return int(base) + int(version_number) - 1
