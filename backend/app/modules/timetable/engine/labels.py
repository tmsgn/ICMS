"""Honest labels and comparison detail for solver versions.

Every version shows the status returned by its own CP-SAT solve (FEASIBLE or
OPTIMAL).  The shared detail formatter is used by the API, repository and CLI.
"""

from __future__ import annotations


def version_detail(
    objective: float | None,
    best_objective: float | None,
    changed: int,
    total: int,
    *,
    new_best: bool = False,
) -> str:
    """Return ``"+X.XX% vs best, Y.Y% of placements changed vs previous"``.

    ``best_objective`` is the best objective kept *before* this version was
    added, so an improving version gets a minus sign.  ``new_best`` appends the
    historical note used when the version lowered the session best.
    """
    value = float(objective) if objective is not None else 0.0
    best = float(best_objective) if best_objective is not None else value
    delta = (value - best) / max(abs(best), 1e-9) * 100.0
    percent = (changed / total * 100.0) if total else 0.0
    text = (
        f"{delta:+.2f}% vs best, "
        f"{percent:.1f}% of placements changed vs previous"
    )
    if new_best:
        text += ", new best"
    return text


def version_display(
    version_id: int,
    solver_status: str,
    *,
    objective: float | None = None,
    best_objective: float | None = None,
    changed: int = 0,
    total: int = 0,
    new_best: bool = False,
) -> tuple[str, str]:
    """Return ``(display_status, display_detail)`` for one version.

    The status is always the real status of that version's own solve; the
    version id is accepted so callers share one signature.
    """
    del version_id  # kept in the signature so every caller uses one helper
    return solver_status, version_detail(
        objective,
        best_objective,
        changed,
        total,
        new_best=new_best,
    )
