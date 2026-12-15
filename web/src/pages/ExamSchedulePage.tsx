import React, { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, VersionDetail } from "../api/client";
import { triggerBlobDownload } from "../utils/download";
import { getSavedTermId, setSavedTermId } from "../utils/termStorage";

const SAMPLE_EXAM_SETUP = JSON.stringify(
  {
    exam_days: ["Day 1", "Day 2", "Day 3", "Day 4", "Day 5"],
    slots: [
      { code: "AM", label: "Morning (2:30-5:30 EC)", sort_order: 1 },
      { code: "PM", label: "Afternoon (8:00-11:00 EC)", sort_order: 2 },
    ],
    invigilators: [
      { name: "Invigilator 1", available_days: ["Day 1", "Day 2", "Day 3", "Day 4", "Day 5"] },
      { name: "Invigilator 2", available_days: ["Day 1", "Day 2", "Day 3", "Day 4", "Day 5"] },
    ],
    exams: [
      {
        code: "EX-01",
        course_code: "COMP101",
        course_name: "Introduction to Computing",
        section_codes: ["CS1A"],
        common_group: "",
        invigilators: ["Invigilator 1"],
        min_capacity: 30,
      },
    ],
  },
  null,
  2
);

export function ExamSchedulePage({ pollIntervalMs = 1000 }: { pollIntervalMs?: number }) {
  const queryClient = useQueryClient();
  const [selectedTermId, setSelectedTermId] = useState<number | null>(() => getSavedTermId());
  const [timeLimit, setTimeLimit] = useState("60");
  const [setupJson, setSetupJson] = useState(SAMPLE_EXAM_SETUP);
  const [showSetup, setShowSetup] = useState(false);
  const [activeJobId, setActiveJobId] = useState<number | null>(null);
  const [banner, setBanner] = useState<{ kind: "success" | "error"; text: string } | null>(null);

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
    queryKey: ["timetable", "versions", selectedTermId, "exam"],
    queryFn: () => api.listVersions(selectedTermId!, "exam"),
    enabled: Boolean(selectedTermId),
  });

  const versionList = versionsQuery.data ?? [];

  const detailQueries = useQueries({
    queries: versionList.map((v) => ({
      queryKey: ["timetable", "version", v.id],
      queryFn: () => api.getVersion(v.id),
      staleTime: 10_000,
    })),
  });

  const detailById = useMemo(() => {
    const m = new Map<number, VersionDetail>();
    versionList.forEach((v, idx) => {
      const d = detailQueries[idx]?.data;
      if (d) m.set(v.id, d);
    });
    return m;
  }, [versionList, detailQueries]);

  const jobQuery = useQuery({
    queryKey: ["timetable", "job", activeJobId],
    queryFn: () => api.getJob(activeJobId!),
    enabled: Boolean(activeJobId),
    refetchInterval: (q) => {
      const st = q.state.data?.status;
      if (!st || st === "queued" || st === "running") return pollIntervalMs;
      return false;
    },
  });

  useEffect(() => {
    const st = jobQuery.data?.status;
    if (st === "done" || st === "failed" || st === "cancelled") {
      queryClient.invalidateQueries({
        queryKey: ["timetable", "versions", selectedTermId, "exam"],
      });
    }
  }, [jobQuery.data?.status, queryClient, selectedTermId]);

  const setupMutation = useMutation({
    mutationFn: () => {
      const parsed = JSON.parse(setupJson);
      return api.setupExams(selectedTermId!, parsed);
    },
    onSuccess: (res) => {
      setBanner({
        kind: "success",
        text: `Saved exam setup for term #${res.term_id}: ${res.exams} exam(s), ${res.slots} slot(s).`,
      });
    },
    onError: (err) => {
      setBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : err instanceof Error ? err.message : "Invalid exam setup JSON.",
      });
    },
  });

  const generateMutation = useMutation({
    mutationFn: () => api.startExamGeneration(selectedTermId!, Number(timeLimit) || 60),
    onSuccess: (res) => {
      setBanner(null);
      setActiveJobId(res.job_id);
    },
    onError: (err) => {
      setBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Failed to start exam generation.",
      });
    },
  });

  const cancelMutation = useMutation({
    mutationFn: (jobId: number) => api.cancelJob(jobId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["timetable", "job", activeJobId] });
    },
  });

  const handleExport = async (versionId: number, versionNumber: number, format: "pdf" | "excel") => {
    setBanner(null);
    try {
      const blob =
        format === "pdf"
          ? await api.exportExamPdf(versionId)
          : await api.exportExamExcel(versionId);
      triggerBlobDownload(
        blob,
        `exam_timetable_v${versionNumber}.${format === "pdf" ? "pdf" : "xlsx"}`
      );
      setBanner({ kind: "success", text: `Exam ${format.toUpperCase()} downloaded.` });
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : `Failed to export exam ${format.toUpperCase()}.`,
      });
    }
  };

  const terms = termsQuery.data ?? [];
  const activeJob = jobQuery.data;
  const isJobActive = activeJob?.status === "queued" || activeJob?.status === "running";

  return (
    <div>
      <h1 className="page-title">Exam Schedule</h1>
      <p className="page-subtitle">
        Configure exam slots and invigilators on a term, generate conflict-free exam schedules, and
        export exam PDF/Excel documents.
      </p>

      <div className="alert alert-info">
        <strong>Documented scope limitation:</strong> Exams are scheduled per section; individual
        students enrolled in courses across multiple sections are not tracked.
      </div>

      {banner && (
        <div
          className={`alert ${banner.kind === "success" ? "alert-success" : "alert-error"}`}
          role={banner.kind === "error" ? "alert" : "status"}
        >
          {banner.text}
        </div>
      )}

      {/* Exam Controls */}
      <section className="card" aria-labelledby="exam-controls-heading">
        <div className="card-header">
          <h2 id="exam-controls-heading" className="card-title">
            Exam Schedule Solver
          </h2>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => setShowSetup((v) => !v)}
          >
            {showSetup ? "Hide Exam Setup JSON" : "Configure Exam Setup"}
          </button>
        </div>

        {terms.length === 0 ? (
          <p style={{ color: "var(--text-muted)" }}>
            No terms found.{" "}
            <Link to="/staff/timetable/terms">Create a term and import a workbook first.</Link>
          </p>
        ) : (
          <div className="form-grid">
            <div className="field">
              <label htmlFor="exam-term">Academic Term</label>
              <select
                id="exam-term"
                className="select"
                value={selectedTermId ?? ""}
                onChange={(e) => {
                  const id = Number(e.target.value);
                  setSelectedTermId(id);
                  setSavedTermId(id);
                  setActiveJobId(null);
                }}
              >
                {terms.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                  </option>
                ))}
              </select>
            </div>

            <div className="field">
              <label htmlFor="exam-time-limit">Time Limit (seconds)</label>
              <input
                id="exam-time-limit"
                type="number"
                min={5}
                max={600}
                className="input"
                value={timeLimit}
                onChange={(e) => setTimeLimit(e.target.value)}
              />
            </div>

            <div className="row" style={{ alignSelf: "end" }}>
              <button
                type="button"
                className="btn btn-primary"
                disabled={!selectedTermId || generateMutation.isPending || isJobActive}
                onClick={() => generateMutation.mutate()}
              >
                Generate Exam Schedule
              </button>
            </div>
          </div>
        )}

        {showSetup && selectedTermId && (
          <div style={{ marginTop: 16, borderTop: "1px solid var(--border)", paddingTop: 14 }}>
            <div className="field">
              <label htmlFor="exam-setup-json">Exam Setup Payload (JSON)</label>
              <textarea
                id="exam-setup-json"
                className="input"
                rows={12}
                style={{ fontFamily: "monospace", fontSize: "0.82rem" }}
                value={setupJson}
                onChange={(e) => setSetupJson(e.target.value)}
              />
            </div>
            <div className="row" style={{ marginTop: 10 }}>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={setupMutation.isPending}
                onClick={() => setupMutation.mutate()}
              >
                {setupMutation.isPending ? "Saving..." : "Save Exam Setup"}
              </button>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setSetupJson(SAMPLE_EXAM_SETUP)}
              >
                Reset Sample
              </button>
            </div>
          </div>
        )}

        {activeJobId && (
          <div
            style={{
              marginTop: 16,
              padding: 14,
              borderRadius: 6,
              border: "1px solid var(--border)",
              background: "var(--surface-alt)",
            }}
            data-testid="exam-job-panel"
          >
            <div className="row" style={{ justifyContent: "space-between" }}>
              <div className="row">
                <strong>Exam Job #{activeJobId}</strong>
                <span className="badge badge-primary">{activeJob?.status ?? "loading"}</span>
              </div>
              <div className="row">
                {isJobActive && (
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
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
                    Open Exam Version
                  </Link>
                )}
              </div>
            </div>
            {activeJob?.error_message && (
              <div className="alert alert-error" style={{ marginTop: 10, marginBottom: 0 }}>
                {activeJob.error_message}
              </div>
            )}
          </div>
        )}
      </section>

      {/* Exam Versions Table */}
      <section className="card" aria-labelledby="exam-versions-heading">
        <div className="card-header">
          <h2 id="exam-versions-heading" className="card-title">
            Exam Schedule Versions ({versionList.length} / 10 max)
          </h2>
        </div>

        {versionsQuery.isLoading && (
          <p style={{ color: "var(--text-muted)" }}>Loading exam versions...</p>
        )}
        {!versionsQuery.isLoading && versionList.length === 0 && (
          <p style={{ color: "var(--text-muted)" }}>
            No exam schedule versions generated for this term yet.
          </p>
        )}

        {versionList.length > 0 && (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Version</th>
                  <th>Status</th>
                  <th>Solver Status</th>
                  <th>Violations</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {versionList.map((v) => {
                  const detail = detailById.get(v.id);
                  const violationsCount = detail ? detail.violations.length : null;
                  const blocked = violationsCount !== null && violationsCount > 0;
                  return (
                    <tr key={v.id}>
                      <td>
                        <strong>v{v.version_number}</strong>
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
                      <td>{v.solver_status}</td>
                      <td>
                        {violationsCount === null ? (
                          "…"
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
                      <td>
                        <div className="row">
                          <Link
                            to={`/staff/timetable/versions/${v.id}`}
                            className="btn btn-sm btn-primary"
                          >
                            Open
                          </Link>
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={blocked}
                            title={
                              blocked
                                ? `Export disabled while ${violationsCount} violation(s) exist.`
                                : undefined
                            }
                            onClick={() => handleExport(v.id, v.version_number, "pdf")}
                          >
                            Export PDF
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={blocked}
                            title={
                              blocked
                                ? `Export disabled while ${violationsCount} violation(s) exist.`
                                : undefined
                            }
                            onClick={() => handleExport(v.id, v.version_number, "excel")}
                          >
                            Export Excel
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
