import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  FileCheck2,
  FileSpreadsheet,
  Info,
  Sparkles,
  Upload,
} from "lucide-react";
import {
  api,
  ApiError,
  BduExamSheetValidationResponse,
  ExamKind,
  ExamWorkbookPreviewResponse,
} from "../../api/client";
import { formatLocalDateTime } from "../../utils/datetime";
import { triggerBlobDownload } from "../../utils/download";
import { FileDropzone } from "../ui";
import { DeriveOfferingsPanel } from "./DeriveOfferingsPanel";
import type { ExamSlotDraft } from "./types";

export type ImportSubTab = "workbook" | "offerings" | "validate";

interface ExamImportValidateTabProps {
  termId: number;
  examKind?: ExamKind;
  availableSlots?: ExamSlotDraft[];
  subTab: ImportSubTab;
  onSubTabChange: (tab: ImportSubTab) => void;
  onBanner: (banner: { kind: "success" | "error"; text: string } | null) => void;
  onWarnings: (warnings: string[]) => void;
  onPreviewErrorCountChange?: (count: number) => void;
}

const DURATION_OPTIONS = [
  { value: "", label: "Use term default" },
  { value: "60", label: "60 min" },
  { value: "90", label: "90 min (mid-exam)" },
  { value: "120", label: "120 min" },
  { value: "180", label: "180 min (final-exam)" },
];

