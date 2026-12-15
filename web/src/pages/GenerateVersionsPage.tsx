import React, { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  api,
  ApiError,
  ClassPlacement,
  JobStatusResponse,
  VersionDetail,
} from "../api/client";
import { getSavedTermId, setSavedTermId } from "../utils/termStorage";

function jobBadgeClass(status: JobStatusResponse["status"]): string {
  switch (status) {
    case "done":
      return "badge-success";
    case "running":
    case "queued":
      return "badge-primary";
    case "cancelled":
      return "badge-warning";
    case "failed":
      return "badge-danger";
  }
}

function placementSignature(p: ClassPlacement): string {
  return `${p.day}:${p.start}-${p.end}:${p.room_code}`;
}

export function computeVersionComparison(a: VersionDetail, b: VersionDetail) {
  const aPlacements = a.placements as ClassPlacement[];
  const bPlacements = b.placements as ClassPlacement[];

  const mapA = new Map<string, string>();
  for (const p of aPlacements) {
    mapA.set(`${p.session_code}#${p.occurrence}`, placementSignature(p));
  }
  const mapB = new Map<string, string>();
  for (const p of bPlacements) {
    mapB.set(`${p.session_code}#${p.occurrence}`, placementSignature(p));
  }

  const allKeys = new Set<string>([...mapA.keys(), ...mapB.keys()]);
  let changed = 0;
  for (const k of allKeys) {
    if (mapA.get(k) !== mapB.get(k)) changed += 1;
  }
  const total = allKeys.size;
  const changedPct = total > 0 ? Math.round((changed / total) * 1000) / 10 : 0;

  const roomsA = new Map(
    (a.metrics.rooms_per_section ?? []).map((r) => [r.section, r])
  );
  const roomsB = new Map(
    (b.metrics.rooms_per_section ?? []).map((r) => [r.section, r])
  );
  const sectionKeys = Array.from(new Set([...roomsA.keys(), ...roomsB.keys()])).sort();
  const roomRows = sectionKeys.map((sec) => {
    const ra = roomsA.get(sec);
    const rb = roomsB.get(sec);
    return {
      section: ra?.display_name || rb?.display_name || sec,
      roomsA: ra ? ra.rooms.join(", ") : "—",
      countA: ra?.distinct_rooms ?? 0,
      roomsB: rb ? rb.rooms.join(", ") : "—",
      countB: rb?.distinct_rooms ?? 0,
    };
  });

  return {
    totalPlacements: total,
    changedPlacements: changed,
    changedPct,
    longDaysA: a.metrics.group_days_over_8_periods ?? 0,
    longDaysB: b.metrics.group_days_over_8_periods ?? 0,
    gapsA: a.metrics.total_gaps ?? 0,
    gapsB: b.metrics.total_gaps ?? 0,
    multiRoomA: a.metrics.sections_using_more_than_one_room ?? 0,
    multiRoomB: b.metrics.sections_using_more_than_one_room ?? 0,
    roomRows,
  };
}

