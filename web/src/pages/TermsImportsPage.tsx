import React, { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  api,
  ApiError,
  TermImportPreviewResponse,
  TermSummary,
} from "../api/client";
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
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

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

  const historyQuery = useQuery({
    queryKey: ["imports", "timetable_workbook", "batches"],
    queryFn: () => api.listWorkbookBatches(),
    retry: false,
  });

  useEffect(() => {
    const terms = termsQuery.data;
    if (!terms || terms.length === 0) return;
    if (!selectedTermId || !terms.some((t) => t.id === selectedTermId)) {
      setSelectedTermId(terms[0].id);
      setSavedTermId(terms[0].id);
    }
  }, [termsQuery.data, selectedTermId]);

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
      if (fileInputRef.current) fileInputRef.current.value = "";
      const summary = Object.entries(res.counts)
        .map(([k, v]) => `${k}: ${v}`)
        .join(", ");
      setImportSuccess(`Import batch #${res.batch_id} committed (${summary}).`);
      queryClient.invalidateQueries({ queryKey: ["imports", "timetable_workbook", "batches"] });
    },
    onError: (err: unknown) => {
      setImportError(err instanceof ApiError ? err.message : "Failed to confirm import.");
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
    setPreview(null);
    setImportError(null);
    setSelectedFile(null);
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  const terms = termsQuery.data ?? [];
  const activeTerm = terms.find((t) => t.id === selectedTermId) ?? null;

  return (
    <div>
      <h1 className="page-title">Terms &amp; Workbook Imports</h1>
      <p className="page-subtitle">
        Manage academic terms and import BDU timetable workbooks using the preview-then-commit
        workflow. Nothing is saved until you confirm.
      </p>

      {/* Create Term */}
      <section className="card" aria-labelledby="create-term-heading">
        <div className="card-header">
          <h2 id="create-term-heading" className="card-title">
            Create Term
          </h2>
        </div>

        {createError && (
          <div className="alert alert-error" role="alert">
            {createError}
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

          <div className="row">
            <span style={{ fontSize: "0.84rem", color: "var(--text-muted)", fontWeight: 600 }}>
              Working days:
            </span>
            {DAY_LABELS.map((d) => (
              <label key={d.num} className="row" style={{ gap: 4, fontSize: "0.86rem" }}>
                <input
                  type="checkbox"
                  checked={workingDays.includes(d.num)}
                  onChange={() => toggleDay(d.num)}
                />
                {d.name}
              </label>
            ))}
            <button
              type="submit"
              className="btn btn-primary"
              disabled={createTermMutation.isPending}
              style={{ marginLeft: "auto" }}
            >
              {createTermMutation.isPending ? "Creating..." : "Create Term"}
            </button>
          </div>
        </form>
      </section>

      {/* Term List */}
      <section className="card" aria-labelledby="terms-list-heading">
        <div className="card-header">
          <h2 id="terms-list-heading" className="card-title">
            Academic Terms
          </h2>
          {activeTerm && (
            <Link to="/staff/timetable/generate" className="btn btn-sm">
              Go to Generate &amp; Versions &rarr;
            </Link>
          )}
        </div>

        {termsQuery.isLoading && <p style={{ color: "var(--text-muted)" }}>Loading terms...</p>}
        {termsQuery.isError && (
          <div className="alert alert-error" role="alert">
            Failed to load terms.
          </div>
        )}
        {!termsQuery.isLoading && terms.length === 0 && (
          <p style={{ color: "var(--text-muted)" }}>
            No terms created yet. Use the form above to create your first term.
          </p>
        )}

        {terms.length > 0 && (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Selected</th>
                  <th>Name</th>
                  <th>Academic Year</th>
                  <th>Semester</th>
                  <th>Working Days</th>
                </tr>
              </thead>
              <tbody>
                {terms.map((t) => {
                  const isSelected = t.id === selectedTermId;
                  return (
                    <tr key={t.id}>
                      <td>
                        <button
                          type="button"
                          className={`btn btn-sm ${isSelected ? "btn-primary" : ""}`}
                          onClick={() => handleSelectTerm(t.id)}
                        >
                          {isSelected ? "Selected" : "Select"}
                        </button>
                      </td>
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
          </div>
          <button type="button" className="btn btn-sm" onClick={handleDownloadTemplate}>
            Download Blank Excel Template (.xlsx)
          </button>
        </div>

        {templateError && (
          <div className="alert alert-error" role="alert">
            {templateError}
          </div>
        )}
        {importError && (
          <div className="alert alert-error" role="alert">
            {importError}
          </div>
        )}
        {importSuccess && (
          <div className="alert alert-success" role="status">
            {importSuccess}
          </div>
        )}

        {!activeTerm ? (
          <p style={{ color: "var(--text-muted)" }}>
            Select or create a term above before uploading a workbook.
          </p>
        ) : (
          <form onSubmit={handleUploadPreview} className="row" style={{ marginBottom: 14 }}>
            <div className="field" style={{ flex: "1 1 280px" }}>
              <label htmlFor="workbook-file">Timetable Excel Workbook (.xlsx)</label>
              <input
                ref={fileInputRef}
                id="workbook-file"
                type="file"
                accept=".xlsx"
                className="input"
                onChange={(e) => {
                  const file = e.target.files?.[0] ?? null;
                  setSelectedFile(file);
                  setImportError(null);
                }}
              />
            </div>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={!selectedFile || previewMutation.isPending}
              style={{ alignSelf: "flex-end" }}
            >
              {previewMutation.isPending ? "Validating..." : "Upload & Preview"}
            </button>
          </form>
        )}

        {preview && (
          <div
            style={{
              borderTop: "1px solid var(--border)",
              paddingTop: 16,
              marginTop: 12,
            }}
            data-testid="import-preview-panel"
          >
            <div className="card-header">
              <h3 className="card-title">
                Preview Report — Batch #{preview.batch_id}
              </h3>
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
                <div className="stat-value" style={{ color: preview.counts.errors > 0 ? "var(--danger)" : "var(--success)" }}>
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
                Cannot commit this workbook while {preview.counts.errors} validation error(s) exist.
                Fix the rows below in Excel and upload again.
              </div>
            )}

            {preview.errors.length > 0 && (
              <div style={{ marginBottom: 14 }}>
                <h4 style={{ margin: "0 0 8px", color: "var(--danger)" }}>
                  Errors ({preview.errors.length})
                </h4>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Sheet</th>
                        <th>Row</th>
                        <th>Column</th>
                        <th>Message</th>
                      </tr>
                    </thead>
                    <tbody>
                      {preview.errors.map((err, idx) => (
                        <tr key={`err-${idx}`}>
                          <td>{err.sheet || "—"}</td>
                          <td>{err.row}</td>
                          <td>{err.column || "—"}</td>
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
                <h4 style={{ margin: "0 0 8px", color: "var(--warning)" }}>
                  Warnings ({preview.warnings.length})
                </h4>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Sheet</th>
                        <th>Row</th>
                        <th>Column</th>
                        <th>Message</th>
                      </tr>
                    </thead>
                    <tbody>
                      {preview.warnings.map((w, idx) => (
                        <tr key={`warn-${idx}`}>
                          <td>{w.sheet || "—"}</td>
                          <td>{w.row}</td>
                          <td>{w.column || "—"}</td>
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
                <h4 style={{ margin: "0 0 8px" }}>Duplicates ({preview.duplicates.length})</h4>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Row</th>
                        <th>Key</th>
                        <th>Message</th>
                      </tr>
                    </thead>
                    <tbody>
                      {preview.duplicates.map((d, idx) => (
                        <tr key={`dup-${idx}`}>
                          <td>{d.row}</td>
                          <td>{d.key}</td>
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
                <h4 style={{ margin: "0 0 8px" }}>
                  Changed Values ({preview.changed_values.length})
                </h4>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Row</th>
                        <th>Changes</th>
                      </tr>
                    </thead>
                    <tbody>
                      {preview.changed_values.map((cv, idx) => (
                        <tr key={`chg-${idx}`}>
                          <td>{cv.row}</td>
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

            <div className="row" style={{ justifyContent: "space-between", marginTop: 12 }}>
              <label className="row" style={{ gap: 6, fontSize: "0.86rem" }}>
                <input
                  type="checkbox"
                  checked={allowDelete}
                  onChange={(e) => setAllowDelete(e.target.checked)}
                />
                Allow deleting offerings/records removed from the workbook (off by default)
              </label>

              <div className="row">
                <button type="button" className="btn" onClick={handleCancelPreview}>
                  Cancel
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
                  {confirmMutation.isPending ? "Committing..." : "Confirm Import"}
                </button>
              </div>
            </div>
          </div>
        )}
      </section>

      {/* Import History */}
      <section className="card" aria-labelledby="import-history-heading">
        <div className="card-header">
          <h2 id="import-history-heading" className="card-title">
            Import History
          </h2>
        </div>

        {historyQuery.isLoading && (
          <p style={{ color: "var(--text-muted)" }}>Loading import history...</p>
        )}
        {!historyQuery.isLoading && (!historyQuery.data || historyQuery.data.length === 0) && (
          <p style={{ color: "var(--text-muted)", fontSize: "0.88rem" }}>
            No generic workbook import batches recorded yet. Note: term-scoped workbook batches
            are committed directly per term and do not yet have a dedicated term-history API
            endpoint.
          </p>
        )}
        {historyQuery.data && historyQuery.data.length > 0 && (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Batch</th>
                  <th>Filename</th>
                  <th>Status</th>
                  <th>Counts</th>
                  <th>Committed At</th>
                </tr>
              </thead>
              <tbody>
                {historyQuery.data.map((b) => (
                  <tr key={b.batch_id}>
                    <td>#{b.batch_id}</td>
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
                    <td>
                      {Object.entries(b.counts || {})
                        .map(([k, v]) => `${k}: ${v}`)
                        .join(", ") || "—"}
                    </td>
                    <td>{b.committed_at ? new Date(b.committed_at).toLocaleString() : "—"}</td>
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
