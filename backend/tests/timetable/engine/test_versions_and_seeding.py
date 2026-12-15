"""Pure version, seeding, label, cancellation, and engine isolation tests."""

from __future__ import annotations

import ast
import threading
from pathlib import Path

from app.modules.timetable.engine.labels import version_detail, version_display
from app.modules.timetable.engine.models import Placement
from app.modules.timetable.engine.seeding import draw_seed, next_cli_seed
from app.modules.timetable.engine.solver import SolveOptions, solve
from app.modules.timetable.engine.versions import (
    MAX_KEPT_VERSIONS,
    VersionCandidate,
    changed_percent,
    count_changed_placements,
    find_duplicate_version,
    select_version_to_drop,
    total_gaps,
    version_metrics,
)

from .test_solver_validator import tiny_data, valid_placements


def test_engine_has_no_web_or_database_imports():
    """Hard boundary check: engine/ must stay pure Python + OR-Tools only."""
    engine_dir = (
        Path(__file__).resolve().parents[3]
        / "app"
        / "modules"
        / "timetable"
        / "engine"
    )
    forbidden = ("fastapi", "sqlalchemy", "alembic", "starlette", "openpyxl", "reportlab")
    py_files = list(engine_dir.glob("*.py"))
    assert len(py_files) >= 8
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not any(bad in alias.name.lower() for bad in forbidden), (
                        f"{path.name} imports forbidden module {alias.name}"
                    )
            elif isinstance(node, ast.ImportFrom):
                mod = (node.module or "").lower()
                assert not any(bad in mod for bad in forbidden), (
                    f"{path.name} imports from forbidden module {node.module}"
                )


def test_draw_seed_avoids_excluded_and_stays_in_range():
    used = {1, 2, 3}
    drawn = {draw_seed(used) for _ in range(25)}
    assert drawn.isdisjoint(used)
    assert all(0 <= seed < 2**31 for seed in drawn)


def test_next_cli_seed_sequence():
    assert next_cli_seed(42, 1) == 42
    assert next_cli_seed(42, 2) == 43
    assert next_cli_seed(42, 5) == 46


def test_version_detail_and_display_show_honest_status():
    detail = version_detail(95.0, 100.0, 5, 20, new_best=True)
    assert detail == "-5.00% vs best, 25.0% of placements changed vs previous, new best"

    status, detail2 = version_display(
        2, "FEASIBLE", objective=102.0, best_objective=100.0, changed=2, total=10
    )
    assert status == "FEASIBLE"
    assert detail2 == "+2.00% vs best, 20.0% of placements changed vs previous"


def test_duplicate_detection_ignores_room_and_occurrence():
    base = (
        Placement("A-LEC", 0, 1, 480, 600, "R1"),
        Placement("B-LEC", 0, 2, 480, 600, "R1"),
    )
    room_changed = (
        Placement("A-LEC", 1, 1, 480, 600, "R2"),
        Placement("B-LEC", 0, 2, 480, 600, "R3"),
    )
    time_changed = (
        Placement("A-LEC", 0, 1, 600, 720, "R1"),
        Placement("B-LEC", 0, 2, 480, 600, "R1"),
    )
    existing = [VersionCandidate(version_id=1, objective=100.0, placements=base)]
    assert count_changed_placements(base, room_changed) == 0
    assert find_duplicate_version(existing, room_changed) == 1
    assert count_changed_placements(base, time_changed) == 1
    assert changed_percent(1, 2) == 50.0
    assert find_duplicate_version(existing, time_changed) is None


def test_select_version_to_drop_enforces_max_10_and_protects_published():
    versions = [
        VersionCandidate(version_id=i, objective=float(i * 10), placements=(), protected=(i == 11))
        for i in range(1, MAX_KEPT_VERSIONS + 2)
    ]
    # Version 11 has highest objective (110) but is protected, so version 10 (100) is dropped.
    assert select_version_to_drop(versions) == 10
    assert select_version_to_drop(versions[:MAX_KEPT_VERSIONS]) is None


def test_total_gaps_and_version_metrics():
    data = tiny_data()
    placements = valid_placements()
    assert total_gaps(data, placements) >= 0
    metrics = version_metrics(data, placements)
    assert "total_gaps" in metrics
    assert "rooms_per_section" in metrics
    assert metrics["section_half_days_with_multiple_lab_blocks"] == 0


def test_solver_honours_pre_set_cancel_event():
    cancel = threading.Event()
    cancel.set()
    result = solve(tiny_data(), SolveOptions(time_limit_seconds=5, cancel_event=cancel))
    assert result.status == "CANCELLED"
    assert result.cancelled is True
    assert result.placements == ()


def test_solver_seeded_generation_is_reproducible(monkeypatch):
    monkeypatch.setattr(
        "app.modules.timetable.engine.solver._worker_count", lambda: 1
    )
    data = tiny_data()
    first = solve(data, SolveOptions(time_limit_seconds=5, random_seed=11))
    second = solve(data, SolveOptions(time_limit_seconds=5, random_seed=11))
    assert first.status in {"OPTIMAL", "FEASIBLE"}
    assert second.status == first.status
    assert first.placements == second.placements
    assert first.objective_value == second.objective_value