export function GenerateVersionsPage({ pollIntervalMs = 1000 }: { pollIntervalMs?: number }) {
  const queryClient = useQueryClient();
  const [selectedTermId, setSelectedTermId] = useState<number | null>(() => getSavedTermId());
  const [timeLimit, setTimeLimit] = useState("60");
  const [seedInput, setSeedInput] = useState("");
  const [activeJobId, setActiveJobId] = useState<number | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [compareAId, setCompareAId] = useState<number | null>(null);
  const [compareBId, setCompareBId] = useState<number | null>(null);

  const termsQuery = useQuery({
    queryKey: ["timetable", "terms"],
    queryFn: () => api.listTerms(),
  });

  useEffect(() => {
    const terms = termsQuery.data;
    if (!terms || terms.length === 0) return;
    if (!selectedTermId || !terms.some((t) => t.id === selectedTermId)) {
      setSelectedTermId(terms[0].id);
      setSavedTermId(terms[0].id);
    }
  }, [termsQuery.data, selectedTermId]);

  const versionsQuery = useQuery({
    queryKey: ["timetable", "versions", selectedTermId, "class"],
    queryFn: () => api.listVersions(selectedTermId!, "class"),
    enabled: Boolean(selectedTermId),
  });

  const versionList = versionsQuery.data ?? [];

  const versionDetailQueries = useQueries({
    queries: versionList.map((v) => ({
      queryKey: ["timetable", "version", v.id],
      queryFn: () => api.getVersion(v.id),
      staleTime: 10_000,
    })),
  });

  const detailById = useMemo(() => {
    const map = new Map<number, VersionDetail>();
    versionList.forEach((v, idx) => {
      const data = versionDetailQueries[idx]?.data;
      if (data) map.set(v.id, data);
    });
    return map;
  }, [versionList, versionDetailQueries]);

  // Default compare selectors when >= 2 versions exist
  useEffect(() => {
    if (versionList.length >= 2) {
      if (!compareAId || !versionList.some((v) => v.id === compareAId)) {
        setCompareAId(versionList[0].id);
      }
      if (!compareBId || !versionList.some((v) => v.id === compareBId)) {
        setCompareBId(versionList[1].id);
      }
    }
  }, [versionList, compareAId, compareBId]);

  const jobQuery = useQuery({
    queryKey: ["timetable", "job", activeJobId],
    queryFn: () => api.getJob(activeJobId!),
    enabled: Boolean(activeJobId),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (!status || status === "queued" || status === "running") {
        return pollIntervalMs;
      }
      return false;
    },
  });

  // Refresh version list once a polled job reaches a terminal state
  useEffect(() => {
    const st = jobQuery.data?.status;
    if (st === "done" || st === "failed" || st === "cancelled") {
      queryClient.invalidateQueries({
        queryKey: ["timetable", "versions", selectedTermId, "class"],
      });
    }
  }, [jobQuery.data?.status, queryClient, selectedTermId]);

  const generateMutation = useMutation({
    mutationFn: () => {
      const tl = Number(timeLimit) || 60;
      const seed = seedInput.trim() ? Number(seedInput.trim()) : undefined;
      return api.startGeneration(selectedTermId!, tl, seed);
    },
    onSuccess: (res) => {
      setActionError(null);
      setActiveJobId(res.job_id);
    },
    onError: (err: unknown) => {
      setActionError(err instanceof ApiError ? err.message : "Could not start generation.");
    },
  });

  const regenerateMutation = useMutation({
    mutationFn: () => {
      const tl = Number(timeLimit) || 60;
      return api.startRegeneration(selectedTermId!, tl);
    },
    onSuccess: (res) => {
      setActionError(null);
      setActiveJobId(res.job_id);
    },
    onError: (err: unknown) => {
      setActionError(err instanceof ApiError ? err.message : "Could not start regeneration.");
    },
  });

  const cancelMutation = useMutation({
    mutationFn: (jobId: number) => api.cancelJob(jobId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["timetable", "job", activeJobId] });
    },
    onError: (err: unknown) => {
      setActionError(err instanceof ApiError ? err.message : "Could not cancel job.");
    },
  });

  const terms = termsQuery.data ?? [];
  const activeJob = jobQuery.data;
  const isJobActive = activeJob?.status === "queued" || activeJob?.status === "running";

  const detailA = compareAId ? detailById.get(compareAId) : undefined;
  const detailB = compareBId ? detailById.get(compareBId) : undefined;
  const comparison =
    detailA && detailB && detailA.id !== detailB.id
      ? computeVersionComparison(detailA, detailB)
      : null;

  return (
    <div>
      <h1 className="page-title">Generate &amp; Versions</h1>
      <p className="page-subtitle">
        Run CP-SAT class timetable generation in the background, monitor job status, compare up to
        10 versions per term, and open any version for review or publishing.
      </p>

      {/* Term Selector & Generation Controls */}
      <section className="card" aria-labelledby="generate-controls-heading">
        <div className="card-header">
          <h2 id="generate-controls-heading" className="card-title">
            Class Timetable Solver
          </h2>
        </div>

        {actionError && (
          <div className="alert alert-error" role="alert">
            {actionError}
          </div>
        )}

        {terms.length === 0 ? (
          <p style={{ color: "var(--text-muted)" }}>
            No terms found.{" "}
            <Link to="/staff/timetable/terms">Create a term and import a workbook first.</Link>
          </p>
        ) : (
          <div className="form-grid">
            <div className="field">
              <label htmlFor="gen-term">Academic Term</label>
              <select
                id="gen-term"
                className="select"
                value={selectedTermId ?? ""}
                onChange={(e) => {
                  const id = Number(e.target.value);
                  setSelectedTermId(id);
                  setSavedTermId(id);
                  setActiveJobId(null);
                  setCompareAId(null);
                  setCompareBId(null);
                }}
              >
                {terms.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name} ({t.academic_year || t.semester || "Term"})
                  </option>
                ))}
              </select>
            </div>

            <div className="field">
              <label htmlFor="gen-time-limit">Time Limit (seconds)</label>
              <input
                id="gen-time-limit"
                type="number"
                min={5}
                max={600}
                className="input"
                value={timeLimit}
                onChange={(e) => setTimeLimit(e.target.value)}
              />
            </div>

            <div className="field">
              <label htmlFor="gen-seed">Optional Seed (blank = auto)</label>
              <input
                id="gen-seed"
                type="number"
                className="input"
                placeholder="Auto seed"
                value={seedInput}
                onChange={(e) => setSeedInput(e.target.value)}
              />
            </div>

            <div className="row" style={{ alignSelf: "end" }}>
              <button
                type="button"
                className="btn btn-primary"
                disabled={
                  !selectedTermId ||
                  generateMutation.isPending ||
                  regenerateMutation.isPending ||
                  isJobActive
                }
                onClick={() => generateMutation.mutate()}
              >
                Generate
              </button>
              <button
                type="button"
                className="btn"
                disabled={
                  !selectedTermId ||
                  generateMutation.isPending ||
                  regenerateMutation.isPending ||
                  isJobActive
                }
                onClick={() => regenerateMutation.mutate()}
              >
                Regenerate (Fresh Seed)
              </button>
            </div>
          </div>
        )}

        {/* Active Job Polling Banner */}
        {activeJobId && (
          <div
            style={{
              marginTop: 16,
              padding: 14,
              borderRadius: 6,
              border: "1px solid var(--border)",
              background: "var(--surface-alt)",
            }}
            data-testid="job-status-panel"
          >
            <div className="row" style={{ justifyContent: "space-between" }}>
              <div className="row">
                <strong>Job #{activeJobId}</strong>
                {activeJob ? (
                  <span className={`badge ${jobBadgeClass(activeJob.status)}`}>
                    {activeJob.status}
                  </span>
                ) : (
                  <span className="badge badge-neutral">loading</span>
                )}
                {activeJob?.seed !== null && activeJob?.seed !== undefined && (
                  <span style={{ fontSize: "0.84rem", color: "var(--text-muted)" }}>
                    Seed: {activeJob.seed}
                  </span>
                )}
              </div>

              <div className="row">
                {isJobActive && (
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    disabled={cancelMutation.isPending}
                    onClick={() => cancelMutation.mutate(activeJobId)}
                  >
                    Cancel Job
                  </button>
                )}
                {activeJob?.status === "done" && activeJob.version_id && (
                  <Link
                    to={`/staff/timetable/versions/${activeJob.version_id}`}
                    className="btn btn-primary btn-sm"
                  >
                    Open Version #{activeJob.version_id}
                  </Link>
                )}
              </div>
            </div>

            {activeJob?.error_message && (
              <div className="alert alert-error" style={{ marginTop: 10, marginBottom: 0 }}>
                {activeJob.error_message}
              </div>
            )}
            {activeJob?.diagnostics && activeJob.diagnostics.length > 0 && (
              <ul style={{ margin: "10px 0 0", paddingLeft: 18, fontSize: "0.86rem" }}>
                {activeJob.diagnostics.map((d, idx) => (
                  <li key={idx}>{d}</li>
                ))}
              </ul>
            )}
          </div>
        )}
      </section>

      {/* Versions List */}
      <section className="card" aria-labelledby="versions-list-heading">
        <div className="card-header">
          <h2 id="versions-list-heading" className="card-title">
            Timetable Versions ({versionList.length} / 10 max)
          </h2>
        </div>

        {versionsQuery.isLoading && (
          <p style={{ color: "var(--text-muted)" }}>Loading versions...</p>
        )}
        {!versionsQuery.isLoading && versionList.length === 0 && (
          <p style={{ color: "var(--text-muted)" }}>
            No class timetable versions generated for this term yet. Click{" "}
            <strong>Generate</strong> above to run the solver.
          </p>
        )}

        {versionList.length > 0 && (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Version</th>
                  <th>Status</th>
                  <th>Seed</th>
                  <th>Solver Status</th>
                  <th>Objective</th>
                  <th>Violations</th>
                  <th>Key Metrics</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {versionList.map((v) => {
                  const detail = detailById.get(v.id);
                  const violationsCount = detail ? detail.violations.length : null;
                  return (
                    <tr key={v.id}>
                      <td>
                        <strong>v{v.version_number}</strong>
                        {v.manually_edited && (
                          <span
                            className="badge badge-warning"
                            style={{ marginLeft: 6 }}
                          >
                            edited
                          </span>
                        )}
                      </td>
                      <td>
                        <span
                          className={`badge ${
                            v.status === "published" ? "badge-success" : "badge-neutral"
                          }`}
                        >
                          {v.status}
                        </span>
                      </td>
                      <td>{v.seed ?? "—"}</td>
                      <td>{v.solver_status}</td>
                      <td>{v.objective_value !== null ? v.objective_value : "—"}</td>
                      <td>
                        {violationsCount === null ? (
                          <span style={{ color: "var(--text-muted)" }}>…</span>
                        ) : (
                          <span
                            className={`badge ${
                              violationsCount === 0 ? "badge-success" : "badge-danger"
                            }`}
                          >
                            {violationsCount} violations
                          </span>
                        )}
                      </td>
                      <td style={{ fontSize: "0.82rem", color: "var(--text-muted)" }}>
                        {detail ? (
                          <>
                            Gaps: <strong>{detail.metrics.total_gaps ?? 0}</strong> · Long days:{" "}
                            <strong>{detail.metrics.group_days_over_8_periods ?? 0}</strong> ·
                            Multi-room:{" "}
                            <strong>
                              {detail.metrics.sections_using_more_than_one_room ?? 0}
                            </strong>
                          </>
                        ) : (
                          "Loading metrics…"
                        )}
                      </td>
                      <td>
                        <Link
                          to={`/staff/timetable/versions/${v.id}`}
                          className="btn btn-sm btn-primary"
                        >
                          Open
                        </Link>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Compare Two Versions */}
      {versionList.length >= 2 && (
        <section className="card" aria-labelledby="compare-versions-heading">
          <div className="card-header">
            <h2 id="compare-versions-heading" className="card-title">
              Compare Two Versions
            </h2>
          </div>

          <div className="form-grid" style={{ marginBottom: 14 }}>
            <div className="field">
              <label htmlFor="compare-a">Version A</label>
              <select
                id="compare-a"
                className="select"
                value={compareAId ?? ""}
                onChange={(e) => setCompareAId(Number(e.target.value))}
              >
                {versionList.map((v) => (
                  <option key={v.id} value={v.id}>
                    v{v.version_number} ({v.status}, seed {v.seed ?? "—"})
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="compare-b">Version B</label>
              <select
                id="compare-b"
                className="select"
                value={compareBId ?? ""}
                onChange={(e) => setCompareBId(Number(e.target.value))}
              >
                {versionList.map((v) => (
                  <option key={v.id} value={v.id}>
                    v{v.version_number} ({v.status}, seed {v.seed ?? "—"})
                  </option>
                ))}
              </select>
            </div>
          </div>

          {compareAId === compareBId && (
            <p style={{ color: "var(--text-muted)" }}>
              Select two different versions to compare placements and metrics.
            </p>
          )}

          {comparison && detailA && detailB && (
            <div data-testid="version-comparison-panel">
              <div className="stat-grid">
                <div className="stat-box">
                  <div className="stat-label">Changed Placements</div>
                  <div className="stat-value">
                    {comparison.changedPlacements} / {comparison.totalPlacements} (
                    {comparison.changedPct}%)
                  </div>
                </div>
                <div className="stat-box">
                  <div className="stat-label">Long Days (&gt;8 periods)</div>
                  <div className="stat-value">
                    v{detailA.version_number}: {comparison.longDaysA} vs v{detailB.version_number}:{" "}
                    {comparison.longDaysB}
                  </div>
                </div>
                <div className="stat-box">
                  <div className="stat-label">Multi-Room Sections</div>
                  <div className="stat-value">
                    v{detailA.version_number}: {comparison.multiRoomA} vs v{detailB.version_number}:{" "}
                    {comparison.multiRoomB}
                  </div>
                </div>
                <div className="stat-box">
                  <div className="stat-label">Total Gaps</div>
                  <div className="stat-value">
                    v{detailA.version_number}: {comparison.gapsA} vs v{detailB.version_number}:{" "}
                    {comparison.gapsB}
                  </div>
                </div>
              </div>

              {comparison.roomRows.length > 0 && (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Section</th>
                        <th>v{detailA.version_number} Rooms</th>
                        <th>v{detailB.version_number} Rooms</th>
                      </tr>
                    </thead>
                    <tbody>
                      {comparison.roomRows.map((row) => (
                        <tr key={row.section}>
                          <td>
                            <strong>{row.section}</strong>
                          </td>
                          <td>
                            {row.roomsA} ({row.countA})
                          </td>
                          <td>
                            {row.roomsB} ({row.countB})
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
