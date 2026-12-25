import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  Building2,
  CalendarPlus,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  History,
  Plus,
  Upload,
  X,
} from "lucide-react";
import {
  api,
  ApiError,
  FacultySummary,
  LecturerMatchCandidateItem,
  LecturerResolutionsMap,
  TermImportPreviewResponse,
  TermSummary,
} from "../api/client";
import { useOptionalAuth } from "../auth/AuthContext";
import { GettingStartedGuide } from "../components/GettingStartedGuide";
import { EmptyState, FileDropzone, useDocumentTitle } from "../components/ui";
import { formatLocalDateTime } from "../utils/datetime";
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

function formatWorkingDays(days: number[]): string {
  const sorted = [...days].sort((a, b) => a - b);
  if (sorted.join(",") === "1,2,3,4,5") return "Mon–Fri";
  if (sorted.join(",") === "1,2,3,4,5,6") return "Mon–Sat";
  return sorted.map((d) => DAY_LABELS.find((x) => x.num === d)?.name ?? String(d)).join(", ");
}

function formatSettingValue(key: string, value: unknown): string {
  if (value === null || value === undefined || value === "") return "Auto";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (key === "working_days" && Array.isArray(value)) {
    return formatWorkingDays(value.map((d) => Number(d)).filter((d) => !Number.isNaN(d)));
  }
  return String(value);
}

const HONORIFIC_PREFIX_RE = /^(?:dr|prof|mr|mrs|ms|miss|eng|ato|w\/ro|w\/t)\.?$/i;

function formatCandidateDisplayName(cand: LecturerMatchCandidateItem): string {
  const title = (cand.title || "").trim();
  const name = (cand.canonical_name || "").trim();
  if (!title) return name;
  const normTitle = title.toLowerCase().replace(/\.$/, "");
  const normName = name.toLowerCase();
  if (
    normName.startsWith(`${normTitle}. `) ||
    normName.startsWith(`${normTitle} `) ||
    normName === normTitle
  ) {
    return name;
  }
  if (HONORIFIC_PREFIX_RE.test(title)) {
    return `${title} ${name}`;
  }
  return `${name} — ${title}`;
}

