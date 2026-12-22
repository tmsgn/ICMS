/**
 * Human-readable labels and explanatory tooltips for solver status values.
 *
 * ``STAGE_OPTIMAL`` is returned by the two-stage exam solver (spacing first,
 * then rooms for those fixed times). Plain ``OPTIMAL`` is reserved for global
 * proof (e.g., the joint time+room fallback model).
 */

export interface SolverQualityDisplay {
  label: string;
  tooltip: string;
}

export function formatSolverQuality(solverStatus: string): SolverQualityDisplay {
  const s = (solverStatus || "").toUpperCase();
  if (s === "STAGE_OPTIMAL") {
    return {
      label: "Optimal (spacing, then rooms)",
      tooltip:
        "Solved in two stages: exam times were optimized for rest-day spacing first, then rooms were optimized for stability using those fixed times.",
    };
  }
  if (s === "OPTIMAL") {
    return {
      label: "Optimal",
      tooltip: "Proven globally optimal across all soft scheduling rules.",
    };
  }
  if (s === "FEASIBLE") {
    return {
      label: "Feasible",
      tooltip: "Satisfies all hard rules; solver stopped before proving optimality.",
    };
  }
  if (s === "INFEASIBLE") {
    return {
      label: "No valid fit",
      tooltip: "No schedule could satisfy all hard rules.",
    };
  }
  if (s === "UNKNOWN") {
    return {
      label: "Timed out",
      tooltip: "Solver reached its time limit before finding a valid schedule.",
    };
  }
  if (s === "IMPORTED") {
    return {
      label: "Imported",
      tooltip: "Imported from an existing spreadsheet without re-solving.",
    };
  }
  return { label: solverStatus, tooltip: "" };
}
