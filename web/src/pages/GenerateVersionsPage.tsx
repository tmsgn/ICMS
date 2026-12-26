import React, { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  GitCompareArrows,
  Play,
  RefreshCw,
  SlidersHorizontal,
  XCircle,
} from "lucide-react";
import {
  api,
  ApiError,
  ClassPlacement,
  JobStatusResponse,
  VersionDetail,
} from "../api/client";
import { GettingStartedGuide } from "../components/GettingStartedGuide";
import { EmptyState, HelpTip, useDocumentTitle } from "../components/ui";
import { getSavedTermId, setSavedTermId } from "../utils/termStorage";
import { formatSolverQuality } from "../utils/solverQuality";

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

function qualityLabel(solverStatus: string): string {
  return formatSolverQuality(solverStatus).label;
}

function deltaLabel(a: number, b: number, vB: number): string {
  const diff = a - b;
  if (diff === 0) return `Same as v${vB}`;
  return diff < 0 ? `${Math.abs(diff)} fewer vs v${vB}` : `${diff} more vs v${vB}`;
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
  useDocumentTitle("Generate & Versions");

  const queryClient = useQueryClient();
  const [selectedTermId, setSelectedTermId] = useState<number | null>(() => getSavedTermId());
  const [timeLimit, setTimeLimit] = useState("60");
  const [timeLimitEdited, setTimeLimitEdited] = useState(false);
  const [seedInput, setSeedInput] = useState("");
  const [activeJobId, setActiveJobId] = useState<number | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [compareAId, setCompareAId] = useState<number | null>(null);
  const [compareBId, setCompareBId] = useState<number | null>(null);
  const generateLockRef = useRef(false);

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

  const settingsQuery = useQuery({
    queryKey: ["timetable", "settings", selectedTermId],
    queryFn: () => api.getTermSettings(selectedTermId!),
    enabled: Boolean(selectedTermId),
  });

  useEffect(() => {
    if (settingsQuery.data && !timeLimitEdited) {
      setTimeLimit(String(settingsQuery.data.settings.solver_time_limit_seconds));
    }
  }, [settingsQuery.data?.term_id, settingsQuery.data?.settings.solver_time_limit_seconds, timeLimitEdited]);

  const versionsQuery = useQuery({
    queryKey: ["timetable", "versions", selectedTermId, "class"],
    queryFn: () => api.listVersions(selectedTermId!, "class"),
    enabled: Boolean(selectedTermId),
  });

  const versionList = versionsQuery.data ?? [];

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

  const compareAQuery = useQuery({
    queryKey: ["timetable", "version", compareAId],
    queryFn: () => api.getVersion(compareAId!),
    enabled: Boolean(compareAId && compareBId && compareAId !== compareBId),
    staleTime: 10_000,
  });

  const compareBQuery = useQuery({
    queryKey: ["timetable", "version", compareBId],
    queryFn: () => api.getVersion(compareBId!),
    enabled: Boolean(compareAId && compareBId && compareAId !== compareBId),
    staleTime: 10_000,
  });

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

  useEffect(() => {
    const st = jobQuery.data?.status;
    if (st === "done" || st === "failed" || st === "cancelled") {
      generateLockRef.current = false;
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
      generateLockRef.current = false;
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
      generateLockRef.current = false;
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

  const handleGenerateClick = () => {
    if (
      !selectedTermId ||
      generateLockRef.current ||
      generateMutation.isPending ||
      regenerateMutation.isPending ||
      isJobActive
    ) {
      return;
    }
    generateLockRef.current = true;
    generateMutation.mutate();
  };

  const handleRegenerateClick = () => {
    if (
      !selectedTermId ||
      generateLockRef.current ||
      generateMutation.isPending ||
      regenerateMutation.isPending ||
      isJobActive
    ) {
      return;
    }
    generateLockRef.current = true;
    regenerateMutation.mutate();
  };

  const detailA = compareAQuery.data;
  const detailB = compareBQuery.data;
  const comparison =
    detailA && detailB && detailA.id !== detailB.id
      ? computeVersionComparison(detailA, detailB)
      : null;

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Generate &amp; Versions</h1>
          <p className="page-subtitle">
            Run background timetable generation, compare up to 10 saved versions per term, and open
            any version to inspect, adjust, export, or publish
          </p>
        </div>
      </div>

      <GettingStartedGuide
        flow="class"
        termId={selectedTermId}
        activeJob={activeJob ?? null}
      />

      {/* Generator Command Strip */}
      <section className="card" aria-labelledby="generate-controls-heading">
        <div className="card-header">
          <div>
            <h2 id="generate-controls-heading" className="card-title">
              Class Timetable Generator
            </h2>
            <p className="card-desc">
              Use Regenerate to explore an alternative layout with a fresh random seed
            </p>
          </div>
          <Link to="/staff/timetable/settings" className="btn btn-sm">
            Solver Settings
          </Link>
        </div>

        {actionError && (
          <div className="alert alert-error" role="alert">
            <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
            <div className="alert-body">{actionError}</div>
          </div>
        )}

        {terms.length === 0 ? (
          <EmptyState
            icon={<SlidersHorizontal size={18} strokeWidth={1.5} />}
            title="No academic terms yet"
            description="Create a term and import a timetable workbook before generating schedules."
            action={
              <Link to="/staff/timetable/terms" className="btn btn-primary btn-sm">
                Go to Terms &amp; Imports
              </Link>
            }
          />
        ) : (
          <div className="stack" style={{ gap: 16 }}>
            <div className="field">
              <label htmlFor="gen-term">Academic Term</label>
              <select
                id="gen-term"
                className="select"
                value={selectedTermId ?? ""}
                onChange={(e) => {
                  const id = Number(e.target.value);
                  generateLockRef.current = false;
                  setSelectedTermId(id);
                  setSavedTermId(id);
                  setTimeLimitEdited(false);
                  setActiveJobId(null);
                  setCompareAId(null);
                  setCompareBId(null);
                }}
              >
                {terms.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                    {t.faculty_name || t.faculty_code ? ` — ${t.faculty_name || t.faculty_code}` : ""} (
                    {t.academic_year || t.semester || "Term"})
                  </option>
                ))}
              </select>
            </div>

            <div className="form-grid form-grid-2" style={{ alignItems: "start" }}>
              <div className="field">
                <div className="label-row">
                  <label htmlFor="gen-time-limit">Time Limit (seconds)</label>
                  <HelpTip
                    label="Time Limit"
                    text="Maximum time the scheduler spends searching for a lower-penalty layout. Larger faculties typically need 20–60 seconds."
                  />
                </div>
                <input
                  id="gen-time-limit"
                  type="number"
                  inputMode="numeric"
                  min={5}
                  max={600}
                  className="input mono"
                  value={timeLimit}
                  onChange={(e) => {
                    setTimeLimitEdited(true);
                    setTimeLimit(e.target.value);
                  }}
                />
                <span className="field-hint">
                  How long the solver searches — higher gives cleaner layouts.
                </span>
              </div>

              <div className="field">
                <div className="label-row">
                  <label htmlFor="gen-seed">Random Seed (optional)</label>
                  <HelpTip
                    label="Random Seed"
                    text="Leave blank to pick a fresh seed automatically, or enter a number to reproduce a previous layout."
                  />
                </div>
                <input
                  id="gen-seed"
                  type="number"
                  inputMode="numeric"
                  className="input mono"
                  placeholder="Auto"
                  value={seedInput}
                  onChange={(e) => setSeedInput(e.target.value)}
                />
                <span className="field-hint">
                  Leave blank for a new layout, or reuse a saved seed.
                </span>
              </div>
            </div>

            <div
              className="row"
              style={{
                paddingTop: 14,
                borderTop: "1px solid var(--border)",
                gap: 10,
              }}
            >
              <button
                type="button"
                className="btn btn-primary"
                data-guide-target="generate-class-btn"
                disabled={
                  !selectedTermId ||
                  generateMutation.isPending ||
                  regenerateMutation.isPending ||
                  isJobActive
                }
                onClick={handleGenerateClick}
              >
                <Play size={15} strokeWidth={1.5} aria-hidden="true" />
                <span>Generate</span>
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
                onClick={handleRegenerateClick}
              >
                <RefreshCw size={15} strokeWidth={1.5} aria-hidden="true" />
                <span>Regenerate</span>
              </button>
            </div>
          </div>
        )}

        {/* Active Job Progress Strip */}
        {activeJobId && (
          <div
            className="job-strip"
            data-testid="job-status-panel"
            data-guide-target="job-status-strip"
            role="status"
            aria-live="polite"
          >
            <div className="row" style={{ justifyContent: "space-between" }}>
              <div className="row">
                <strong className="mono">Job #{activeJobId}</strong>
                {activeJob ? (
                  <span className={`badge ${jobBadgeClass(activeJob.status)}`}>
                    {activeJob.status}
                  </span>
                ) : (
                  <span className="badge badge-neutral">starting</span>
                )}
                {activeJob?.seed !== null && activeJob?.seed !== undefined && (
                  <span
                    className="mono"
                    style={{ fontSize: "0.8125rem", color: "var(--text-secondary)" }}
                  >
                    Seed {activeJob.seed}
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
                    <XCircle size={14} strokeWidth={1.5} aria-hidden="true" />
                    <span>Cancel Job</span>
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

            {activeJob?.status === "done" && activeJob.completeness && (
              <div
                className="summary-ribbon"
                style={{ marginTop: 14, marginBottom: 0, boxShadow: "none" }}
                data-testid="generation-completeness"
              >
                <div className="summary-ribbon-item">
                  <div className="summary-ribbon-label">Scheduled Sessions</div>
                  <div className="summary-ribbon-value">
                    {activeJob.completeness.scheduled_sessions} /{" "}
                    {activeJob.completeness.required_sessions}
                  </div>
                </div>
                <div className="summary-ribbon-item">
                  <div className="summary-ribbon-label">Scheduled Periods</div>
                  <div className="summary-ribbon-value">
                    {activeJob.completeness.scheduled_periods} /{" "}
                    {activeJob.completeness.required_periods}
                  </div>
                </div>
                <div className="summary-ribbon-item">
                  <div className="summary-ribbon-label">Unplaced Sessions</div>
                  <div className="summary-ribbon-value">
                    <span
                      className={`badge ${
                        activeJob.completeness.unplaced_sessions === 0
                          ? "badge-success"
                          : "badge-danger"
                      }`}
                    >
                      {activeJob.completeness.unplaced_sessions} unplaced
                    </span>
                  </div>
                </div>
              </div>
            )}

            {(() => {
              const errNorm = (activeJob?.error_message || "").trim().toLowerCase();
              const uniqueDiags = (activeJob?.diagnostics ?? []).filter(
                (d) => !errNorm || d.trim().toLowerCase() !== errNorm
              );
              const hasErr = Boolean(activeJob?.error_message);
              const hasDiags = uniqueDiags.length > 0;
              if (!hasErr && !hasDiags) return null;
              return (
                <div
                  className={`alert alert-error${hasDiags ? " diagnostics-alert" : ""}`}
                  role="alert"
                  data-testid={hasDiags ? "job-diagnostics-list" : undefined}
                  data-guide-target="job-diagnostics"
                  style={{ marginTop: 12, marginBottom: 0 }}
                >
                  <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
                  <div className="alert-body">
                    {hasErr && (
                      <strong style={{ display: "block", marginBottom: hasDiags ? 6 : 0 }}>
                        {activeJob!.error_message}
                      </strong>
                    )}
                    {hasDiags && (
                      <>
                        <strong style={{ display: "block", marginBottom: 6 }}>
                          Blocking issues / solver diagnostics ({uniqueDiags.length})
                        </strong>
                        <ul className="diagnostics-list">
                          {uniqueDiags.map((d, idx) => (
                            <li key={idx}>{d}</li>
                          ))}
                        </ul>
                      </>
                    )}
                  </div>
                </div>
              );
            })()}
          </div>
        )}
      </section>

      {/* Saved Versions Ledger */}
      <section className="card" aria-labelledby="versions-list-heading">
        <div className="card-header">
          <div>
            <h2 id="versions-list-heading" className="card-title">
              Saved Versions ({versionList.length} / 10 max)
            </h2>
            <p className="card-desc">
              Each Generate run saves a separate draft version you can compare, edit, or publish.
              Published versions are always protected when the 10-version cap trims older drafts.
            </p>
          </div>
        </div>

        {versionsQuery.isLoading && (
          <p style={{ color: "var(--text-muted)", margin: 0 }}>Loading versions…</p>
        )}
        {!versionsQuery.isLoading && versionList.length === 0 && (
          <EmptyState
            icon={<SlidersHorizontal size={18} strokeWidth={1.5} />}
            title="No timetable versions yet"
            description="Click Generate above to create your first class schedule for this term."
          />
        )}

        {versionList.length > 0 && (
          <div className="table-wrap">
            <table className="data-table data-table-compact">
              <thead>
                <tr>
                  <th style={{ paddingLeft: 10, paddingRight: 8 }}>Version</th>
                  <th style={{ paddingLeft: 8, paddingRight: 8 }}>Status</th>
                  <th style={{ paddingLeft: 8, paddingRight: 8 }}>
                    <span className="th-inline">
                      Quality
                      <HelpTip
                        label="Schedule Quality"
                        text="Optimal means the best possible score was proven; Feasible means a valid zero-clash schedule was found within the time limit."
                      />
                    </span>
                  </th>
                  <th className="num" style={{ paddingLeft: 8, paddingRight: 8 }}>
                    <span className="th-inline">
                      Penalty
                      <HelpTip
                        label="Penalty Score"
                        text="Lower is better. Reflects soft preferences such as fewer idle periods and fewer room changes."
                      />
                    </span>
                  </th>
                  <th style={{ paddingLeft: 8, paddingRight: 8, whiteSpace: "normal", lineHeight: 1.25 }}>
                    Rule checks
                  </th>
                  <th className="num" style={{ paddingLeft: 8, paddingRight: 8 }}>
                    <span className="th-inline">
                      Placed
                      <HelpTip
                        label="Completeness"
                        text="Scheduled sessions versus total required sessions (with unplaced count if any)."
                      />
                    </span>
                  </th>
                  <th
                    className="num"
                    style={{ paddingLeft: 8, paddingRight: 8, whiteSpace: "normal", lineHeight: 1.25 }}
                  >
                    <span className="th-inline" style={{ whiteSpace: "normal", justifyContent: "flex-end", textAlign: "right" }}>
                      Idle periods
                      <HelpTip
                        label="Idle Periods"
                        text="Total empty teaching periods between classes for a student group on the same day."
                      />
                    </span>
                  </th>
                  <th
                    className="num"
                    style={{ paddingLeft: 8, paddingRight: 8, whiteSpace: "normal", lineHeight: 1.25 }}
                  >
                    <span className="th-inline" style={{ whiteSpace: "normal", justifyContent: "flex-end", textAlign: "right" }}>
                      Days &gt;8
                      <HelpTip
                        label="Days over 8 periods"
                        text="Number of student group days with more than 8 teaching periods."
                      />
                    </span>
                  </th>
                  <th
                    className="num"
                    style={{ paddingLeft: 8, paddingRight: 8, whiteSpace: "normal", lineHeight: 1.25 }}
                  >
                    <span className="th-inline" style={{ whiteSpace: "normal", justifyContent: "flex-end", textAlign: "right" }}>
                      Room changes
                      <HelpTip
                        label="Room Changes"
                        text="Number of sections assigned to more than one lecture room during the week."
                      />
                    </span>
                  </th>
                  <th style={{ paddingLeft: 8, paddingRight: 10, textAlign: "right" }}>Action</th>
                </tr>
              </thead>
              <tbody>
                {versionList.map((v) => {
                  const vCount = v.violations_count ?? 0;
                  const m = v.metrics ?? {};
                  return (
                    <tr key={v.id}>
                      <td style={{ paddingLeft: 10, paddingRight: 8 }}>
                        <div className="row" style={{ gap: 6, flexWrap: "nowrap" }}>
                          <span style={{ fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>
                            v{v.version_number}
                          </span>
                          {v.manually_edited && (
                            <span className="badge badge-warning">edited</span>
                          )}
                        </div>
                        <div
                          className="mono"
                          style={{
                            fontSize: "0.75rem",
                            color: "var(--text-muted)",
                            marginTop: 2,
                            whiteSpace: "nowrap",
                          }}
                        >
                          seed {v.seed ?? "—"}
                        </div>
                      </td>
                      <td style={{ paddingLeft: 8, paddingRight: 8 }}>
                        <span
                          className={`badge ${
                            v.status === "published" ? "badge-success" : "badge-neutral"
                          }`}
                        >
                          {v.status === "published" && <span className="status-dot" />}
                          {v.status}
                        </span>
                      </td>
                      <td
                        style={{ paddingLeft: 8, paddingRight: 8 }}
                        title={formatSolverQuality(v.solver_status).tooltip || undefined}
                      >
                        {qualityLabel(v.solver_status)}
                      </td>
                      <td className="num mono" style={{ paddingLeft: 8, paddingRight: 8 }}>
                        {v.objective_value !== null ? v.objective_value : "—"}
                      </td>
                      <td style={{ paddingLeft: 8, paddingRight: 8 }}>
                        <span
                          className={`badge ${
                            vCount === 0 ? "badge-success" : "badge-danger"
                          }`}
                        >
                          {vCount} {vCount === 1 ? "violation" : "violations"}
                        </span>
                      </td>
                      <td className="num mono" style={{ paddingLeft: 8, paddingRight: 8, whiteSpace: "nowrap" }}>
                        {m.scheduled_sessions !== undefined && m.required_sessions !== undefined ? (
                          <span>
                            {m.scheduled_sessions}/{m.required_sessions}
                            {(m.unplaced_sessions ?? 0) > 0 && (
                              <span
                                className="badge badge-danger"
                                style={{ marginLeft: 6 }}
                              >
                                {m.unplaced_sessions} unplaced
                              </span>
                            )}
                          </span>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="num mono" style={{ paddingLeft: 8, paddingRight: 8 }}>
                        {m.total_gaps !== undefined ? m.total_gaps : "—"}
                      </td>
                      <td className="num mono" style={{ paddingLeft: 8, paddingRight: 8 }}>
                        {m.group_days_over_8_periods !== undefined
                          ? m.group_days_over_8_periods
                          : "—"}
                      </td>
                      <td className="num mono" style={{ paddingLeft: 8, paddingRight: 8 }}>
                        {m.sections_using_more_than_one_room !== undefined
                          ? m.sections_using_more_than_one_room
                          : "—"}
                      </td>
                      <td style={{ paddingLeft: 8, paddingRight: 10, textAlign: "right", whiteSpace: "nowrap" }}>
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
            <div className="row" style={{ gap: 8 }}>
              <GitCompareArrows size={16} strokeWidth={1.5} aria-hidden="true" />
              <h2 id="compare-versions-heading" className="card-title">
                Compare Two Versions
              </h2>
            </div>
          </div>

          <div className="form-grid" style={{ maxWidth: 640, marginBottom: 16 }}>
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
            <p style={{ color: "var(--text-muted)", margin: 0, fontSize: "0.875rem" }}>
              Select two different versions to compare changed sessions and quality metrics.
            </p>
          )}

          {comparison && detailA && detailB && (
            <div data-testid="version-comparison-panel">
              <div className="summary-ribbon" style={{ boxShadow: "none" }}>
                <div className="summary-ribbon-item">
                  <div className="summary-ribbon-label">Changed placements</div>
                  <div className="summary-ribbon-value">
                    {comparison.changedPlacements} / {comparison.totalPlacements}{" "}
                    <span
                      style={{
                        fontSize: "0.875rem",
                        color: "var(--text-muted)",
                        fontWeight: 500,
                      }}
                    >
                      ({comparison.changedPct}%)
                    </span>
                  </div>
                  <div className="summary-ribbon-sub">of total scheduled sessions</div>
                </div>
                <div className="summary-ribbon-item">
                  <div className="summary-ribbon-label">Days &gt;8 periods</div>
                  <div className="summary-ribbon-value">{comparison.longDaysA}</div>
                  <div className="summary-ribbon-sub">
                    {deltaLabel(comparison.longDaysA, comparison.longDaysB, detailB.version_number)}{" "}
                    ({comparison.longDaysB})
                  </div>
                </div>
                <div className="summary-ribbon-item">
                  <div className="summary-ribbon-label">Room changes</div>
                  <div className="summary-ribbon-value">{comparison.multiRoomA}</div>
                  <div className="summary-ribbon-sub">
                    {deltaLabel(comparison.multiRoomA, comparison.multiRoomB, detailB.version_number)}{" "}
                    ({comparison.multiRoomB})
                  </div>
                </div>
                <div className="summary-ribbon-item">
                  <div className="summary-ribbon-label">Idle periods</div>
                  <div className="summary-ribbon-value">{comparison.gapsA}</div>
                  <div className="summary-ribbon-sub">
                    {deltaLabel(comparison.gapsA, comparison.gapsB, detailB.version_number)} (
                    {comparison.gapsB})
                  </div>
                </div>
              </div>

              {comparison.roomRows.length > 0 && (
                <div className="table-wrap" style={{ maxHeight: 340 }}>
                  <table className="data-table data-table-compact">
                    <thead>
                      <tr>
                        <th>Section</th>
                        <th>v{detailA.version_number} rooms</th>
                        <th>v{detailB.version_number} rooms</th>
                      </tr>
                    </thead>
                    <tbody>
                      {comparison.roomRows.map((row) => (
                        <tr key={row.section}>
                          <td style={{ fontWeight: 600 }}>{row.section}</td>
                          <td className="mono">
                            {row.roomsA} ({row.countA})
                          </td>
                          <td className="mono">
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