function normalizeNameForMatch(value: string): string {
  return (value || "")
    .toLowerCase()
    .replace(/\b(?:dr|prof|mr|mrs|ms|miss|eng|ato|w\/ro|w\/t)\.?\s+/g, "")
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

function isExactCandidateMatch(incomingName: string, cand: LecturerMatchCandidateItem): boolean {
  if (cand.reason === "exact_name_different_staff_id" || cand.reason === "exact_name") {
    return true;
  }
  if (Number.isFinite(cand.score) && cand.score >= 0.99) {
    return true;
  }
  const incNorm = normalizeNameForMatch(incomingName);
  const candNorm = normalizeNameForMatch(cand.canonical_name);
  return Boolean(incNorm && candNorm && incNorm === candNorm);
}

function formatCandidateScore(score: number): string {
  if (!Number.isFinite(score)) return "";
  const pct = score <= 1 ? Math.round(score * 100) : Math.round(score);
  return `${pct}% match`;
}

function formatCandidateReason(reason: string): string {
  const cleaned = (reason || "").trim().replace(/_/g, " ");
  if (!cleaned) return "";
  return cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
}

export function TermsImportsPage() {
  useDocumentTitle("Terms & Imports");

  const queryClient = useQueryClient();
  const auth = useOptionalAuth();
  const user = auth?.user ?? null;
  const isAdmin = user?.role === "admin";
  const isOfficer = user?.role === "timetable_officer";

  const [selectedTermId, setSelectedTermId] = useState<number | null>(() => getSavedTermId());
  const [filterFacultyId, setFilterFacultyId] = useState<number | null>(null);
  const [createFacultyId, setCreateFacultyId] = useState<number | null>(null);

  // Add Faculty modal state (admin only)
  const [showAddFaculty, setShowAddFaculty] = useState(false);
  const [newFacultyCode, setNewFacultyCode] = useState("");
  const [newFacultyName, setNewFacultyName] = useState("");
  const [newFacultyShortName, setNewFacultyShortName] = useState("");
  const [facultyModalError, setFacultyModalError] = useState<string | null>(null);
  const [facultySuccess, setFacultySuccess] = useState<string | null>(null);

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
  const [lecturerResolutions, setLecturerResolutions] = useState<LecturerResolutionsMap>({});
  const [importError, setImportError] = useState<string | null>(null);
  const [importSuccess, setImportSuccess] = useState<string | null>(null);
  const [templateError, setTemplateError] = useState<string | null>(null);

  const facultiesQuery = useQuery({
    queryKey: ["timetable", "faculties"],
    queryFn: () => api.listFaculties(),
    enabled: Boolean(isAdmin || isOfficer),
    retry: false,
  });

  const faculties = facultiesQuery.data ?? [];

  useEffect(() => {
    if (!isAdmin || faculties.length === 0) return;
    if (!createFacultyId || !faculties.some((f) => f.id === createFacultyId)) {
      setCreateFacultyId(faculties[0].id);
    }
  }, [isAdmin, faculties, createFacultyId]);

  useEffect(() => {
    if (!showAddFaculty) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setShowAddFaculty(false);
        setFacultyModalError(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [showAddFaculty]);

  const termsQuery = useQuery({
    queryKey: isAdmin && filterFacultyId ? ["timetable", "terms", filterFacultyId] : ["timetable", "terms"],
    queryFn: () => api.listTerms(isAdmin && filterFacultyId ? filterFacultyId : undefined),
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
    setLecturerResolutions({});
    setImportError(null);
    setImportSuccess(null);
  };

  const createFacultyMutation = useMutation({
    mutationFn: () =>
      api.createFaculty({
        code: newFacultyCode.trim().toUpperCase(),
        name: newFacultyName.trim(),
        short_name: newFacultyShortName.trim() || null,
      }),
    onSuccess: (created: FacultySummary) => {
      setFacultyModalError(null);
      setNewFacultyCode("");
      setNewFacultyName("");
      setNewFacultyShortName("");
      setShowAddFaculty(false);
      queryClient.setQueryData<FacultySummary[]>(["timetable", "faculties"], (prev) => {
        const list = prev ?? [];
        return list.some((f) => f.id === created.id) ? list : [...list, created];
      });
      setCreateFacultyId(created.id);
      setFacultySuccess(`Added faculty ${created.name} (${created.code}).`);
      queryClient.invalidateQueries({ queryKey: ["timetable", "faculties"] });
    },
    onError: (err: unknown) => {
      setFacultyModalError(err instanceof ApiError ? err.message : "Could not create faculty.");
    },
  });

  const createTermMutation = useMutation({
    mutationFn: () =>
      api.createTerm({
        name: name.trim(),
        academic_year: academicYear.trim(),
        semester: semester.trim(),
        working_days: workingDays,
        ...(isAdmin && createFacultyId ? { faculty_id: createFacultyId } : {}),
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
      setLecturerResolutions({});
      setPreview(data);
      queryClient.invalidateQueries({
        queryKey: ["timetable", "terms", data.term_id, "import-batches"],
      });
    },
    onError: (err: unknown) => {
      setPreview(null);
      setLecturerResolutions({});
      setImportError(err instanceof ApiError ? err.message : "Failed to preview workbook.");
    },
  });

  const confirmMutation = useMutation({
    mutationFn: ({
      termId,
      batchId,
      del,
      resolutions,
    }: {
      termId: number;
      batchId: number;
      del: boolean;
      resolutions?: LecturerResolutionsMap;
    }) => api.confirmTermWorkbook(termId, batchId, del, resolutions),
    onSuccess: (res) => {
      setImportError(null);
      setPreview(null);
      setLecturerResolutions({});
      setSelectedFile(null);
      const summary = Object.entries(res.counts)
        .filter(([k]) => k !== "term_id")
        .map(([k, v]) => `${k}: ${v}`)
        .join(", ");
      setImportSuccess(`Import batch #${res.batch_id} committed (${summary}).`);
      queryClient.invalidateQueries({
        queryKey: ["timetable", "terms", res.term_id, "import-batches"],
      });
      queryClient.invalidateQueries({
        queryKey: ["timetable", "settings", res.term_id],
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
      setLecturerResolutions({});
      setSelectedFile(null);
      setImportError(null);
      setImportSuccess(`Preview batch #${res.batch_id} cancelled.`);
      queryClient.invalidateQueries({
        queryKey: ["timetable", "terms", res.term_id, "import-batches"],
      });
      queryClient.invalidateQueries({
        queryKey: ["timetable", "settings", res.term_id],
      });
    },
    onError: () => {
      setPreview(null);
      setLecturerResolutions({});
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

  const handleAddFacultySubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!newFacultyCode.trim() || !newFacultyName.trim()) {
      setFacultyModalError("Faculty code and name are required.");
      return;
    }
    createFacultyMutation.mutate();
  };

  const terms = termsQuery.data ?? [];
  const activeTerm = terms.find((t) => t.id === selectedTermId) ?? null;
  const matchGroups = preview?.lecturer_match_candidates ?? [];
  const hasMatchCandidates = matchGroups.length > 0;
  const resolvedMatchCount = matchGroups.filter((g) => {
    const res = lecturerResolutions[g.incoming_name];
    if (!res) return false;
    if (res.action === "create_new") return true;
    return res.action === "link" && typeof res.campus_lecturer_id === "number";
  }).length;
  const unresolvedMatchCount = matchGroups.length - resolvedMatchCount;
  const hasUnresolvedMatches = unresolvedMatchCount > 0;
  const exactMatchGroups = matchGroups
    .map((group) => {
      const topExact = group.candidates
        .slice(0, 3)
        .find((cand) => isExactCandidateMatch(group.incoming_name, cand));
      return topExact ? { incomingName: group.incoming_name, campusLecturerId: topExact.campus_lecturer_id } : null;
    })
    .filter((entry): entry is { incomingName: string; campusLecturerId: number } => entry !== null);

  const handleLinkAllExact = () => {
    if (exactMatchGroups.length === 0) return;
    setLecturerResolutions((prev) => {
      const next = { ...prev };
      for (const entry of exactMatchGroups) {
        const cur = next[entry.incomingName];
        const alreadyResolved =
          cur?.action === "create_new" ||
          (cur?.action === "link" && typeof cur.campus_lecturer_id === "number");
        if (!alreadyResolved) {
          next[entry.incomingName] = {
            action: "link",
            campus_lecturer_id: entry.campusLecturerId,
          };
        }
      }
      return next;
    });
  };

  const handleTreatRemainingAsNew = () => {
    if (matchGroups.length === 0) return;
    setLecturerResolutions((prev) => {
      const next = { ...prev };
      for (const g of matchGroups) {
        const cur = next[g.incoming_name];
        const alreadyResolved =
          cur?.action === "create_new" ||
          (cur?.action === "link" && typeof cur.campus_lecturer_id === "number");
        if (!alreadyResolved) {
          next[g.incoming_name] = { action: "create_new" };
        }
      }
      return next;
    });
  };

  const officerFacultyLabel =
    user?.faculty_name || user?.faculty_code || faculties[0]?.name || faculties[0]?.code || "";
  const isUnscoped403 =
    (termsQuery.isError &&
      termsQuery.error instanceof ApiError &&
      termsQuery.error.status === 403) ||
    (facultiesQuery.isError &&
      facultiesQuery.error instanceof ApiError &&
      facultiesQuery.error.status === 403);

  const showCreateTermAtTop =
    !termsQuery.isLoading && !termsQuery.isError && terms.length === 0 && !isUnscoped403;

  const createTermCard = (
    <section
      className="card"
      style={{ marginBottom: 0 }}
      aria-labelledby="create-term-heading"
      data-guide-target="create-term"
    >
      <div className="card-header">
        <div>
          <h2 id="create-term-heading" className="card-title">
            Create Academic Term
          </h2>
          <p className="card-desc">
            A term holds one semester’s courses, sections, rooms, and timetable versions
          </p>
        </div>
      </div>

      {createError && (
        <div className="alert alert-error" role="alert">
          <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
          <div className="alert-body">{createError}</div>
        </div>
      )}

      <form onSubmit={handleCreateSubmit} className="stack" style={{ gap: 14 }}>
        {isAdmin && (
          <div className="field">
            <label htmlFor="term-faculty">Faculty</label>
            <select
              id="term-faculty"
              className="select"
              value={createFacultyId ?? ""}
              onChange={(e) =>
                setCreateFacultyId(e.target.value ? Number(e.target.value) : null)
              }
              disabled={faculties.length === 0}
            >
              {faculties.length === 0 ? (
                <option value="">No faculties available</option>
              ) : (
                faculties.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.name} ({f.code})
                  </option>
                ))
              )}
            </select>
          </div>
        )}

        {isOfficer && officerFacultyLabel && (
          <div className="field">
            <span
              style={{ fontSize: "0.875rem", color: "var(--text-secondary)", fontWeight: 600 }}
            >
              Faculty
            </span>
            <div className="row" style={{ gap: 6 }}>
              <span className="badge badge-neutral" data-testid="officer-term-faculty-badge">
                <Building2 size={13} strokeWidth={1.5} aria-hidden="true" />
                <span>{officerFacultyLabel}</span>
              </span>
            </div>
          </div>
        )}

        <div className="field">
          <label htmlFor="term-name">Term Name</label>
          <input
            id="term-name"
            className="input"
            autoComplete="off"
            placeholder="e.g. 2019 EC Semester I…"
            value={name}
            onChange={(e) => setName(e.target.value)}
            required
          />
        </div>

        <div className="form-grid form-grid-2">
          <div className="field">
            <label htmlFor="term-year">Academic Year</label>
            <input
              id="term-year"
              className="input"
              autoComplete="off"
              placeholder="e.g. 2019 EC…"
              value={academicYear}
              onChange={(e) => setAcademicYear(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="term-semester">Semester</label>
            <input
              id="term-semester"
              className="input"
              autoComplete="off"
              placeholder="e.g. Semester I…"
              value={semester}
              onChange={(e) => setSemester(e.target.value)}
            />
          </div>
        </div>

        <div className="field">
          <span style={{ fontSize: "0.875rem", color: "var(--text-secondary)", fontWeight: 600 }}>
            Working days
          </span>
          <div className="row" style={{ gap: 6 }}>
            {DAY_LABELS.map((d) => (
              <label key={d.num} className="check-chip">
                <input
                  type="checkbox"
                  checked={workingDays.includes(d.num)}
                  onChange={() => toggleDay(d.num)}
                />
                <span>{d.name}</span>
              </label>
            ))}
          </div>
        </div>

        <button
          type="submit"
          className="btn btn-primary"
          disabled={createTermMutation.isPending || isUnscoped403}
          style={{ width: "100%" }}
        >
          <CalendarPlus size={15} strokeWidth={1.5} aria-hidden="true" />
          <span>{createTermMutation.isPending ? "Creating…" : "Create Term"}</span>
        </button>
      </form>
    </section>
  );

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Terms &amp; Workbook Imports</h1>
          <p className="page-subtitle">
            Manage academic terms and validate BDU Excel workbooks before saving changes
          </p>
        </div>
        <div className="row">
          {isAdmin && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                setFacultyModalError(null);
                setShowAddFaculty(true);
              }}
            >
              <Plus size={15} strokeWidth={1.5} aria-hidden="true" />
              <span>Add Faculty</span>
            </button>
          )}
          <button
            type="button"
            className="btn btn-sm"
            data-tour-target="download-template"
            onClick={handleDownloadTemplate}
          >
            <Download size={15} strokeWidth={1.5} aria-hidden="true" />
            <span>Download Blank Excel Template (.xlsx)</span>
          </button>
          {activeTerm && (
            <Link to="/staff/timetable/generate" className="btn btn-primary btn-sm">
              Generate &amp; Versions
            </Link>
          )}
        </div>
      </div>

      <GettingStartedGuide
        flow="class"
        termId={selectedTermId}
        importPreviewErrorCount={preview && !preview.ok ? preview.counts.errors : 0}
        importUnresolvedLecturerCount={preview && preview.ok ? unresolvedMatchCount : 0}
        importPreviewReady={Boolean(preview && preview.ok && unresolvedMatchCount === 0)}
        isUnscoped403={isUnscoped403}
      />

      {isUnscoped403 && (
        <div className="alert alert-error" role="alert" data-testid="faculty-access-error">
          <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
          <div className="alert-body">
            No faculty is assigned to your account. Ask an administrator to assign your faculty
            before managing academic terms.
          </div>
        </div>
      )}

      {facultySuccess && (
        <div className="alert alert-success" role="status">
          <CheckCircle2 size={16} strokeWidth={1.5} aria-hidden="true" />
          <div className="alert-body">{facultySuccess}</div>
        </div>
      )}

      {templateError && (
        <div className="alert alert-error" role="alert">
          <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
          <div className="alert-body">{templateError}</div>
        </div>
      )}

      {showCreateTermAtTop && (
        <div className="create-term-priority" data-testid="create-term-top-slot">
          {createTermCard}
        </div>
      )}

      <div className="workspace-split">
        {/* Primary Column: Workbook Import + Preview + Import History */}
        <div className="stack" style={{ gap: 20 }}>
          <section
            className="card"
            style={{ marginBottom: 0 }}
            aria-labelledby="workbook-import-heading"
            data-guide-target="import-workbook"
          >
            <div className="card-header">
              <div>
                <h2 id="workbook-import-heading" className="card-title">
                  Workbook Import {activeTerm ? `— ${activeTerm.name}` : ""}
                </h2>
                <p className="card-desc">
                  Upload a BDU timetable workbook (.xlsx) to inspect counts, warnings, and errors
                  before committing
                </p>
              </div>
            </div>

            {importError && (
              <div className="alert alert-error" role="alert">
                <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
                <div className="alert-body">{importError}</div>
              </div>
            )}
            {importSuccess && (
              <div className="alert alert-success" role="status">
                <CheckCircle2 size={16} strokeWidth={1.5} aria-hidden="true" />
                <div className="alert-body">{importSuccess}</div>
              </div>
            )}

            {!activeTerm ? (
              <EmptyState
                icon={<FileSpreadsheet size={18} strokeWidth={1.5} />}
                title="Select an academic term"
                description="Create or choose an active term before uploading a workbook."
              />
            ) : (
              <form onSubmit={handleUploadPreview} className="stack" style={{ gap: 16 }}>
                <FileDropzone
                  id="workbook-file"
                  label="Timetable Excel Workbook (.xlsx)"
                  file={selectedFile}
                  onFileChange={(f) => {
                    setSelectedFile(f);
                    setImportError(null);
                  }}
                />
                <div className="row">
                  <button
                    type="submit"
                    className="btn btn-primary"
                    disabled={!selectedFile || previewMutation.isPending}
                  >
                    <Upload size={15} strokeWidth={1.5} aria-hidden="true" />
                    <span>
                      {previewMutation.isPending ? "Validating workbook…" : "Upload & Preview"}
                    </span>
                  </button>
                </div>
              </form>
            )}

            {preview && (
              <div data-testid="import-preview-panel">
                <hr className="card-divider" />
                <div className="card-header">
                  <h3 className="card-title">Preview Report — Batch #{preview.batch_id}</h3>
                  <span className={`badge ${preview.ok ? "badge-success" : "badge-danger"}`}>
                    {preview.ok ? "Valid — Ready to Confirm" : "Blocked — Validation Errors"}
                  </span>
                </div>

                <div className="summary-ribbon" style={{ boxShadow: "none" }}>
                  <div className="summary-ribbon-item">
                    <div className="summary-ribbon-label">Sections</div>
                    <div className="summary-ribbon-value">{preview.counts.sections}</div>
                  </div>
                  <div className="summary-ribbon-item">
                    <div className="summary-ribbon-label">Courses</div>
                    <div className="summary-ribbon-value">{preview.counts.courses}</div>
                  </div>
                  <div className="summary-ribbon-item">
                    <div className="summary-ribbon-label">Teachers</div>
                    <div className="summary-ribbon-value">{preview.counts.teachers}</div>
                  </div>
                  <div className="summary-ribbon-item">
                    <div className="summary-ribbon-label">Rooms</div>
                    <div className="summary-ribbon-value">{preview.counts.rooms}</div>
                  </div>
                  <div className="summary-ribbon-item">
                    <div className="summary-ribbon-label">Offerings</div>
                    <div className="summary-ribbon-value">{preview.counts.offerings}</div>
                  </div>
                  <div className="summary-ribbon-item">
                    <div className="summary-ribbon-label">Errors</div>
                    <div
                      className="summary-ribbon-value"
                      style={{
                        color: preview.counts.errors > 0 ? "var(--danger)" : "var(--success)",
                      }}
                    >
                      {preview.counts.errors}
                    </div>
                  </div>
                  <div className="summary-ribbon-item">
                    <div className="summary-ribbon-label">Warnings</div>
                    <div className="summary-ribbon-value">{preview.counts.warnings}</div>
                  </div>
                </div>

                {preview.settings_changes && preview.settings_changes.length > 0 && (
                  <div style={{ marginBottom: 16 }} data-testid="import-settings-changes">
                    <h4 style={{ margin: "0 0 4px", fontSize: "0.9375rem", fontWeight: 600 }}>
                      Settings this import will change ({preview.settings_changes.length})
                    </h4>
                    <p
                      className="field-hint"
                      style={{ margin: "0 0 10px" }}
                    >
                      Keys omitted from the workbook keep their current Solver Settings values.
                    </p>
                    <div className="table-wrap">
                      <table className="data-table data-table-compact">
                        <thead>
                          <tr>
                            <th>Setting</th>
                            <th>Current</th>
                            <th>New</th>
                          </tr>
                        </thead>
                        <tbody>
                          {preview.settings_changes.map((chg) => (
                            <tr key={`set-${chg.key}`}>
                              <td>
                                <div style={{ fontWeight: 600 }}>{chg.label}</div>
                                <div
                                  className="mono"
                                  style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}
                                >
                                  {chg.key}
                                </div>
                              </td>
                              <td className="mono">
                                {formatSettingValue(chg.key, chg.current_value)}
                              </td>
                              <td className="mono" style={{ fontWeight: 600 }}>
                                {formatSettingValue(chg.key, chg.new_value)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {!preview.ok && preview.looks_like_exam_sheet && (
                  <div className="alert alert-info" role="status" data-testid="exam-sheet-hint">
                    <FileSpreadsheet size={16} strokeWidth={1.5} aria-hidden="true" />
                    <div className="alert-body">
                      <strong>This looks like a BDU flat exam schedule.</strong>{" "}
                      This page imports class timetable workbooks. To check an exam sheet for
                      clashes and date issues, open{" "}
                      <Link
                        to="/staff/timetable/exams?tab=validate"
                        style={{ fontWeight: 600, textDecoration: "underline" }}
                      >
                        Exam Schedule → Validate BDU Sheet
                      </Link>
                      .
                    </div>
                  </div>
                )}

                {!preview.ok && (
                  <div className="alert alert-error" role="alert" data-guide-target="import-errors">
                    <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
                    <div className="alert-body">
                      Cannot commit this workbook while {preview.counts.errors} validation error(s)
                      exist. Fix the rows listed below in Excel and upload again.
                    </div>
                  </div>
                )}

                {preview.errors.length > 0 && (
                  <div style={{ marginBottom: 16 }}>
                    <h4
                      style={{
                        margin: "0 0 8px",
                        color: "var(--danger)",
                        fontSize: "0.9375rem",
                        fontWeight: 600,
                      }}
                    >
                      Errors ({preview.errors.length})
                    </h4>
                    <div className="table-wrap">
                      <table className="data-table data-table-compact">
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
                              <td className="num mono">{err.row}</td>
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
                  <div style={{ marginBottom: 16 }}>
                    <h4
                      style={{
                        margin: "0 0 8px",
                        color: "var(--warning)",
                        fontSize: "0.9375rem",
                        fontWeight: 600,
                      }}
                    >
                      Warnings ({preview.warnings.length})
                    </h4>
                    <div className="table-wrap">
                      <table className="data-table data-table-compact">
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
                              <td className="num mono">{w.row}</td>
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
                  <div style={{ marginBottom: 16 }}>
                    <h4 style={{ margin: "0 0 8px", fontSize: "0.9375rem", fontWeight: 600 }}>
                      Duplicates ({preview.duplicates.length})
                    </h4>
                    <div className="table-wrap">
                      <table className="data-table data-table-compact">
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
                              <td className="num mono">{d.row}</td>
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
                  <div style={{ marginBottom: 16 }}>
                    <h4 style={{ margin: "0 0 8px", fontSize: "0.9375rem", fontWeight: 600 }}>
                      Changed Values ({preview.changed_values.length})
                    </h4>
                    <div className="table-wrap">
                      <table className="data-table data-table-compact">
                        <thead>
                          <tr>
                            <th className="num">Row</th>
                            <th>Changes</th>
                          </tr>
                        </thead>
                        <tbody>
                          {preview.changed_values.map((cv, idx) => (
                            <tr key={`chg-${idx}`}>
                              <td className="num mono">{cv.row}</td>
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

                {hasMatchCandidates && (
                  <section
                    aria-labelledby="lecturer-match-heading"
                    data-testid="lecturer-match-panel"
                    data-guide-target="lecturer-matches"
                    className="inset-band"
                    style={{
                      marginBottom: 16,
                      padding: "16px 18px",
                      background: hasUnresolvedMatches
                        ? "var(--warning-soft)"
                        : "var(--success-soft)",
                    }}
                  >
                    <div
                      className="row"
                      style={{
                        justifyContent: "space-between",
                        alignItems: "flex-start",
                        gap: 12,
                        marginBottom: 10,
                        flexWrap: "wrap",
                      }}
                    >
                      <div style={{ flex: "1 1 280px", minWidth: 0 }}>
                        <h4
                          id="lecturer-match-heading"
                          style={{
                            margin: 0,
                            fontSize: "1rem",
                            fontWeight: 600,
                            color: "var(--text)",
                          }}
                        >
                          Confirm similar lecturer matches (required)
                        </h4>
                        <p
                          style={{
                            margin: "4px 0 0",
                            fontSize: "0.875rem",
                            color: "var(--text-secondary)",
                            lineHeight: 1.5,
                          }}
                        >
                          Similar lecturers already exist in the campus directory. Nothing is
                          auto-merged — choose whether to link each incoming lecturer to an existing
                          record or create a separate lecturer.
                        </p>
                      </div>
                      <span
                        className={`badge ${hasUnresolvedMatches ? "badge-warning" : "badge-success"}`}
                        style={{ fontVariantNumeric: "tabular-nums" }}
                        data-testid="lecturer-match-progress"
                      >
                        {resolvedMatchCount} of {matchGroups.length} resolved
                      </span>
                    </div>

                    <div
                      className="row"
                      style={{ gap: 8, marginBottom: 12, flexWrap: "wrap" }}
                      data-testid="lecturer-match-bulk-actions"
                    >
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={exactMatchGroups.length === 0 || !hasUnresolvedMatches}
                        onClick={handleLinkAllExact}
                      >
                        Link all exact matches
                        {exactMatchGroups.length > 0 ? ` (${exactMatchGroups.length})` : ""}
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={!hasUnresolvedMatches}
                        onClick={handleTreatRemainingAsNew}
                      >
                        Treat all remaining as new
                      </button>
                    </div>

                    <div>
                      {matchGroups.map((group, groupIdx) => {
                        const current = lecturerResolutions[group.incoming_name];
                        const radioGroupName = `lecturer-match-${groupIdx}`;
                        return (
                          <fieldset
                            key={group.incoming_name}
                            data-testid={`lecturer-match-group-${groupIdx}`}
                            style={{
                              margin: 0,
                              padding: "14px 0 10px",
                              border: 0,
                              borderTop: "1px solid var(--border)",
                            }}
                          >
                            <legend
                              style={{
                                padding: 0,
                                marginBottom: 8,
                                fontSize: "0.9375rem",
                                fontWeight: 600,
                                color: "var(--text)",
                                display: "flex",
                                flexWrap: "wrap",
                                alignItems: "center",
                                gap: 8,
                              }}
                            >
                              <span>{group.incoming_name}</span>
                              {group.staff_id && (
                                <span className="mono badge badge-neutral">
                                  Staff ID: {group.staff_id}
                                </span>
                              )}
                            </legend>

                            <div className="stack" style={{ gap: 6 }}>
                              {group.candidates.slice(0, 3).map((cand) => {
                                const selected =
                                  current?.action === "link" &&
                                  current.campus_lecturer_id === cand.campus_lecturer_id;
                                const displayName = formatCandidateDisplayName(cand);
                                const facultiesText = cand.faculties.join(", ");
                                const reasonLabel = formatCandidateReason(cand.reason);
                                const scoreLabel = formatCandidateScore(cand.score);
                                return (
                                  <label
                                    key={cand.campus_lecturer_id}
                                    style={{
                                      display: "flex",
                                      alignItems: "flex-start",
                                      gap: 10,
                                      padding: "9px 12px",
                                      borderRadius: "var(--radius-sm)",
                                      background: selected
                                        ? "var(--brand-soft)"
                                        : "var(--bg-surface)",
                                      outline: selected ? "1px solid var(--brand-border)" : "none",
                                      cursor: "pointer",
                                      color: "var(--text)",
                                    }}
                                  >
                                    <input
                                      type="radio"
                                      name={radioGroupName}
                                      checked={selected}
                                      onChange={() =>
                                        setLecturerResolutions((prev) => ({
                                          ...prev,
                                          [group.incoming_name]: {
                                            action: "link",
                                            campus_lecturer_id: cand.campus_lecturer_id,
                                          },
                                        }))
                                      }
                                      style={{
                                        marginTop: 4,
                                        accentColor: "var(--brand)",
                                        flexShrink: 0,
                                      }}
                                    />
                                    <span
                                      style={{
                                        display: "flex",
                                        flexDirection: "column",
                                        gap: 4,
                                        minWidth: 0,
                                      }}
                                    >
                                      <span style={{ fontSize: "0.875rem", fontWeight: 500 }}>
                                        Link to existing campus lecturer:{" "}
                                        <strong>{displayName}</strong>
                                        {facultiesText ? ` (${facultiesText})` : ""}
                                      </span>
                                      <span
                                        style={{
                                          display: "flex",
                                          flexWrap: "wrap",
                                          alignItems: "center",
                                          gap: 6,
                                          fontSize: "0.8125rem",
                                          color: "var(--text-secondary)",
                                        }}
                                      >
                                        {cand.staff_id && (
                                          <span className="mono badge badge-neutral">
                                            ID: {cand.staff_id}
                                          </span>
                                        )}
                                        {(reasonLabel || scoreLabel) && (
                                          <span className="badge badge-warning">
                                            {[reasonLabel, scoreLabel].filter(Boolean).join(" · ")}
                                          </span>
                                        )}
                                      </span>
                                    </span>
                                  </label>
                                );
                              })}

                              <label
                                style={{
                                  display: "flex",
                                  alignItems: "center",
                                  gap: 10,
                                  padding: "9px 12px",
                                  borderRadius: "var(--radius-sm)",
                                  background:
                                    current?.action === "create_new"
                                      ? "var(--brand-soft)"
                                      : "var(--bg-surface)",
                                  outline:
                                    current?.action === "create_new"
                                      ? "1px solid var(--brand-border)"
                                      : "none",
                                  cursor: "pointer",
                                  color: "var(--text)",
                                }}
                              >
                                <input
                                  type="radio"
                                  name={radioGroupName}
                                  checked={current?.action === "create_new"}
                                  onChange={() =>
                                    setLecturerResolutions((prev) => ({
                                      ...prev,
                                      [group.incoming_name]: { action: "create_new" },
                                    }))
                                  }
                                  style={{ accentColor: "var(--brand)", flexShrink: 0 }}
                                />
                                <span style={{ fontSize: "0.875rem", fontWeight: 500 }}>
                                  Create as separate lecturer
                                </span>
                              </label>
                            </div>
                          </fieldset>
                        );
                      })}
                    </div>
                  </section>
                )}

                <div
                  className="row"
                  style={{
                    justifyContent: "space-between",
                    alignItems: "flex-end",
                    marginTop: 16,
                    gap: 12,
                    flexWrap: "wrap",
                  }}
                >
                  <div className="stack" style={{ gap: 8 }}>
                    <label className="check-chip">
                      <input
                        type="checkbox"
                        checked={allowDelete}
                        onChange={(e) => setAllowDelete(e.target.checked)}
                      />
                      <span>
                        Remove records missing from this workbook (re-imports update and add by
                        default)
                      </span>
                    </label>
                    {preview.ok && hasUnresolvedMatches && (
                      <p
                        role="status"
                        data-testid="lecturer-match-helper"
                        style={{
                          margin: 0,
                          fontSize: "0.875rem",
                          color: "var(--warning)",
                          fontWeight: 600,
                        }}
                      >
                        Confirm Import is disabled until{" "}
                        {unresolvedMatchCount === 1
                          ? "the 1 remaining similar lecturer match is"
                          : `all ${unresolvedMatchCount} remaining similar lecturer matches are`}{" "}
                        resolved above.
                      </p>
                    )}
                  </div>

                  <div className="row">
                    <button
                      type="button"
                      className="btn"
                      disabled={cancelMutation.isPending}
                      onClick={handleCancelPreview}
                    >
                      {cancelMutation.isPending ? "Cancelling…" : "Cancel"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary"
                      data-guide-target="confirm-import-btn"
                      disabled={!preview.ok || confirmMutation.isPending || hasUnresolvedMatches}
                      onClick={() =>
                        confirmMutation.mutate({
                          termId: preview.term_id,
                          batchId: preview.batch_id,
                          del: allowDelete,
                          resolutions: hasMatchCandidates ? lecturerResolutions : undefined,
                        })
                      }
                    >
                      <CheckCircle2 size={15} strokeWidth={1.5} aria-hidden="true" />
                      <span>{confirmMutation.isPending ? "Committing…" : "Confirm Import"}</span>
                    </button>
                  </div>
                </div>
              </div>
            )}
          </section>

          {/* Per-Term Import History */}
          <section
            className="card"
            style={{ marginBottom: 0 }}
            aria-labelledby="import-history-heading"
          >
            <div className="card-header">
              <h2 id="import-history-heading" className="card-title">
                Import History {activeTerm ? `— ${activeTerm.name}` : ""}
              </h2>
            </div>

            {!activeTerm ? (
              <p style={{ color: "var(--text-muted)", margin: 0, fontSize: "0.875rem" }}>
                Select a term to view its workbook import history.
              </p>
            ) : historyQuery.isLoading ? (
              <p style={{ color: "var(--text-muted)", margin: 0, fontSize: "0.875rem" }}>
                Loading import history…
              </p>
            ) : !historyQuery.data || historyQuery.data.length === 0 ? (
              <EmptyState
                icon={<History size={18} strokeWidth={1.5} />}
                title="No imports recorded for this term"
                description="Uploaded workbooks, previews, cancellations, and committed imports for this term will appear here."
              />
            ) : (
              <div className="table-wrap">
                <table className="data-table data-table-compact">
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
                        <td style={{ fontWeight: 600 }}>{b.filename || "workbook.xlsx"}</td>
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
                        <td
                          style={{
                            color: "var(--text-secondary)",
                            fontVariantNumeric: "tabular-nums",
                          }}
                        >
                          {(() => {
                            const entries = Object.entries(b.counts || {}).filter(([k]) =>
                              [
                                "sections",
                                "courses",
                                "teachers",
                                "rooms",
                                "offerings",
                                "errors",
                              ].includes(k)
                            );
                            if (entries.length === 0) return "—";
                            return entries.map(([k, v], i) => (
                              <React.Fragment key={k}>
                                {i > 0 && " · "}
                                <span style={{ whiteSpace: "nowrap" }}>
                                  {k}: {v}
                                </span>
                              </React.Fragment>
                            ));
                          })()}
                        </td>
                        <td
                          className="mono"
                          style={{ fontSize: "0.8125rem", color: "var(--text-secondary)" }}
                        >
                          {b.committed_at
                            ? formatLocalDateTime(b.committed_at)
                            : b.created_at
                              ? formatLocalDateTime(b.created_at)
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

        {/* Secondary Column: Academic Terms Selector + Create Term */}
        <div className="stack" style={{ gap: 20 }}>
          <section
            className="card"
            style={{ marginBottom: 0 }}
            aria-labelledby="terms-list-heading"
          >
            <div className="card-header">
              <h2 id="terms-list-heading" className="card-title">
                Academic Terms ({terms.length})
              </h2>
            </div>

            {isAdmin && faculties.length > 0 && (
              <div className="field" style={{ marginBottom: 14 }}>
                <label htmlFor="terms-faculty-filter">Filter by Faculty</label>
                <select
                  id="terms-faculty-filter"
                  className="select"
                  value={filterFacultyId ?? ""}
                  onChange={(e) => {
                    const val = e.target.value ? Number(e.target.value) : null;
                    setFilterFacultyId(val);
                    setPreview(null);
                    setLecturerResolutions({});
                  }}
                >
                  <option value="">All faculties</option>
                  {faculties.map((f) => (
                    <option key={f.id} value={f.id}>
                      {f.name} ({f.code})
                    </option>
                  ))}
                </select>
              </div>
            )}

            {termsQuery.isLoading && (
              <p style={{ color: "var(--text-muted)", margin: 0 }}>Loading terms…</p>
            )}
            {termsQuery.isError && !isUnscoped403 && (
              <div className="alert alert-error" role="alert">
                <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
                <div className="alert-body">Failed to load terms.</div>
              </div>
            )}
            {!termsQuery.isLoading && !termsQuery.isError && terms.length === 0 && (
              <EmptyState
                icon={<CalendarPlus size={18} strokeWidth={1.5} />}
                title="No academic terms yet"
                description={
                  showCreateTermAtTop
                    ? "Create your first academic term above to begin importing course offerings."
                    : "Create your first academic term below to begin importing course offerings."
                }
              />
            )}

            {terms.length > 0 && (
              <div style={{ borderTop: "1px solid var(--border)" }}>
                {terms.map((t) => {
                  const isActive = t.id === selectedTermId;
                  const daysStr = formatWorkingDays(t.working_days);
                  const facultyLabel = t.faculty_name || t.faculty_code;
                  return (
                    <div
                      key={t.id}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 12,
                        padding: isActive ? "12px 12px" : "12px 4px",
                        borderBottom: "1px solid var(--border)",
                        background: isActive ? "var(--brand-soft)" : "transparent",
                        borderRadius: isActive ? "var(--radius-sm)" : 0,
                      }}
                    >
                      <div className="term-row-info">
                        <div className="row" style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                          <div className="term-row-name">{t.name}</div>
                          {facultyLabel && (
                            <span className="badge badge-neutral" title={t.faculty_code}>
                              {facultyLabel}
                            </span>
                          )}
                        </div>
                        <div className="term-row-meta">
                          {[t.academic_year, t.semester, daysStr].filter(Boolean).join(" · ")}
                        </div>
                      </div>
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
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {!showCreateTermAtTop && createTermCard}
        </div>
      </div>

      {isAdmin && showAddFaculty && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="add-faculty-modal-title"
          data-testid="add-faculty-modal"
          onClick={(e) => {
            if (e.target === e.currentTarget) {
              setShowAddFaculty(false);
              setFacultyModalError(null);
            }
          }}
        >
          <div className="modal-panel" style={{ maxWidth: 480 }}>
            <div className="modal-header">
              <div>
                <h2 id="add-faculty-modal-title" className="card-title">
                  Add Faculty
                </h2>
                <p className="card-desc">
                  Create a new faculty to isolate its terms, departments, and published schedules
                </p>
              </div>
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                aria-label="Close Add Faculty modal"
                onClick={() => {
                  setShowAddFaculty(false);
                  setFacultyModalError(null);
                }}
              >
                <X size={16} strokeWidth={1.5} aria-hidden="true" />
              </button>
            </div>

            <form onSubmit={handleAddFacultySubmit}>
              <div className="modal-body">
                {facultyModalError && (
                  <div className="alert alert-error" role="alert">
                    <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
                    <div className="alert-body">{facultyModalError}</div>
                  </div>
                )}

                <div className="field">
                  <label htmlFor="faculty-code">Faculty Code</label>
                  <input
                    id="faculty-code"
                    className="input mono"
                    autoComplete="off"
                    spellCheck={false}
                    placeholder="e.g. ENGINEERING…"
                    value={newFacultyCode}
                    onChange={(e) => setNewFacultyCode(e.target.value)}
                    required
                  />
                </div>

                <div className="field">
                  <label htmlFor="faculty-name">Faculty Name</label>
                  <input
                    id="faculty-name"
                    className="input"
                    autoComplete="off"
                    placeholder="e.g. Faculty of Engineering…"
                    value={newFacultyName}
                    onChange={(e) => setNewFacultyName(e.target.value)}
                    required
                  />
                </div>

                <div className="field">
                  <label htmlFor="faculty-short-name">Short Name (optional)</label>
                  <input
                    id="faculty-short-name"
                    className="input"
                    autoComplete="off"
                    placeholder="e.g. Engineering…"
                    value={newFacultyShortName}
                    onChange={(e) => setNewFacultyShortName(e.target.value)}
                  />
                </div>
              </div>

              <div className="modal-footer">
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setShowAddFaculty(false);
                    setFacultyModalError(null);
                  }}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={createFacultyMutation.isPending}
                >
                  <Plus size={15} strokeWidth={1.5} aria-hidden="true" />
                  <span>{createFacultyMutation.isPending ? "Creating…" : "Create Faculty"}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
