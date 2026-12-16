import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowRight,
  CalendarPlus,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  History,
  Upload,
} from "lucide-react";
import {
  api,
  ApiError,
  TermImportPreviewResponse,
  TermSummary,
} from "../api/client";
import { EmptyState, FileDropzone, useDocumentTitle } from "../components/ui";
import { triggerBlobDownload } from "../utils/download";
import { getSavedTermId, setSavedTermId } from "../utils/termStorage";

const DAY_LABELS: Array<{ num: number; name: string }> = [
  { num: 1, name: "Mon" },
  { num: 2, name: "Tue" },
  { num: 3, name: "Wed" },
  { num: 4, name: "Thu" },
  { num: 5, name: "Fri" },
  { num: 6, name: "Sat" },
];

export function TermsImportsPage() {
  useDocumentTitle("Terms & Imports");

  const queryClient = useQueryClient();
  const [selectedTermId, setSelectedTermId] = useState<number | null>(() => getSavedTermId());

  // Create term form state
  const [name, setName] = useState("");
  const [academicYear, setAcademicYear] = useState("");
  const [semester, setSemester] = useState("Semester I");
  const [workingDays, setWorkingDays] = useState<number[]>([1, 2, 3, 4, 5]);
  const [createError, setCreateError] = useState<string | null>(null);

  // Import state
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<TermImportPreviewResponse | null>(null);
  const [allowDelete, setAllowDelete] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const [importSuccess, setImportSuccess] = useState<string | null>(null);
  const [templateError, setTemplateError] = useState<string | null>(null);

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

  const historyQuery = useQuery({
    queryKey: ["timetable", "terms", selectedTermId, "import-batches"],
    queryFn: () => api.listTermImportBatches(selectedTermId!),
    enabled: Boolean(selectedTermId),
    retry: false,
  });

  const handleSelectTerm = (id: number) => {
    setSelectedTermId(id);
    setSavedTermId(id);
    setPreview(null);
    setImportError(null);
    setImportSuccess(null);
  };

  const createTermMutation = useMutation({
    mutationFn: () =>
      api.createTerm({
        name: name.trim(),
        academic_year: academicYear.trim(),
        semester: semester.trim(),
        working_days: workingDays,
      }),
    onSuccess: (created: TermSummary) => {
      setCreateError(null);
      setName("");
      setAcademicYear("");
      setSelectedTermId(created.id);
      setSavedTermId(created.id);
      queryClient.invalidateQueries({ queryKey: ["timetable", "terms"] });
    },
    onError: (err: unknown) => {
      setCreateError(err instanceof ApiError ? err.message : "Could not create term.");
    },
  });

  const previewMutation = useMutation({
    mutationFn: ({ termId, file }: { termId: number; file: File }) =>
      api.previewTermWorkbook(termId, file),
    onSuccess: (data) => {
      setImportError(null);
      setImportSuccess(null);
      setPreview(data);
      queryClient.invalidateQueries({
        queryKey: ["timetable", "terms", data.term_id, "import-batches"],
      });
    },
    onError: (err: unknown) => {
      setPreview(null);
      setImportError(err instanceof ApiError ? err.message : "Failed to preview workbook.");
    },
  });

  const confirmMutation = useMutation({
    mutationFn: ({
      termId,
      batchId,
      del,
    }: {
      termId: number;
      batchId: number;
      del: boolean;
    }) => api.confirmTermWorkbook(termId, batchId, del),
    onSuccess: (res) => {
      setImportError(null);
      setPreview(null);
      setSelectedFile(null);
      const summary = Object.entries(res.counts)
        .filter(([k]) => k !== "term_id")
        .map(([k, v]) => `${k}: ${v}`)
        .join(", ");
      setImportSuccess(`Import batch #${res.batch_id} committed (${summary}).`);
      queryClient.invalidateQueries({
        queryKey: ["timetable", "terms", res.term_id, "import-batches"],
      });
    },
    onError: (err: unknown) => {
      setImportError(err instanceof ApiError ? err.message : "Failed to confirm import.");
    },
  });

  const cancelMutation = useMutation({
    mutationFn: ({ termId, batchId }: { termId: number; batchId: number }) =>
      api.cancelTermWorkbook(termId, batchId),
    onSuccess: (res) => {
      setPreview(null);
      setSelectedFile(null);
      setImportError(null);
      setImportSuccess(`Preview batch #${res.batch_id} cancelled.`);
      queryClient.invalidateQueries({
        queryKey: ["timetable", "terms", res.term_id, "import-batches"],
      });
    },
    onError: () => {
      // Fallback: clear local preview even if batch already expired
      setPreview(null);
      setSelectedFile(null);
    },
  });

  const handleDownloadTemplate = async () => {
    setTemplateError(null);
    try {
      const blob = await api.downloadTemplate();
      triggerBlobDownload(blob, "timetable_template.xlsx");
    } catch (err) {
      setTemplateError(err instanceof ApiError ? err.message : "Could not download template.");
    }
  };

  const toggleDay = (num: number) => {
    setWorkingDays((prev) =>
      prev.includes(num) ? prev.filter((d) => d !== num) : [...prev, num].sort((a, b) => a - b)
    );
  };

  const handleCreateSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) {
      setCreateError("Term name is required.");
      return;
    }
    if (workingDays.length === 0) {
      setCreateError("Select at least one working day.");
      return;
    }
    createTermMutation.mutate();
  };

  const handleUploadPreview = (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedTermId) {
      setImportError("Create or select a term first.");
      return;
    }
    if (!selectedFile) {
      setImportError("Choose an .xlsx workbook to upload.");
      return;
    }
    previewMutation.mutate({ termId: selectedTermId, file: selectedFile });
  };

  const handleCancelPreview = () => {
    if (!preview) return;
    cancelMutation.mutate({ termId: preview.term_id, batchId: preview.batch_id });
  };

  const terms = termsQuery.data ?? [];
  const activeTerm = terms.find((t) => t.id === selectedTermId) ?? null;

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Terms &amp; Workbook Imports</h1>
          <p className="page-subtitle">
            Create academic terms and import BDU timetable workbooks. Every upload is validated
            first—nothing is saved until you confirm.
          </p>
        </div>
        {activeTerm && (
          <Link to="/staff/timetable/generate" className="btn btn-primary btn-sm">
            Generate &amp; Versions
            <ArrowRight size={14} />
          </Link>
        )}
      </div>

      {/* Create Term */}
      <section className="card" aria-labelledby="create-term-heading">
        <div className="card-header">
          <div>
            <h2 id="create-term-heading" className="card-title">
              Create Academic Term
            </h2>
            <p className="card-desc">
              Each term holds its own courses, sections, rooms, offerings, and timetable versions.
            </p>
          </div>
        </div>

        {createError && (
          <div className="alert alert-error" role="alert">
            <AlertCircle size={16} style={{ flexShrink: 0, marginTop: 2 }} />
            <div className="alert-body">{createError}</div>
          </div>
        )}

        <form onSubmit={handleCreateSubmit} className="stack">
          <div className="form-grid">
            <div className="field">
              <label htmlFor="term-name">Term Name</label>
              <input
                id="term-name"
                className="input"
                placeholder="e.g. 2019 EC Semester I"
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
              />
            </div>
            <div className="field">
              <label htmlFor="term-year">Academic Year</label>
              <input
                id="term-year"
                className="input"
                placeholder="e.g. 2019 EC"
                value={academicYear}
                onChange={(e) => setAcademicYear(e.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="term-semester">Semester</label>
              <input
                id="term-semester"
                className="input"
                placeholder="e.g. Semester I"
                value={semester}
                onChange={(e) => setSemester(e.target.value)}
              />
            </div>
          </div>

          <div className="row" style={{ justifyContent: "space-between" }}>
            <div className="row" style={{ gap: 12 }}>
              <span style={{ fontSize: "0.82rem", color: "var(--text-secondary)", fontWeight: 600 }}>
                Working days:
              </span>
              {DAY_LABELS.map((d) => (
                <label key={d.num} className="row" style={{ gap: 5, fontSize: "0.84rem" }}>
                  <input
                    type="checkbox"
                    checked={workingDays.includes(d.num)}
                    onChange={() => toggleDay(d.num)}
                  />
                  {d.name}
                </label>
              ))}
            </div>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={createTermMutation.isPending}
            >
              <CalendarPlus size={15} />
              {createTermMutation.isPending ? "Creating..." : "Create Term"}
            </button>
          </div>
        </form>
      </section>

      {/* Term List */}
      <section className="card" aria-labelledby="terms-list-heading">
        <div className="card-header">
          <h2 id="terms-list-heading" className="card-title">
            Academic Terms ({terms.length})
          </h2>
        </div>

        {termsQuery.isLoading && <p style={{ color: "var(--text-muted)" }}>Loading terms...</p>}
        {termsQuery.isError && (
          <div className="alert alert-error" role="alert">
            <AlertCircle size={16} />
            <div className="alert-body">Failed to load terms.</div>
          </div>
        )}
        {!termsQuery.isLoading && terms.length === 0 && (
          <EmptyState
            icon={<CalendarPlus size={18} />}
            title="No academic terms yet"
            description="Create your first academic term above to begin importing course offerings and generating schedules."
          />
        )}

        {terms.length > 0 && (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Academic Year</th>
                  <th>Semester</th>
                  <th>Working Days</th>
                  <th style={{ width: 140 }}>Status</th>
                </tr>
              </thead>
              <tbody>
                {terms.map((t) => {
                  const isActive = t.id === selectedTermId;
                  return (
                    <tr key={t.id}>
                      <td>
                        <strong>{t.name}</strong>
                      </td>
                      <td>{t.academic_year || "—"}</td>
                      <td>{t.semester || "—"}</td>
                      <td>
                        {t.working_days
                          .map((d) => DAY_LABELS.find((x) => x.num === d)?.name ?? d)
                          .join(", ")}
                      </td>
                      <td>
                        {isActive ? (
                          <span className="active-term-indicator" aria-label="Active term">
                            <span className="status-dot" />
                            Active term
                          </span>
                        ) : (
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() => handleSelectTerm(t.id)}
                          >
                            Use term
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Workbook Import */}
      <section className="card" aria-labelledby="workbook-import-heading">
        <div className="card-header">
          <div>
            <h2 id="workbook-import-heading" className="card-title">
              Workbook Import {activeTerm ? `— ${activeTerm.name}` : ""}
            </h2>
            <p className="card-desc">
              Upload a BDU timetable workbook (.xlsx) to inspect counts and validation issues before
              committing changes.
            </p>
          </div>
          <button type="button" className="btn btn-sm" onClick={handleDownloadTemplate}>
            <Download size={14} />
            Download Blank Excel Template (.xlsx)
          </button>
        </div>

        {templateError && (
          <div className="alert alert-error" role="alert">
            <AlertCircle size={16} />
            <div className="alert-body">{templateError}</div>
          </div>
        )}
        {importError && (
          <div className="alert alert-error" role="alert">
            <AlertCircle size={16} />
            <div className="alert-body">{importError}</div>
          </div>
        )}
        {importSuccess && (
          <div className="alert alert-success" role="status">
            <CheckCircle2 size={16} />
            <div className="alert-body">{importSuccess}</div>
          </div>
        )}

        {!activeTerm ? (
          <EmptyState
            icon={<FileSpreadsheet size={18} />}
            title="Select an academic term"
            description="Create or choose an active term above before uploading a workbook."
          />
        ) : (
          <form onSubmit={handleUploadPreview} className="stack">
            <FileDropzone
              id="workbook-file"
              label="Timetable Excel Workbook (.xlsx)"
              file={selectedFile}
              onFileChange={(f) => {
                setSelectedFile(f);
                setImportError(null);
              }}
            />
            <div>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={!selectedFile || previewMutation.isPending}
              >
                <Upload size={15} />
                {previewMutation.isPending ? "Validating workbook..." : "Upload & Preview"}
              </button>
            </div>
          </form>
        )}

        {preview && (
          <div
            style={{
              borderTop: "1px solid var(--border)",
              paddingTop: 18,
              marginTop: 18,
            }}
            data-testid="import-preview-panel"
          >
            <div className="card-header">
              <h3 className="card-title">Preview Report — Batch #{preview.batch_id}</h3>
              <span className={`badge ${preview.ok ? "badge-success" : "badge-danger"}`}>
                {preview.ok ? "Valid — Ready to Confirm" : "Blocked — Validation Errors"}
              </span>
            </div>

            <div className="stat-grid">
              <div className="stat-box">
                <div className="stat-label">Sections</div>
                <div className="stat-value">{preview.counts.sections}</div>
              </div>
              <div className="stat-box">
                <div className="stat-label">Courses</div>
                <div className="stat-value">{preview.counts.courses}</div>
              </div>
              <div className="stat-box">
                <div className="stat-label">Teachers</div>
                <div className="stat-value">{preview.counts.teachers}</div>
              </div>
              <div className="stat-box">
                <div className="stat-label">Rooms</div>
                <div className="stat-value">{preview.counts.rooms}</div>
              </div>
              <div className="stat-box">
                <div className="stat-label">Offerings</div>
                <div className="stat-value">{preview.counts.offerings}</div>
              </div>
              <div className="stat-box">
                <div className="stat-label">Errors</div>
                <div
                  className="stat-value"
                  style={{
                    color: preview.counts.errors > 0 ? "var(--danger)" : "var(--success)",
                  }}
                >
                  {preview.counts.errors}
                </div>
              </div>
              <div className="stat-box">
                <div className="stat-label">Warnings</div>
                <div className="stat-value">{preview.counts.warnings}</div>
              </div>
            </div>

            {!preview.ok && (
              <div className="alert alert-error" role="alert">
                <AlertCircle size={16} />
                <div className="alert-body">
                  Cannot commit this workbook while {preview.counts.errors} validation error(s)
                  exist. Fix the rows listed below in Excel and upload again.
                </div>
              </div>
            )}

            {preview.errors.length > 0 && (
              <div style={{ marginBottom: 14 }}>
                <h4 style={{ margin: "0 0 8px", color: "var(--danger)", fontSize: "0.88rem" }}>
                  Errors ({preview.errors.length})
                </h4>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Sheet</th>
                        <th className="num">Row</th>
                        <th>Column</th>
                        <th>Message</th>
                      </tr>
                    </thead>
                    <tbody>
                      {preview.errors.map((err, idx) => (
                        <tr key={`err-${idx}`}>
                          <td>{err.sheet || "—"}</td>
                          <td className="num">{err.row}</td>
                          <td className="mono">{err.column || "—"}</td>
                          <td>{err.message}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {preview.warnings.length > 0 && (
              <div style={{ marginBottom: 14 }}>
                <h4 style={{ margin: "0 0 8px", color: "var(--warning)", fontSize: "0.88rem" }}>
                  Warnings ({preview.warnings.length})
                </h4>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Sheet</th>
                        <th className="num">Row</th>
                        <th>Column</th>
                        <th>Message</th>
                      </tr>
                    </thead>
                    <tbody>
                      {preview.warnings.map((w, idx) => (
                        <tr key={`warn-${idx}`}>
                          <td>{w.sheet || "—"}</td>
                          <td className="num">{w.row}</td>
                          <td className="mono">{w.column || "—"}</td>
                          <td>{w.message}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {preview.duplicates && preview.duplicates.length > 0 && (
              <div style={{ marginBottom: 14 }}>
                <h4 style={{ margin: "0 0 8px", fontSize: "0.88rem" }}>
                  Duplicates ({preview.duplicates.length})
                </h4>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th className="num">Row</th>
                        <th>Key</th>
                        <th>Message</th>
                      </tr>
                    </thead>
                    <tbody>
                      {preview.duplicates.map((d, idx) => (
                        <tr key={`dup-${idx}`}>
                          <td className="num">{d.row}</td>
                          <td className="mono">{d.key}</td>
                          <td>{d.message}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {preview.changed_values && preview.changed_values.length > 0 && (
              <div style={{ marginBottom: 14 }}>
                <h4 style={{ margin: "0 0 8px", fontSize: "0.88rem" }}>
                  Changed Values ({preview.changed_values.length})
                </h4>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th className="num">Row</th>
                        <th>Changes</th>
                      </tr>
                    </thead>
                    <tbody>
                      {preview.changed_values.map((cv, idx) => (
                        <tr key={`chg-${idx}`}>
                          <td className="num">{cv.row}</td>
                          <td>
                            {Object.entries(cv.changes)
                              .map(([k, v]) => `${k}: ${String(v.old)} → ${String(v.new)}`)
                              .join("; ")}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            <div className="row" style={{ justifyContent: "space-between", marginTop: 14 }}>
              <label className="row" style={{ gap: 6, fontSize: "0.84rem" }}>
                <input
                  type="checkbox"
                  checked={allowDelete}
                  onChange={(e) => setAllowDelete(e.target.checked)}
                />
                Remove records missing from this workbook (re-imports update and add by default)
              </label>

              <div className="row">
                <button
                  type="button"
                  className="btn"
                  disabled={cancelMutation.isPending}
                  onClick={handleCancelPreview}
                >
                  {cancelMutation.isPending ? "Cancelling..." : "Cancel"}
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={!preview.ok || confirmMutation.isPending}
                  onClick={() =>
                    confirmMutation.mutate({
                      termId: preview.term_id,
                      batchId: preview.batch_id,
                      del: allowDelete,
                    })
                  }
                >
                  <CheckCircle2 size={15} />
                  {confirmMutation.isPending ? "Committing..." : "Confirm Import"}
                </button>
              </div>
            </div>
          </div>
        )}
      </section>

      {/* Per-Term Import History */}
      <section className="card" aria-labelledby="import-history-heading">
        <div className="card-header">
          <h2 id="import-history-heading" className="card-title">
            Import History {activeTerm ? `— ${activeTerm.name}` : ""}
          </h2>
        </div>

        {!activeTerm ? (
          <p style={{ color: "var(--text-muted)", margin: 0 }}>
            Select a term to view its workbook import history.
          </p>
        ) : historyQuery.isLoading ? (
          <p style={{ color: "var(--text-muted)", margin: 0 }}>Loading import history...</p>
        ) : !historyQuery.data || historyQuery.data.length === 0 ? (
          <EmptyState
            icon={<History size={18} />}
            title="No imports recorded for this term"
            description="Uploaded workbooks, previews, cancellations, and committed imports for this term will appear here."
          />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Batch</th>
                  <th>Workbook</th>
                  <th>Status</th>
                  <th>Summary</th>
                  <th>Recorded</th>
                </tr>
              </thead>
              <tbody>
                {historyQuery.data.map((b) => (
                  <tr key={b.batch_id}>
                    <td className="mono">#{b.batch_id}</td>
                    <td>
                      <strong>{b.filename || "workbook.xlsx"}</strong>
                    </td>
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
                    <td style={{ color: "var(--text-muted)" }}>
                      {Object.entries(b.counts || {})
                        .filter(([k]) =>
                          ["sections", "courses", "teachers", "rooms", "offerings", "errors"].includes(k)
                        )
                        .map(([k, v]) => `${k}: ${v}`)
                        .join(" · ") || "—"}
                    </td>
                    <td className="mono" style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>
                      {b.committed_at
                        ? new Date(b.committed_at).toLocaleString()
                        : b.created_at
                          ? new Date(b.created_at).toLocaleString()
                          : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