export function ExamImportValidateTab({
  termId,
  examKind = "mid",
  availableSlots = [],
  subTab,
  onSubTabChange,
  onBanner,
  onWarnings,
  onPreviewErrorCountChange,
}: ExamImportValidateTabProps) {
  const queryClient = useQueryClient();

  const [examFile, setExamFile] = useState<File | null>(null);
  const [examPreview, setExamPreview] = useState<ExamWorkbookPreviewResponse | null>(null);

  const [bduFile, setBduFile] = useState<File | null>(null);
  const [saveBduDraft, setSaveBduDraft] = useState(false);
  const [validateKind, setValidateKind] = useState<ExamKind>(examKind);
  const [validateDuration, setValidateDuration] = useState("");
  const [periodStart, setPeriodStart] = useState("");
  const [periodEnd, setPeriodEnd] = useState("");
  const [bduResult, setBduResult] = useState<BduExamSheetValidationResponse | null>(null);

  const examBatchesQuery = useQuery({
    queryKey: ["timetable", "exams", "import-batches", termId],
    queryFn: () => api.listExamImportBatches(termId),
    enabled: Boolean(termId),
    retry: false,
  });

  const previewExamWorkbookMutation = useMutation({
    mutationFn: (file: File) => api.previewExamWorkbook(termId, file, examKind),
    onSuccess: (res) => {
      setExamPreview(res);
      onPreviewErrorCountChange?.(res.ok ? 0 : res.counts.errors);
      onBanner(null);
      queryClient.invalidateQueries({
        queryKey: ["timetable", "exams", "import-batches", termId],
      });
    },
    onError: (err) => {
      onPreviewErrorCountChange?.(0);
      onBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Failed to preview exam workbook.",
      });
    },
  });

  const confirmExamWorkbookMutation = useMutation({
    mutationFn: (batchId: number) => api.confirmExamWorkbook(termId, batchId, false, examKind),
    onSuccess: (res) => {
      setExamPreview(null);
      setExamFile(null);
      onPreviewErrorCountChange?.(0);
      onWarnings(res.warnings ?? []);
      onBanner({
        kind: "success",
        text: `Imported ${examKind === "final" ? "final" : "mid"} exam workbook: ${res.counts.exams ?? 0} exam(s), ${res.counts.slots ?? 0} slot(s), ${res.counts.days ?? 0} day(s).`,
      });
      queryClient.invalidateQueries({ queryKey: ["timetable", "exams", "setup", termId] });
      queryClient.invalidateQueries({
        queryKey: ["timetable", "exams", "import-batches", termId],
      });
    },
    onError: (err) => {
      onBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Failed to confirm exam workbook.",
      });
    },
  });

  const cancelExamWorkbookMutation = useMutation({
    mutationFn: (batchId: number) => api.cancelExamWorkbook(termId, batchId),
    onSuccess: () => {
      setExamPreview(null);
      onPreviewErrorCountChange?.(0);
      onBanner({ kind: "success", text: "Exam import preview cancelled." });
      queryClient.invalidateQueries({
        queryKey: ["timetable", "exams", "import-batches", termId],
      });
    },
  });

  const validateBduSheetMutation = useMutation({
    mutationFn: ({
      file,
      saveDraft,
      durationMinutes,
      kind,
      pStart,
      pEnd,
    }: {
      file: File;
      saveDraft: boolean;
      durationMinutes?: number;
      kind: ExamKind;
      pStart?: string;
      pEnd?: string;
    }) =>
      api.validateBduExamSheet(
        termId,
        file,
        saveDraft,
        durationMinutes,
        kind,
        pStart,
        pEnd
      ),
    onSuccess: (res) => {
      setBduResult(res);
      onBanner(
        res.ok
          ? { kind: "success", text: `Validated ${res.rows_parsed} exam row(s) with 0 issues.` }
          : {
              kind: "error",
              text: `Checked ${res.rows_parsed} row(s): found ${res.counts.violations} schedule violation(s) and ${res.counts.errors} format error(s).`,
            }
      );
      if (res.draft_version_id) {
        queryClient.invalidateQueries({
          queryKey: ["timetable", "versions", termId, "exam"],
        });
      }
    },
    onError: (err) => {
      onBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Could not validate BDU exam sheet.",
      });
    },
  });

  const handleDownloadExamTemplate = async () => {
    onBanner(null);
    try {
      const blob = await api.downloadExamTemplate();
      triggerBlobDownload(blob, "bdu_exam_template.xlsx");
    } catch (err) {
      onBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Could not download exam template.",
      });
    }
  };

  return (
    <section
      className="card"
      aria-labelledby="exam-import-tools-heading"
      data-testid="exam-import-tools"
      data-guide-target="exam-import-tools"
    >
      <div className="card-header">
        <div>
          <h2 id="exam-import-tools-heading" className="card-title">
            Import &amp; Validate
          </h2>
          <p className="card-desc">
            Import a 4-sheet exam workbook, derive an exam list from class offerings, or audit an existing BDU mid or final exam Excel sheet for clashes, missing rest days, unusual times, and date errors
          </p>
        </div>

        <div className="tabs" role="tablist" aria-label="Import and validation tools">
          <button
            id="subtab-workbook"
            type="button"
            role="tab"
            className="tab-btn"
            aria-selected={subTab === "workbook"}
            aria-controls="subpanel-workbook"
            onClick={() => onSubTabChange("workbook")}
          >
            <FileSpreadsheet size={14} strokeWidth={1.5} aria-hidden="true" />
            <span>Import Exam Workbook</span>
          </button>
          <button
            id="subtab-offerings"
            type="button"
            role="tab"
            className="tab-btn"
            aria-selected={subTab === "offerings"}
            aria-controls="subpanel-offerings"
            onClick={() => onSubTabChange("offerings")}
          >
            <Sparkles size={14} strokeWidth={1.5} aria-hidden="true" />
            <span>Derive from Offerings</span>
          </button>
          <button
            id="subtab-validate"
            type="button"
            role="tab"
            className="tab-btn"
            aria-selected={subTab === "validate"}
            aria-controls="subpanel-validate"
            onClick={() => onSubTabChange("validate")}
          >
            <FileCheck2 size={14} strokeWidth={1.5} aria-hidden="true" />
            <span>Validate BDU Sheet</span>
          </button>
        </div>
      </div>

      {subTab === "workbook" && (
        <div
          id="subpanel-workbook"
          role="tabpanel"
          aria-labelledby="subtab-workbook"
          className="stack"
          style={{ gap: 16 }}
          data-testid="exam-workbook-panel"
        >
          <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 12 }}>
            <span style={{ fontSize: "0.9375rem", color: "var(--text-secondary)", lineHeight: 1.5 }}>
              Upload a 4-sheet workbook (<code>ExamSettings</code>, <code>ExamSlots</code>,{" "}
              <code>ExamDays</code>, <code>Exams</code>). Re-imports update and add without deleting.
            </span>
            <button type="button" className="btn btn-sm" onClick={handleDownloadExamTemplate}>
              <Download size={14} strokeWidth={1.5} aria-hidden="true" />
              <span>Download Exam Template (.xlsx)</span>
            </button>
          </div>

          <FileDropzone
            id="exam-workbook-file"
            label="Exam Workbook (.xlsx)"
            file={examFile}
            onFileChange={(f) => setExamFile(f)}
          />

          <div className="row">
            <button
              type="button"
              className="btn btn-primary"
              disabled={!examFile || previewExamWorkbookMutation.isPending}
              onClick={() => {
                if (examFile) previewExamWorkbookMutation.mutate(examFile);
              }}
            >
              <Upload size={15} strokeWidth={1.5} aria-hidden="true" />
              <span>
                {previewExamWorkbookMutation.isPending
                  ? "Validating workbook…"
                  : "Upload & Preview"}
              </span>
            </button>
          </div>

          {examPreview && (
            <div data-testid="exam-workbook-preview">
              <hr className="card-divider" style={{ marginTop: 4 }} />
              <div className="card-header">
                <h3 className="card-title">Exam Preview — Batch #{examPreview.batch_id}</h3>
                <span className={`badge ${examPreview.ok ? "badge-success" : "badge-danger"}`}>
                  {examPreview.ok ? "Valid — Ready to Confirm" : "Blocked — Fix Errors"}
                </span>
              </div>
              <div className="summary-ribbon" style={{ marginBottom: 16 }}>
                <div className="summary-ribbon-item">
                  <span className="summary-ribbon-label">Exam Days</span>
                  <span className="summary-ribbon-value">{examPreview.counts.days}</span>
                </div>
                <div className="summary-ribbon-item">
                  <span className="summary-ribbon-label">Slots</span>
                  <span className="summary-ribbon-value">{examPreview.counts.slots}</span>
                </div>
                <div className="summary-ribbon-item">
                  <span className="summary-ribbon-label">Exams</span>
                  <span className="summary-ribbon-value">{examPreview.counts.exams}</span>
                </div>
                <div className="summary-ribbon-item">
                  <span className="summary-ribbon-label">Invigilators</span>
                  <span className="summary-ribbon-value">{examPreview.counts.invigilators}</span>
                </div>
                <div className="summary-ribbon-item">
                  <span className="summary-ribbon-label">Errors</span>
                  <span
                    className="summary-ribbon-value"
                    style={{
                      color: examPreview.counts.errors > 0 ? "var(--danger)" : "var(--success)",
                    }}
                  >
                    {examPreview.counts.errors}
                  </span>
                </div>
                <div className="summary-ribbon-item">
                  <span className="summary-ribbon-label">Warnings</span>
                  <span className="summary-ribbon-value">{examPreview.counts.warnings}</span>
                </div>
              </div>

              {examPreview.errors.length > 0 && (
                <div className="alert alert-error" style={{ marginTop: 12 }}>
                  <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
                  <div className="alert-body">
                    <strong>Errors ({examPreview.errors.length})</strong>
                    <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                      {examPreview.errors.slice(0, 20).map((e, i) => (
                        <li key={i}>
                          <span className="mono">{e.sheet}</span> row {e.row}: {e.message}
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>
              )}

              {examPreview.warnings.length > 0 && (
                <div className="alert alert-warning" style={{ marginTop: 12 }}>
                  <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
                  <div className="alert-body">
                    <strong>Warnings ({examPreview.warnings.length})</strong>
                    <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                      {examPreview.warnings.slice(0, 20).map((w, i) => (
                        <li key={i}>
                          <span className="mono">{w.sheet}</span> row {w.row}: {w.message}
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>
              )}

              <div className="row" style={{ marginTop: 14 }}>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={!examPreview.ok || confirmExamWorkbookMutation.isPending}
                  onClick={() => confirmExamWorkbookMutation.mutate(examPreview.batch_id)}
                >
                  <CheckCircle2 size={15} strokeWidth={1.5} aria-hidden="true" />
                  <span>
                    {confirmExamWorkbookMutation.isPending ? "Committing…" : "Confirm Import"}
                  </span>
                </button>
                <button
                  type="button"
                  className="btn"
                  disabled={cancelExamWorkbookMutation.isPending}
                  onClick={() => cancelExamWorkbookMutation.mutate(examPreview.batch_id)}
                >
                  Cancel Preview
                </button>
              </div>
            </div>
          )}

          {(examBatchesQuery.data?.length ?? 0) > 0 && (
            <div>
              <hr className="card-divider" style={{ marginTop: 4 }} />
              <h3 style={{ margin: "0 0 10px", fontSize: "0.9375rem", fontWeight: 600 }}>
                Recent Exam Import History
              </h3>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Batch</th>
                      <th>File</th>
                      <th>Status</th>
                      <th>Exams</th>
                      <th>Recorded</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(examBatchesQuery.data ?? []).slice(0, 6).map((b) => (
                      <tr key={b.batch_id}>
                        <td className="mono">#{b.batch_id}</td>
                        <td>{b.filename}</td>
                        <td>
                          <span
                            className={`badge ${
                              b.status === "committed"
                                ? "badge-success"
                                : b.status === "cancelled"
                                  ? "badge-neutral"
                                  : "badge-warning"
                            }`}
                          >
                            {b.status}
                          </span>
                        </td>
                        <td className="mono">{b.counts.exams ?? 0}</td>
                        <td
                          className="mono"
                          style={{ fontSize: "0.8125rem", color: "var(--text-muted)" }}
                        >
                          {formatLocalDateTime(b.committed_at ?? b.created_at)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {subTab === "offerings" && (
        <div id="subpanel-offerings" role="tabpanel" aria-labelledby="subtab-offerings">
          <DeriveOfferingsPanel
            termId={termId}
            examKind={examKind}
            availableSlots={availableSlots}
            onBanner={onBanner}
            onWarnings={onWarnings}
          />
        </div>
      )}

      {subTab === "validate" && (
        <div
          id="subpanel-validate"
          role="tabpanel"
          aria-labelledby="subtab-validate"
          className="stack"
          style={{ gap: 16 }}
          data-testid="exam-validate-sheet-panel"
        >
          <p style={{ margin: 0, fontSize: "0.9375rem", color: "var(--text-secondary)", lineHeight: 1.5 }}>
            Upload an existing BDU flat mid or final exam schedule (.xlsx with merged Department,
            Year, Sem., and Sec cells) to check room clashes, overlapping times, missing rest days
            (finals), unusual times per year, and dates outside the exam period without modifying
            term data.
          </p>

          <FileDropzone
            id="bdu-sheet-file"
            label="Existing BDU Exam Schedule (.xlsx)"
            file={bduFile}
            onFileChange={(f) => setBduFile(f)}
          />

          <div className="form-grid" style={{ alignItems: "end" }}>
            <div className="field">
              <label htmlFor="bdu-validate-kind">Schedule Type</label>
              <select
                id="bdu-validate-kind"
                className="select"
                value={validateKind}
                onChange={(e) => setValidateKind(e.target.value as ExamKind)}
              >
                <option value="mid">Mid-Exam (90 min default)</option>
                <option value="final">Final Exam (180 min + 1 free day + year usual time)</option>
              </select>
            </div>

            <div className="field">
              <label htmlFor="bdu-validate-duration">Exam Duration for Overlap Check</label>
              <select
                id="bdu-validate-duration"
                className="select"
                value={validateDuration}
                onChange={(e) => setValidateDuration(e.target.value)}
              >
                {DURATION_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="field">
              <label htmlFor="bdu-period-start">Exam Period Start (EC, optional)</label>
              <input
                id="bdu-period-start"
                className="input mono"
                placeholder="e.g. 4/5/2019"
                value={periodStart}
                onChange={(e) => setPeriodStart(e.target.value)}
              />
            </div>

            <div className="field">
              <label htmlFor="bdu-period-end">Exam Period End (EC, optional)</label>
              <input
                id="bdu-period-end"
                className="input mono"
                placeholder="e.g. 17/5/2019"
                value={periodEnd}
                onChange={(e) => setPeriodEnd(e.target.value)}
              />
            </div>
          </div>

          <label className="check-chip" style={{ alignSelf: "flex-start", minHeight: 40 }}>
            <input
              type="checkbox"
              checked={saveBduDraft}
              onChange={(e) => setSaveBduDraft(e.target.checked)}
            />
            <span>Also save as an unverified draft exam version (read-only snapshot)</span>
          </label>

          <div className="row">
            <button
              type="button"
              className="btn btn-primary"
              disabled={!bduFile || validateBduSheetMutation.isPending}
              onClick={() => {
                if (bduFile) {
                  validateBduSheetMutation.mutate({
                    file: bduFile,
                    saveDraft: saveBduDraft,
                    durationMinutes: validateDuration ? Number(validateDuration) : undefined,
                    kind: validateKind,
                    pStart: periodStart.trim() || undefined,
                    pEnd: periodEnd.trim() || undefined,
                  });
                }
              }}
            >
              <FileCheck2 size={15} strokeWidth={1.5} aria-hidden="true" />
              <span>
                {validateBduSheetMutation.isPending ? "Validating sheet…" : "Validate BDU Sheet"}
              </span>
            </button>
          </div>

          {bduResult && (
            <div data-testid="bdu-validation-results">
              <hr className="card-divider" style={{ marginTop: 4 }} />
              <div className="card-header">
                <h3 className="card-title">Validation Report — {bduResult.filename}</h3>
                <div className="row">
                  <span className={`badge ${bduResult.ok ? "badge-success" : "badge-danger"}`}>
                    {bduResult.ok
                      ? "Clean"
                      : `${bduResult.counts.violations} Clash(es) · ${bduResult.counts.errors} Error(s)`}
                  </span>
                  {bduResult.draft_version_id && (
                    <Link
                      to={`/staff/timetable/versions/${bduResult.draft_version_id}`}
                      className="btn btn-sm btn-primary"
                    >
                      Open Draft Version
                    </Link>
                  )}
                </div>
              </div>

              <div className="summary-ribbon" style={{ marginBottom: 16 }}>
                <div className="summary-ribbon-item">
                  <span className="summary-ribbon-label">Rows Parsed</span>
                  <span className="summary-ribbon-value">{bduResult.counts.rows_parsed}</span>
                </div>
                <div className="summary-ribbon-item">
                  <span className="summary-ribbon-label">Schedule Clashes</span>
                  <span
                    className="summary-ribbon-value"
                    style={{
                      color: bduResult.counts.violations > 0 ? "var(--danger)" : "var(--success)",
                    }}
                  >
                    {bduResult.counts.violations}
                  </span>
                </div>
                <div className="summary-ribbon-item">
                  <span className="summary-ribbon-label">Format Errors</span>
                  <span
                    className="summary-ribbon-value"
                    style={{
                      color: bduResult.counts.errors > 0 ? "var(--danger)" : "var(--success)",
                    }}
                  >
                    {bduResult.counts.errors}
                  </span>
                </div>
                <div className="summary-ribbon-item">
                  <span className="summary-ribbon-label">Warnings</span>
                  <span className="summary-ribbon-value">{bduResult.counts.warnings}</span>
                </div>
              </div>

              <div
                className="alert alert-info"
                style={{ marginTop: 14, marginBottom: 0 }}
                data-testid="bdu-duration-note"
              >
                <Info size={16} strokeWidth={1.5} aria-hidden="true" />
                <div className="alert-body">
                  Overlap detection assumes an exam duration of{" "}
                  <strong>{bduResult.exam_duration_minutes ?? 90} minutes</strong>.{" "}
                  <Link
                    to="/staff/timetable/settings"
                    style={{ fontWeight: 600, textDecoration: "underline" }}
                  >
                    Change exam duration in Solver Settings
                  </Link>
                  .
                </div>
              </div>

              {bduResult.violations.length > 0 && (
                <div style={{ marginTop: 14 }}>
                  <h4 style={{ margin: "0 0 8px", fontSize: "0.875rem", fontWeight: 600 }}>
                    Schedule Clashes &amp; Rule Violations ({bduResult.violations.length})
                  </h4>
                  <div className="table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th style={{ width: 110 }}>Excel Rows</th>
                          <th style={{ width: 190 }}>Rule</th>
                          <th>Detail</th>
                        </tr>
                      </thead>
                      <tbody>
                        {bduResult.violations.map((v, idx) => (
                          <tr key={idx}>
                            <td className="mono">{v.rows.length > 0 ? v.rows.join(", ") : "—"}</td>
                            <td>
                              <span className="badge badge-danger">{v.rule_label}</span>
                            </td>
                            <td>{v.message}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {(bduResult.unchecked_rows?.length ?? 0) > 0 && (
                <div style={{ marginTop: 14 }} data-testid="bdu-unchecked-rows">
                  <h4
                    style={{
                      margin: "0 0 8px",
                      fontSize: "0.875rem",
                      fontWeight: 600,
                      color: "var(--danger)",
                    }}
                  >
                    Not checked for clashes ({bduResult.unchecked_rows!.length} row
                    {bduResult.unchecked_rows!.length === 1 ? "" : "s"} with invalid dates or
                    missing fields)
                  </h4>
                  <div className="table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th style={{ width: 70 }}>Row</th>
                          <th style={{ width: 150 }}>Section</th>
                          <th style={{ width: 120 }}>Course</th>
                          <th style={{ width: 110 }}>Date</th>
                          <th>Reason</th>
                        </tr>
                      </thead>
                      <tbody>
                        {bduResult.unchecked_rows!.map((u) => (
                          <tr key={`unchk-${u.row}`}>
                            <td className="mono">{u.row}</td>
                            <td>{u.section}</td>
                            <td className="mono">{u.course_code}</td>
                            <td className="mono">{u.raw_date || "—"}</td>
                            <td>{u.reason}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {bduResult.issues.length > 0 &&
                (() => {
                  const errorIssues = bduResult.issues.filter((i) => i.severity === "error");
                  const warnIssues = bduResult.issues.filter((i) => i.severity !== "error");
                  const orderedIssues = [...errorIssues, ...warnIssues];
                  return (
                    <div style={{ marginTop: 14 }} data-testid="bdu-format-issues">
                      <h4 style={{ margin: "0 0 8px", fontSize: "0.875rem", fontWeight: 600 }}>
                        Date, Clock &amp; Format Checks ({errorIssues.length} error
                        {errorIssues.length === 1 ? "" : "s"}, {warnIssues.length} warning
                        {warnIssues.length === 1 ? "" : "s"})
                      </h4>
                      <div className="table-wrap" style={{ maxHeight: 300, overflowY: "auto" }}>
                        <table className="data-table">
                          <thead>
                            <tr>
                              <th style={{ width: 88 }}>Row(s)</th>
                              <th style={{ width: 96 }}>Severity</th>
                              <th style={{ width: 100 }}>Column</th>
                              <th>Message</th>
                            </tr>
                          </thead>
                          <tbody>
                            {orderedIssues.map((iss, idx) => (
                              <tr key={idx}>
                                <td className="mono">
                                  {iss.rows && iss.rows.length > 1
                                    ? `${iss.rows.length} rows`
                                    : iss.row || "—"}
                                </td>
                                <td>
                                  <span
                                    className={`badge ${
                                      iss.severity === "error" ? "badge-danger" : "badge-warning"
                                    }`}
                                  >
                                    {iss.severity}
                                  </span>
                                </td>
                                <td className="mono">{iss.column || "—"}</td>
                                <td>
                                  <div>{iss.message}</div>
                                  {iss.rows && iss.rows.length > 0 && (
                                    <details style={{ marginTop: 4 }}>
                                      <summary
                                        style={{
                                          cursor: "pointer",
                                          fontSize: "0.8125rem",
                                          color: "var(--brand-text)",
                                        }}
                                      >
                                        Show affected rows ({iss.rows.length})
                                      </summary>
                                      <div
                                        className="mono"
                                        style={{
                                          marginTop: 4,
                                          fontSize: "0.8125rem",
                                          color: "var(--text-secondary)",
                                          wordBreak: "break-word",
                                        }}
                                      >
                                        {iss.rows.join(", ")}
                                      </div>
                                    </details>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  );
                })()}

              {(bduResult.suggested_sections.length > 0 ||
                bduResult.suggested_rooms.length > 0 ||
                bduResult.room_capacity_checked === false) && (
                <div
                  className="alert alert-warning"
                  style={{ marginTop: 14 }}
                  data-testid="bdu-unmatched-notice"
                >
                  <Info size={16} strokeWidth={1.5} aria-hidden="true" />
                  <div className="alert-body">
                    <strong>
                      {bduResult.room_capacity_note ||
                        "Room capacity was not checked because unmatched sections or rooms exist."}
                    </strong>
                    {bduResult.suggested_sections.length > 0 && (
                      <div style={{ marginTop: 6 }}>
                        Unmatched sections ({bduResult.suggested_sections.length}):{" "}
                        {bduResult.suggested_sections.map((s) => s.label || s.code).join(", ")}
                      </div>
                    )}
                    {bduResult.suggested_rooms.length > 0 && (
                      <div style={{ marginTop: 4 }}>
                        Unmatched rooms ({bduResult.suggested_rooms.length}):{" "}
                        <span className="mono">
                          {bduResult.suggested_rooms.map((r) => r.code).join(", ")}
                        </span>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
