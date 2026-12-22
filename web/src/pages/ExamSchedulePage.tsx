import React, { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Code2,
  Download,
  FileCheck2,
  FileSpreadsheet,
  GraduationCap,
  Info,
  Play,
  Plus,
  Save,
  Sparkles,
  Trash2,
  Upload,
  XCircle,
} from "lucide-react";
import {
  api,
  ApiError,
  BduExamSheetValidationResponse,
  ExamExcelLayout,
  ExamFromOfferingsPreviewResponse,
  ExamPdfLayout,
  ExamSetupResponse,
  ExamWorkbookPreviewResponse,
} from "../api/client";
import { ExportExamModal } from "../components/ExportExamModal";
import { EmptyState, FileDropzone, useDocumentTitle } from "../components/ui";
import { formatLocalDateTime } from "../utils/datetime";
import { triggerBlobDownload } from "../utils/download";
import { formatSolverQuality } from "../utils/solverQuality";
import { getSavedTermId, setSavedTermId } from "../utils/termStorage";

interface ExamSlotDraft {
  code: string;
  label: string;
  sort_order: number;
  start_time: string;
  duration_minutes: string;
}

interface InvigilatorDraft {
  name: string;
  available_days: string[];
}

interface ExamItemDraft {
  code: string;
  course_code: string;
  course_name: string;
  section_codes_text: string;
  common_group: string;
  invigilators: string[];
  min_capacity: number;
  allowed_slots: string[];
}

interface ExamSetupDraft {
  exam_days: string[];
  slots: ExamSlotDraft[];
  invigilators: InvigilatorDraft[];
  exams: ExamItemDraft[];
}

const DEFAULT_DRAFT: ExamSetupDraft = {
  exam_days: ["Day 1", "Day 2", "Day 3", "Day 4", "Day 5"],
  slots: [
    { code: "AM", label: "Morning (2:30-5:30 EC)", sort_order: 1, start_time: "2:30", duration_minutes: "180" },
    { code: "PM", label: "Afternoon (8:00-11:00 EC)", sort_order: 2, start_time: "8:00", duration_minutes: "180" },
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
      section_codes_text: "CS-2A",
      common_group: "",
      invigilators: ["Invigilator 1"],
      min_capacity: 30,
      allowed_slots: [],
    },
  ],
};

function setupResponseToDraft(res: ExamSetupResponse): ExamSetupDraft {
  return {
    exam_days: res.exam_days.length > 0 ? [...res.exam_days] : [...DEFAULT_DRAFT.exam_days],
    slots:
      res.slots.length > 0
        ? res.slots.map((s) => ({
            code: s.code,
            label: s.label,
            sort_order: s.sort_order,
            start_time: s.start_time ?? "",
            duration_minutes: s.duration_minutes != null ? String(s.duration_minutes) : "",
          }))
        : [...DEFAULT_DRAFT.slots],
    invigilators: res.invigilators.map((i) => ({
      name: i.name,
      available_days: [...i.available_days],
    })),
    exams: res.exams.map((ex) => ({
      code: ex.code,
      course_code: ex.course_code,
      course_name: ex.course_name,
      section_codes_text: ex.section_codes.join(", "),
      common_group: ex.common_group || "",
      invigilators: [...ex.invigilators],
      min_capacity: ex.min_capacity,
      allowed_slots: [...(ex.allowed_slots ?? [])],
    })),
  };
}

function draftToPayload(draft: ExamSetupDraft) {
  return {
    exam_days: draft.exam_days.map((d) => d.trim()).filter(Boolean),
    slots: draft.slots.map((s, idx) => ({
      code: s.code.trim(),
      label: s.label.trim(),
      sort_order: Number.isFinite(Number(s.sort_order)) ? Number(s.sort_order) : idx,
      start_time: s.start_time.trim() || null,
      duration_minutes: s.duration_minutes.trim() ? Number(s.duration_minutes.trim()) : null,
    })),
    invigilators: draft.invigilators
      .filter((inv) => inv.name.trim())
      .map((inv) => ({
        name: inv.name.trim(),
        available_days: inv.available_days.filter((d) => draft.exam_days.includes(d)),
      })),
    exams: draft.exams.map((ex) => ({
      code: ex.code.trim(),
      course_code: ex.course_code.trim(),
      course_name: ex.course_name.trim(),
      section_codes: ex.section_codes_text
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
      common_group: ex.common_group.trim(),
      invigilators: ex.invigilators,
      min_capacity: Number.isFinite(Number(ex.min_capacity)) ? Number(ex.min_capacity) : 0,
      allowed_slots: ex.allowed_slots.filter((c) => draft.slots.some((s) => s.code.trim() === c)),
    })),
  };
}

function validateDraft(draft: ExamSetupDraft): string[] {
  const issues: string[] = [];
  const days = draft.exam_days.map((d) => d.trim()).filter(Boolean);
  if (days.length === 0) issues.push("Add at least one exam day.");
  if (draft.slots.length === 0) issues.push("Add at least one exam slot.");
  draft.slots.forEach((s, i) => {
    if (!s.code.trim() || !s.label.trim()) {
      issues.push(`Slot #${i + 1} needs both a code and a time label.`);
    }
  });
  if (draft.exams.length === 0) issues.push("Add at least one exam.");
  draft.exams.forEach((ex, i) => {
    if (!ex.code.trim()) issues.push(`Exam #${i + 1} is missing an exam code.`);
    if (!ex.course_code.trim() || !ex.course_name.trim()) {
      issues.push(`Exam #${i + 1} needs both a course code and course name.`);
    }
    const secs = ex.section_codes_text
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    if (secs.length === 0) issues.push(`Exam #${i + 1} needs at least one section code.`);
    if (!Number.isFinite(ex.min_capacity) || ex.min_capacity < 0) {
      issues.push(`Exam #${i + 1} minimum capacity must be 0 (auto from enrollment) or higher.`);
    }
  });
  return issues;
}

export function ExamSchedulePage({ pollIntervalMs = 1000 }: { pollIntervalMs?: number }) {
  useDocumentTitle("Exam Schedule");

  const queryClient = useQueryClient();
  const [selectedTermId, setSelectedTermId] = useState<number | null>(() => getSavedTermId());
  const [timeLimit, setTimeLimit] = useState("60");
  const [draft, setDraft] = useState<ExamSetupDraft>(DEFAULT_DRAFT);
  const [validationIssues, setValidationIssues] = useState<string[]>([]);
  const [showAdvancedJson, setShowAdvancedJson] = useState(false);
  const [advancedJson, setAdvancedJson] = useState(() =>
    JSON.stringify(draftToPayload(DEFAULT_DRAFT), null, 2)
  );
  const [activeJobId, setActiveJobId] = useState<number | null>(null);
  const [banner, setBanner] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [setupWarnings, setSetupWarnings] = useState<string[]>([]);

  // Stage E3: Exam Workbook Import, Derive from Class Offerings, Validate BDU Sheet
  const [searchParams] = useSearchParams();
  const requestedTab = searchParams.get("tab");
  const initialTab: "workbook" | "offerings" | "validate" =
    requestedTab === "validate" || requestedTab === "offerings" || requestedTab === "workbook"
      ? requestedTab
      : "workbook";
  const [importTab, setImportTab] = useState<"workbook" | "offerings" | "validate">(initialTab);
  useEffect(() => {
    if (requestedTab === "validate" || requestedTab === "offerings" || requestedTab === "workbook") {
      setImportTab(requestedTab);
    }
  }, [requestedTab]);
  const [examFile, setExamFile] = useState<File | null>(null);
  const [examPreview, setExamPreview] = useState<ExamWorkbookPreviewResponse | null>(null);
  const [offeringsPreview, setOfferingsPreview] = useState<ExamFromOfferingsPreviewResponse | null>(null);
  const [bduFile, setBduFile] = useState<File | null>(null);
  const [saveBduDraft, setSaveBduDraft] = useState(false);
  const [bduResult, setBduResult] = useState<BduExamSheetValidationResponse | null>(null);

  // Stage E4: Exam Export Layout Picker Modal
  const [exportModal, setExportModal] = useState<{
    versionId: number;
    versionNumber: number;
    isPublished: boolean;
    format: "pdf" | "excel";
  } | null>(null);
  const [exportBusy, setExportBusy] = useState(false);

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

  const setupQuery = useQuery({
    queryKey: ["timetable", "exams", "setup", selectedTermId],
    queryFn: () => api.getExamSetup(selectedTermId!),
    enabled: Boolean(selectedTermId),
    retry: false,
  });

  useEffect(() => {
    const saved = setupQuery.data;
    if (!saved) return;
    if (saved.has_setup) {
      const next = setupResponseToDraft(saved);
      setDraft(next);
      setAdvancedJson(JSON.stringify(draftToPayload(next), null, 2));
    } else {
      setDraft(DEFAULT_DRAFT);
      setAdvancedJson(JSON.stringify(draftToPayload(DEFAULT_DRAFT), null, 2));
    }
    setSetupWarnings([]);
  }, [setupQuery.data]);

  const versionsQuery = useQuery({
    queryKey: ["timetable", "versions", selectedTermId, "exam"],
    queryFn: () => api.listVersions(selectedTermId!, "exam"),
    enabled: Boolean(selectedTermId),
  });

  const examBatchesQuery = useQuery({
    queryKey: ["timetable", "exams", "import-batches", selectedTermId],
    queryFn: () => api.listExamImportBatches(selectedTermId!),
    enabled: Boolean(selectedTermId),
    retry: false,
  });

  const previewExamWorkbookMutation = useMutation({
    mutationFn: ({ termId, file }: { termId: number; file: File }) =>
      api.previewExamWorkbook(termId, file),
    onSuccess: (res) => {
      setExamPreview(res);
      setBanner(null);
      queryClient.invalidateQueries({
        queryKey: ["timetable", "exams", "import-batches", selectedTermId],
      });
    },
    onError: (err) => {
      setBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Failed to preview exam workbook.",
      });
    },
  });

  const confirmExamWorkbookMutation = useMutation({
    mutationFn: ({ termId, batchId }: { termId: number; batchId: number }) =>
      api.confirmExamWorkbook(termId, batchId, false),
    onSuccess: (res) => {
      setExamPreview(null);
      setExamFile(null);
      setSetupWarnings(res.warnings ?? []);
      setBanner({
        kind: "success",
        text: `Imported exam workbook: ${res.counts.exams ?? 0} exam(s), ${res.counts.slots ?? 0} slot(s), ${res.counts.days ?? 0} day(s).`,
      });
      queryClient.invalidateQueries({ queryKey: ["timetable", "exams", "setup", selectedTermId] });
      queryClient.invalidateQueries({
        queryKey: ["timetable", "exams", "import-batches", selectedTermId],
      });
    },
    onError: (err) => {
      setBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Failed to confirm exam workbook.",
      });
    },
  });

  const cancelExamWorkbookMutation = useMutation({
    mutationFn: ({ termId, batchId }: { termId: number; batchId: number }) =>
      api.cancelExamWorkbook(termId, batchId),
    onSuccess: () => {
      setExamPreview(null);
      setBanner({ kind: "success", text: "Exam import preview cancelled." });
      queryClient.invalidateQueries({
        queryKey: ["timetable", "exams", "import-batches", selectedTermId],
      });
    },
  });

  const previewOfferingsMutation = useMutation({
    mutationFn: (termId: number) => api.previewExamsFromOfferings(termId),
    onSuccess: (res) => {
      setOfferingsPreview(res);
      setBanner(null);
    },
    onError: (err) => {
      setBanner({
        kind: "error",
        text:
          err instanceof ApiError
            ? err.message
            : "Could not derive exams from class offerings.",
      });
    },
  });

  const confirmOfferingsMutation = useMutation({
    mutationFn: (termId: number) => api.confirmExamsFromOfferings(termId, false),
    onSuccess: (res) => {
      setOfferingsPreview(null);
      setSetupWarnings(res.warnings ?? []);
      setBanner({
        kind: "success",
        text: `Saved ${res.counts.exams ?? 0} exam(s) derived from class offerings (${res.counts.common_groups ?? 0} common course group(s)).`,
      });
      queryClient.invalidateQueries({ queryKey: ["timetable", "exams", "setup", selectedTermId] });
    },
    onError: (err) => {
      setBanner({
        kind: "error",
        text:
          err instanceof ApiError
            ? err.message
            : "Could not save exams derived from class offerings.",
      });
    },
  });

  const validateBduSheetMutation = useMutation({
    mutationFn: ({ termId, file, saveDraft }: { termId: number; file: File; saveDraft: boolean }) =>
      api.validateBduExamSheet(termId, file, saveDraft),
    onSuccess: (res) => {
      setBduResult(res);
      setBanner(
        res.ok
          ? { kind: "success", text: `Validated ${res.rows_parsed} exam row(s) with 0 issues.` }
          : {
              kind: "error",
              text: `Checked ${res.rows_parsed} row(s): found ${res.counts.violations} schedule violation(s) and ${res.counts.errors} format error(s).`,
            }
      );
      if (res.draft_version_id) {
        queryClient.invalidateQueries({
          queryKey: ["timetable", "versions", selectedTermId, "exam"],
        });
      }
    },
    onError: (err) => {
      setBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Could not validate BDU exam sheet.",
      });
    },
  });

  const handleDownloadExamTemplate = async () => {
    setBanner(null);
    try {
      const blob = await api.downloadExamTemplate();
      triggerBlobDownload(blob, "bdu_exam_template.xlsx");
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Could not download exam template.",
      });
    }
  };

  const versionList = versionsQuery.data ?? [];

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
    mutationFn: (payload: ReturnType<typeof draftToPayload>) =>
      api.setupExams(selectedTermId!, payload),
    onSuccess: (res) => {
      setValidationIssues([]);
      setSetupWarnings(res.warnings ?? []);
      setBanner({
        kind: "success",
        text: `Saved exam setup: ${res.exams} exam(s) across ${res.slots} daily slot(s).`,
      });
      queryClient.invalidateQueries({
        queryKey: ["timetable", "exams", "setup", selectedTermId],
      });
    },
    onError: (err) => {
      setBanner({
        kind: "error",
        text:
          err instanceof ApiError
            ? err.message
            : err instanceof Error
              ? err.message
              : "Could not save exam setup.",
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

  const handleSaveStructured = (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedTermId) return;
    const issues = validateDraft(draft);
    if (issues.length > 0) {
      setValidationIssues(issues);
      setBanner(null);
      return;
    }
    const payload = draftToPayload(draft);
    setAdvancedJson(JSON.stringify(payload, null, 2));
    setupMutation.mutate(payload);
  };

  const handleSaveAdvancedJson = () => {
    if (!selectedTermId) return;
    try {
      const parsed = JSON.parse(advancedJson);
      setValidationIssues([]);
      setupMutation.mutate(parsed);
    } catch {
      setBanner({ kind: "error", text: "Advanced JSON is not valid JSON." });
    }
  };

  const handleExport = async (
    versionId: number,
    versionNumber: number,
    format: "pdf" | "excel",
    pdfLayout: ExamPdfLayout = "bdu",
    excelLayout: ExamExcelLayout = "bdu"
  ) => {
    setBanner(null);
    setExportBusy(true);
    try {
      const blob =
        format === "pdf"
          ? await api.exportExamPdf(versionId, pdfLayout)
          : await api.exportExamExcel(versionId, excelLayout);
      const suffix =
        format === "pdf"
          ? pdfLayout === "full"
            ? ""
            : `_${pdfLayout}`
          : excelLayout === "master"
            ? ""
            : `_${excelLayout}`;
      triggerBlobDownload(
        blob,
        `exam_timetable_v${versionNumber}${suffix}.${format === "pdf" ? "pdf" : "xlsx"}`
      );
      setExportModal(null);
      setBanner({
        kind: "success",
        text: `Exam ${format === "pdf" ? "PDF" : "Excel"} downloaded.`,
      });
    } catch (err) {
      setBanner({
        kind: "error",
        text:
          err instanceof ApiError
            ? err.message
            : `Failed to export exam ${format === "pdf" ? "PDF" : "Excel"}.`,
      });
    } finally {
      setExportBusy(false);
    }
  };

  const terms = termsQuery.data ?? [];
  const activeJob = jobQuery.data;
  const isJobActive = activeJob?.status === "queued" || activeJob?.status === "running";
  const validDays = draft.exam_days.map((d) => d.trim()).filter(Boolean);
  const invigilatorNames = draft.invigilators.map((i) => i.name.trim()).filter(Boolean);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Exam Schedule</h1>
          <p className="page-subtitle">
            Configure exam days, daily slots, invigilators, and exams on a term, generate a
            clash-free schedule, and export official sheets
          </p>
        </div>
      </div>

      <div className="alert alert-info">
        <Info size={16} strokeWidth={1.5} aria-hidden="true" />
        <div className="alert-body">
          <strong>Scheduling scope:</strong> Exams are scheduled per section; individual students
          enrolled in courses across multiple sections are not tracked separately.
        </div>
      </div>

      {banner && (
        <div
          className={`alert ${banner.kind === "success" ? "alert-success" : "alert-error"}`}
          role={banner.kind === "error" ? "alert" : "status"}
        >
          {banner.kind === "success" ? (
            <CheckCircle2 size={16} strokeWidth={1.5} aria-hidden="true" />
          ) : (
            <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
          )}
          <div className="alert-body">{banner.text}</div>
        </div>
      )}

      {setupWarnings.length > 0 && (
        <div className="alert alert-warning" role="status" data-testid="exam-setup-warnings">
          <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
          <div className="alert-body">
            <strong>Items kept because saved exam versions reference them:</strong>
            <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
              {setupWarnings.map((w, idx) => (
                <li key={idx}>{w}</li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {/* Term Selector & Generator Command Strip */}
      <section className="card" aria-labelledby="exam-controls-heading">
        <div className="card-header">
          <h2 id="exam-controls-heading" className="card-title">
            Exam Schedule Generator
          </h2>
        </div>

        {terms.length === 0 ? (
          <EmptyState
            icon={<GraduationCap size={18} strokeWidth={1.5} />}
            title="No academic terms yet"
            description="Create a term and import rooms and sections first before configuring exams."
            action={
              <Link to="/staff/timetable/terms" className="btn btn-primary btn-sm">
                Go to Terms &amp; Imports
              </Link>
            }
          />
        ) : (
          <div className="command-strip" style={{ gridTemplateColumns: "minmax(220px, 1.4fr) minmax(140px, 0.6fr) auto" }}>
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
                className="input mono"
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
                <Play size={15} strokeWidth={1.5} aria-hidden="true" />
                <span>Generate Exam Schedule</span>
              </button>
            </div>
          </div>
        )}

        {activeJobId && (
          <div className="job-strip" data-testid="exam-job-panel" role="status" aria-live="polite">
            <div className="row" style={{ justifyContent: "space-between" }}>
              <div className="row">
                <strong className="mono">Exam Job #{activeJobId}</strong>
                <span className="badge badge-primary">{activeJob?.status ?? "starting"}</span>
              </div>
              <div className="row">
                {isJobActive && (
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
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
                    Open Exam Version
                  </Link>
                )}
              </div>
            </div>
            {activeJob?.error_message && (
              <div className="alert alert-error" style={{ marginTop: 12, marginBottom: 0 }}>
                <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
                <div className="alert-body">{activeJob.error_message}</div>
              </div>
            )}
          </div>
        )}
      </section>

      {/* Stage E3: Exam Import, Derive from Class Offerings & Validate BDU Sheet */}
      {selectedTermId && (
        <section className="card" aria-labelledby="exam-import-tools-heading" data-testid="exam-import-tools">
          <div className="card-header">
            <div>
              <h2 id="exam-import-tools-heading" className="card-title">
                Exam Import &amp; BDU Sheet Validator
              </h2>
              <p className="card-desc">
                Import a 4-sheet exam workbook, derive an exam list from class offerings, or audit an existing BDU mid-exam Excel sheet for clashes and date typos
              </p>
            </div>
            <div className="row" role="tablist" aria-label="Exam import tools">
              <button
                type="button"
                role="tab"
                aria-selected={importTab === "workbook"}
                className={`btn btn-sm ${importTab === "workbook" ? "btn-primary" : ""}`}
                onClick={() => setImportTab("workbook")}
              >
                <FileSpreadsheet size={14} strokeWidth={1.5} aria-hidden="true" />
                <span>Import Workbook</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={importTab === "offerings"}
                className={`btn btn-sm ${importTab === "offerings" ? "btn-primary" : ""}`}
                onClick={() => setImportTab("offerings")}
              >
                <Sparkles size={14} strokeWidth={1.5} aria-hidden="true" />
                <span>From Class Offerings</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={importTab === "validate"}
                className={`btn btn-sm ${importTab === "validate" ? "btn-primary" : ""}`}
                onClick={() => setImportTab("validate")}
              >
                <FileCheck2 size={14} strokeWidth={1.5} aria-hidden="true" />
                <span>Validate BDU Sheet</span>
              </button>
            </div>
          </div>

          {importTab === "workbook" && (
            <div className="stack" style={{ gap: 16 }} data-testid="exam-workbook-panel">
              <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 12 }}>
                <span style={{ fontSize: "0.875rem", color: "var(--text-secondary)" }}>
                  Upload a 4-sheet workbook (<code>ExamSettings</code>, <code>ExamSlots</code>,{" "}
                  <code>ExamDays</code>, <code>Exams</code>). Re-imports update and add without deleting.
                </span>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={handleDownloadExamTemplate}
                >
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
                    if (examFile && selectedTermId) {
                      previewExamWorkbookMutation.mutate({ termId: selectedTermId, file: examFile });
                    }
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
                <div
                  style={{ borderTop: "1px solid var(--border)", paddingTop: 16 }}
                  data-testid="exam-workbook-preview"
                >
                  <div className="card-header">
                    <h3 className="card-title">Exam Preview — Batch #{examPreview.batch_id}</h3>
                    <span className={`badge ${examPreview.ok ? "badge-success" : "badge-danger"}`}>
                      {examPreview.ok ? "Valid — Ready to Confirm" : "Blocked — Fix Errors"}
                    </span>
                  </div>
                  <div className="stat-grid">
                    <div className="stat-box">
                      <div className="stat-label">Exam Days</div>
                      <div className="stat-value">{examPreview.counts.days}</div>
                    </div>
                    <div className="stat-box">
                      <div className="stat-label">Slots</div>
                      <div className="stat-value">{examPreview.counts.slots}</div>
                    </div>
                    <div className="stat-box">
                      <div className="stat-label">Exams</div>
                      <div className="stat-value">{examPreview.counts.exams}</div>
                    </div>
                    <div className="stat-box">
                      <div className="stat-label">Invigilators</div>
                      <div className="stat-value">{examPreview.counts.invigilators}</div>
                    </div>
                    <div className="stat-box">
                      <div className="stat-label">Errors</div>
                      <div
                        className="stat-value"
                        style={{
                          color: examPreview.counts.errors > 0 ? "var(--danger)" : "var(--success)",
                        }}
                      >
                        {examPreview.counts.errors}
                      </div>
                    </div>
                    <div className="stat-box">
                      <div className="stat-label">Warnings</div>
                      <div className="stat-value">{examPreview.counts.warnings}</div>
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
                      onClick={() =>
                        confirmExamWorkbookMutation.mutate({
                          termId: examPreview.term_id,
                          batchId: examPreview.batch_id,
                        })
                      }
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
                      onClick={() =>
                        cancelExamWorkbookMutation.mutate({
                          termId: examPreview.term_id,
                          batchId: examPreview.batch_id,
                        })
                      }
                    >
                      Cancel Preview
                    </button>
                  </div>
                </div>
              )}

              {(examBatchesQuery.data?.length ?? 0) > 0 && (
                <div style={{ borderTop: "1px solid var(--border)", paddingTop: 14 }}>
                  <h3 style={{ margin: "0 0 8px", fontSize: "0.875rem", fontWeight: 600 }}>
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
                              style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}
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

          {importTab === "offerings" && (
            <div className="stack" style={{ gap: 16 }} data-testid="exam-offerings-panel">
              <p style={{ margin: 0, fontSize: "0.875rem", color: "var(--text-secondary)" }}>
                Build the exam list directly from this term&apos;s imported class lecture offerings.
                Courses shared by two or more sections are automatically grouped into common exams so
                they sit at the same date and shift.
              </p>
              <div className="row">
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={previewOfferingsMutation.isPending}
                  onClick={() => selectedTermId && previewOfferingsMutation.mutate(selectedTermId)}
                >
                  <Sparkles size={15} strokeWidth={1.5} aria-hidden="true" />
                  <span>
                    {previewOfferingsMutation.isPending
                      ? "Scanning class offerings…"
                      : "Preview Exam List from Offerings"}
                  </span>
                </button>
                {offeringsPreview && offeringsPreview.exams.length > 0 && (
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={confirmOfferingsMutation.isPending}
                    onClick={() => selectedTermId && confirmOfferingsMutation.mutate(selectedTermId)}
                  >
                    <CheckCircle2 size={15} strokeWidth={1.5} aria-hidden="true" />
                    <span>
                      {confirmOfferingsMutation.isPending
                        ? "Saving exams…"
                        : `Confirm & Save ${offeringsPreview.counts.exams} Exam(s)`}
                    </span>
                  </button>
                )}
              </div>

              {offeringsPreview && (
                <div data-testid="exam-offerings-preview">
                  <div className="stat-grid">
                    <div className="stat-box">
                      <div className="stat-label">Exams Derived</div>
                      <div className="stat-value">{offeringsPreview.counts.exams}</div>
                    </div>
                    <div className="stat-box">
                      <div className="stat-label">Sections</div>
                      <div className="stat-value">{offeringsPreview.counts.sections}</div>
                    </div>
                    <div className="stat-box">
                      <div className="stat-label">Common Course Groups</div>
                      <div className="stat-value">{offeringsPreview.counts.common_groups}</div>
                    </div>
                  </div>
                  {offeringsPreview.exams.length === 0 ? (
                    <EmptyState
                      icon={<GraduationCap size={18} strokeWidth={1.5} />}
                      title="No lecture offerings found"
                      description="Import a class timetable workbook on this term first."
                    />
                  ) : (
                    <div className="table-wrap" style={{ marginTop: 12, maxHeight: 320, overflowY: "auto" }}>
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>Section</th>
                            <th>Course</th>
                            <th>Common Group</th>
                            <th>Min Seats</th>
                          </tr>
                        </thead>
                        <tbody>
                          {offeringsPreview.exams.slice(0, 60).map((ex) => (
                            <tr key={ex.code}>
                              <td className="mono">{ex.section_codes.join(", ")}</td>
                              <td>
                                <strong className="mono">{ex.course_code}</strong> — {ex.course_name}
                              </td>
                              <td className="mono">{ex.common_group || "—"}</td>
                              <td className="mono">{ex.min_capacity}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {importTab === "validate" && (
            <div className="stack" style={{ gap: 16 }} data-testid="exam-validate-sheet-panel">
              <p style={{ margin: 0, fontSize: "0.875rem", color: "var(--text-secondary)" }}>
                Upload an existing BDU flat mid-exam schedule (.xlsx with merged Department, Year,
                Sem., and Sec cells) to find room double-bookings, overlapping start times, swapped
                Excel dates, and date typos without modifying term data.
              </p>

              <FileDropzone
                id="bdu-sheet-file"
                label="Existing BDU Exam Schedule (.xlsx)"
                file={bduFile}
                onFileChange={(f) => setBduFile(f)}
              />

              <label className="check-chip" style={{ alignSelf: "flex-start" }}>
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
                    if (bduFile && selectedTermId) {
                      validateBduSheetMutation.mutate({
                        termId: selectedTermId,
                        file: bduFile,
                        saveDraft: saveBduDraft,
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
                <div
                  style={{ borderTop: "1px solid var(--border)", paddingTop: 16 }}
                  data-testid="bdu-validation-results"
                >
                  <div className="card-header">
                    <h3 className="card-title">Validation Report — {bduResult.filename}</h3>
                    <div className="row">
                      <span className={`badge ${bduResult.ok ? "badge-success" : "badge-danger"}`}>
                        {bduResult.ok ? "Clean" : `${bduResult.counts.violations} Clash(es) · ${bduResult.counts.errors} Error(s)`}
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

                  <div className="stat-grid">
                    <div className="stat-box">
                      <div className="stat-label">Rows Parsed</div>
                      <div className="stat-value">{bduResult.counts.rows_parsed}</div>
                    </div>
                    <div className="stat-box">
                      <div className="stat-label">Schedule Clashes</div>
                      <div
                        className="stat-value"
                        style={{
                          color: bduResult.counts.violations > 0 ? "var(--danger)" : "var(--success)",
                        }}
                      >
                        {bduResult.counts.violations}
                      </div>
                    </div>
                    <div className="stat-box">
                      <div className="stat-label">Format Errors</div>
                      <div
                        className="stat-value"
                        style={{
                          color: bduResult.counts.errors > 0 ? "var(--danger)" : "var(--success)",
                        }}
                      >
                        {bduResult.counts.errors}
                      </div>
                    </div>
                    <div className="stat-box">
                      <div className="stat-label">Warnings</div>
                      <div className="stat-value">{bduResult.counts.warnings}</div>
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
                      <strong>{bduResult.exam_duration_minutes ?? 180} minutes</strong>.{" "}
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

                  {bduResult.issues.length > 0 && (() => {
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
                                            fontSize: "0.8rem",
                                            color: "var(--brand)",
                                          }}
                                        >
                                          Show affected rows ({iss.rows.length})
                                        </summary>
                                        <div
                                          className="mono"
                                          style={{
                                            marginTop: 4,
                                            fontSize: "0.75rem",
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
                            {bduResult.suggested_sections
                              .map((s) => s.label || s.code)
                              .join(", ")}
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
      )}

      {/* Structured Exam Setup Form */}
      {selectedTermId && (
        <section className="card" aria-labelledby="exam-setup-heading">
          <div className="card-header">
            <div>
              <h2 id="exam-setup-heading" className="card-title">
                Exam Configuration
              </h2>
              <p className="card-desc">
                {validDays.length} exam day(s) · {draft.slots.length} slot(s) ·{" "}
                {invigilatorNames.length} invigilator(s) · {draft.exams.length} exam(s)
              </p>
            </div>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                if (!showAdvancedJson) {
                  setAdvancedJson(JSON.stringify(draftToPayload(draft), null, 2));
                }
                setShowAdvancedJson((v) => !v);
              }}
            >
              {showAdvancedJson ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
              <Code2 size={14} />
              Advanced: Edit as JSON
            </button>
          </div>

          {validationIssues.length > 0 && (
            <div className="alert alert-error" role="alert" data-testid="exam-validation-errors">
              <AlertCircle size={16} style={{ flexShrink: 0, marginTop: 2 }} />
              <div className="alert-body">
                <strong>Please fix the following before saving:</strong>
                <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                  {validationIssues.map((issue, idx) => (
                    <li key={idx}>{issue}</li>
                  ))}
                </ul>
              </div>
            </div>
          )}

          <form onSubmit={handleSaveStructured} className="stack" style={{ gap: 20 }}>
            {/* 1. Exam Days */}
            <div>
              <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                <strong style={{ fontSize: "0.88rem" }}>1. Exam Days</strong>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() =>
                    setDraft((d) => ({
                      ...d,
                      exam_days: [...d.exam_days, `Day ${d.exam_days.length + 1}`],
                    }))
                  }
                >
                  <Plus size={13} />
                  Add Day
                </button>
              </div>
              <div className="row">
                {draft.exam_days.map((day, idx) => (
                  <div key={idx} className="exam-day-chip">
                    <input
                      aria-label={`Exam day ${idx + 1}`}
                      className="exam-day-input"
                      value={day}
                      onChange={(e) => {
                        const val = e.target.value;
                        setDraft((d) => ({
                          ...d,
                          exam_days: d.exam_days.map((x, i) => (i === idx ? val : x)),
                        }));
                      }}
                    />
                    <button
                      type="button"
                      className="btn-icon"
                      style={{ width: 26, height: 26 }}
                      aria-label={`Remove exam day ${idx + 1}`}
                      onClick={() =>
                        setDraft((d) => ({
                          ...d,
                          exam_days: d.exam_days.filter((_, i) => i !== idx),
                        }))
                      }
                    >
                      <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                    </button>
                  </div>
                ))}
              </div>
            </div>

            {/* 2. Exam Slots */}
            <div>
              <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                <strong style={{ fontSize: "0.88rem" }}>2. Daily Exam Slots</strong>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() =>
                    setDraft((d) => ({
                      ...d,
                      slots: [
                        ...d.slots,
                        {
                          code: `S${d.slots.length + 1}`,
                          label: "",
                          sort_order: d.slots.length + 1,
                          start_time: "",
                          duration_minutes: "",
                        },
                      ],
                    }))
                  }
                >
                  <Plus size={13} />
                  Add Slot
                </button>
              </div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th style={{ width: 100 }}>Code</th>
                      <th>Time Label</th>
                      <th style={{ width: 110 }}>Start (EC)</th>
                      <th style={{ width: 100 }}>Duration</th>
                      <th style={{ width: 80 }}>Order</th>
                      <th style={{ width: 50 }}>
                        <span className="sr-only">Remove slot</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {draft.slots.map((slot, idx) => (
                      <tr key={idx}>
                        <td>
                          <input
                            aria-label={`Slot ${idx + 1} code`}
                            className="input mono"
                            style={{ width: "100%" }}
                            value={slot.code}
                            onChange={(e) => {
                              const val = e.target.value;
                              setDraft((d) => ({
                                ...d,
                                slots: d.slots.map((s, i) => (i === idx ? { ...s, code: val } : s)),
                              }));
                            }}
                          />
                        </td>
                        <td>
                          <input
                            aria-label={`Slot ${idx + 1} label`}
                            className="input"
                            style={{ width: "100%" }}
                            placeholder="e.g. Morning (2:30-5:30 EC)"
                            value={slot.label}
                            onChange={(e) => {
                              const val = e.target.value;
                              setDraft((d) => ({
                                ...d,
                                slots: d.slots.map((s, i) => (i === idx ? { ...s, label: val } : s)),
                              }));
                            }}
                          />
                        </td>
                        <td>
                          <input
                            aria-label={`Slot ${idx + 1} start time`}
                            className="input mono"
                            style={{ width: "100%" }}
                            placeholder="2:30"
                            value={slot.start_time}
                            onChange={(e) => {
                              const val = e.target.value;
                              setDraft((d) => ({
                                ...d,
                                slots: d.slots.map((s, i) =>
                                  i === idx ? { ...s, start_time: val } : s
                                ),
                              }));
                            }}
                          />
                        </td>
                        <td>
                          <input
                            aria-label={`Slot ${idx + 1} duration minutes`}
                            type="number"
                            min={15}
                            max={480}
                            className="input mono"
                            style={{ width: "100%" }}
                            placeholder="180"
                            value={slot.duration_minutes}
                            onChange={(e) => {
                              const val = e.target.value;
                              setDraft((d) => ({
                                ...d,
                                slots: d.slots.map((s, i) =>
                                  i === idx ? { ...s, duration_minutes: val } : s
                                ),
                              }));
                            }}
                          />
                        </td>
                        <td>
                          <input
                            aria-label={`Slot ${idx + 1} order`}
                            type="number"
                            min={0}
                            className="input mono"
                            style={{ width: "100%" }}
                            value={slot.sort_order}
                            onChange={(e) => {
                              const parsed = Number(e.target.value);
                              const val = Number.isFinite(parsed) ? parsed : 0;
                              setDraft((d) => ({
                                ...d,
                                slots: d.slots.map((s, i) =>
                                  i === idx ? { ...s, sort_order: val } : s
                                ),
                              }));
                            }}
                          />
                        </td>
                        <td>
                          <button
                            type="button"
                            className="btn-icon"
                            aria-label={`Remove slot ${idx + 1}`}
                            onClick={() =>
                              setDraft((d) => ({
                                ...d,
                                slots: d.slots.filter((_, i) => i !== idx),
                              }))
                            }
                          >
                            <Trash2 size={14} />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            {/* 3. Invigilators */}
            <div>
              <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                <strong style={{ fontSize: "0.88rem" }}>3. Invigilators &amp; Availability</strong>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() =>
                    setDraft((d) => ({
                      ...d,
                      invigilators: [
                        ...d.invigilators,
                        { name: `Invigilator ${d.invigilators.length + 1}`, available_days: [...validDays] },
                      ],
                    }))
                  }
                >
                  <Plus size={13} />
                  Add Invigilator
                </button>
              </div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th style={{ width: 220 }}>Invigilator Name</th>
                      <th>Available Days</th>
                      <th style={{ width: 54 }}>
                        <span className="sr-only">Remove invigilator</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {draft.invigilators.map((inv, idx) => (
                      <tr key={idx}>
                        <td>
                          <input
                            aria-label={`Invigilator ${idx + 1} name`}
                            className="input"
                            style={{ width: "100%" }}
                            value={inv.name}
                            onChange={(e) => {
                              const val = e.target.value;
                              setDraft((d) => ({
                                ...d,
                                invigilators: d.invigilators.map((x, i) =>
                                  i === idx ? { ...x, name: val } : x
                                ),
                              }));
                            }}
                          />
                        </td>
                        <td>
                          <div className="row" style={{ gap: 6 }}>
                            {validDays.map((day) => {
                              const checked = inv.available_days.includes(day);
                              return (
                                <label key={day} className="check-chip">
                                  <input
                                    type="checkbox"
                                    checked={checked}
                                    onChange={() => {
                                      setDraft((d) => ({
                                        ...d,
                                        invigilators: d.invigilators.map((x, i) => {
                                          if (i !== idx) return x;
                                          const next = checked
                                            ? x.available_days.filter((dd) => dd !== day)
                                            : [...x.available_days, day];
                                          return { ...x, available_days: next };
                                        }),
                                      }));
                                    }}
                                  />
                                  <span>{day}</span>
                                </label>
                              );
                            })}
                          </div>
                        </td>
                        <td>
                          <button
                            type="button"
                            className="btn-icon"
                            aria-label={`Remove invigilator ${idx + 1}`}
                            onClick={() =>
                              setDraft((d) => ({
                                ...d,
                                invigilators: d.invigilators.filter((_, i) => i !== idx),
                              }))
                            }
                          >
                            <Trash2 size={14} />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            {/* 4. Exams */}
            <div>
              <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                <strong style={{ fontSize: "0.88rem" }}>4. Exams to Schedule</strong>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() =>
                    setDraft((d) => ({
                      ...d,
                      exams: [
                        ...d.exams,
                        {
                          code: `EX-0${d.exams.length + 1}`,
                          course_code: "",
                          course_name: "",
                          section_codes_text: "",
                          common_group: "",
                          invigilators: invigilatorNames.slice(0, 1),
                          min_capacity: 0,
                          allowed_slots: [],
                        },
                      ],
                    }))
                  }
                >
                  <Plus size={13} />
                  Add Exam
                </button>
              </div>

              <div className="stack">
                {draft.exams.map((ex, idx) => (
                  <div key={idx} className="exam-row-card">
                    <div className="exam-row-header">
                      <span style={{ fontSize: "0.875rem", fontWeight: 600 }}>Exam #{idx + 1}</span>
                      <button
                        type="button"
                        className="btn-icon"
                        aria-label={`Remove exam ${idx + 1}`}
                        onClick={() =>
                          setDraft((d) => ({
                            ...d,
                            exams: d.exams.filter((_, i) => i !== idx),
                          }))
                        }
                      >
                        <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                      </button>
                    </div>

                    <div className="form-grid">
                      <div className="field">
                        <label htmlFor={`ex-code-${idx}`}>Exam Code</label>
                        <input
                          id={`ex-code-${idx}`}
                          className="input mono"
                          value={ex.code}
                          onChange={(e) => {
                            const val = e.target.value;
                            setDraft((d) => ({
                              ...d,
                              exams: d.exams.map((x, i) => (i === idx ? { ...x, code: val } : x)),
                            }));
                          }}
                        />
                      </div>
                      <div className="field">
                        <label htmlFor={`ex-ccode-${idx}`}>Course Code</label>
                        <input
                          id={`ex-ccode-${idx}`}
                          className="input mono"
                          placeholder="e.g. COMP101"
                          value={ex.course_code}
                          onChange={(e) => {
                            const val = e.target.value;
                            setDraft((d) => ({
                              ...d,
                              exams: d.exams.map((x, i) =>
                                i === idx ? { ...x, course_code: val } : x
                              ),
                            }));
                          }}
                        />
                      </div>
                      <div className="field">
                        <label htmlFor={`ex-cname-${idx}`}>Course Name</label>
                        <input
                          id={`ex-cname-${idx}`}
                          className="input"
                          placeholder="e.g. Data Structures"
                          value={ex.course_name}
                          onChange={(e) => {
                            const val = e.target.value;
                            setDraft((d) => ({
                              ...d,
                              exams: d.exams.map((x, i) =>
                                i === idx ? { ...x, course_name: val } : x
                              ),
                            }));
                          }}
                        />
                      </div>
                      <div className="field">
                        <label htmlFor={`ex-secs-${idx}`}>Section Codes (comma-separated)</label>
                        <input
                          id={`ex-secs-${idx}`}
                          className="input mono"
                          placeholder="e.g. CS-2A, CS-2B"
                          value={ex.section_codes_text}
                          onChange={(e) => {
                            const val = e.target.value;
                            setDraft((d) => ({
                              ...d,
                              exams: d.exams.map((x, i) =>
                                i === idx ? { ...x, section_codes_text: val } : x
                              ),
                            }));
                          }}
                        />
                      </div>
                      <div className="field">
                        <label htmlFor={`ex-cap-${idx}`}>Minimum Capacity (0 = auto)</label>
                        <input
                          id={`ex-cap-${idx}`}
                          type="number"
                          min={0}
                          className="input mono"
                          value={ex.min_capacity}
                          onChange={(e) => {
                            const val = Number(e.target.value);
                            setDraft((d) => ({
                              ...d,
                              exams: d.exams.map((x, i) =>
                                i === idx ? { ...x, min_capacity: val } : x
                              ),
                            }));
                          }}
                        />
                      </div>
                      <div className="field">
                        <label htmlFor={`ex-grp-${idx}`}>Common-Exam Group (optional)</label>
                        <input
                          id={`ex-grp-${idx}`}
                          className="input"
                          placeholder="Same group = same slot"
                          value={ex.common_group}
                          onChange={(e) => {
                            const val = e.target.value;
                            setDraft((d) => ({
                              ...d,
                              exams: d.exams.map((x, i) =>
                                i === idx ? { ...x, common_group: val } : x
                              ),
                            }));
                          }}
                        />
                      </div>
                    </div>

                    {draft.slots.length > 0 && (
                      <div className="row" style={{ marginTop: 10, gap: 8 }}>
                        <span style={{ fontSize: "0.8125rem", fontWeight: 500, color: "var(--text-secondary)" }}>
                          Allowed shifts (blank = any):
                        </span>
                        {draft.slots
                          .map((s) => s.code.trim())
                          .filter(Boolean)
                          .map((code) => {
                            const checked = ex.allowed_slots.includes(code);
                            return (
                              <label key={code} className="check-pill">
                                <input
                                  type="checkbox"
                                  checked={checked}
                                  onChange={() => {
                                    setDraft((d) => ({
                                      ...d,
                                      exams: d.exams.map((x, i) => {
                                        if (i !== idx) return x;
                                        const next = checked
                                          ? x.allowed_slots.filter((c) => c !== code)
                                          : [...x.allowed_slots, code];
                                        return { ...x, allowed_slots: next };
                                      }),
                                    }));
                                  }}
                                />
                                <span className="mono">{code}</span>
                              </label>
                            );
                          })}
                      </div>
                    )}

                    {invigilatorNames.length > 0 && (
                      <div className="row" style={{ marginTop: 12, gap: 8 }}>
                        <span style={{ fontSize: "0.8125rem", fontWeight: 500, color: "var(--text-secondary)" }}>
                          Invigilators:
                        </span>
                        {invigilatorNames.map((name) => {
                          const checked = ex.invigilators.includes(name);
                          return (
                            <label key={name} className="check-chip">
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={() => {
                                  setDraft((d) => ({
                                    ...d,
                                    exams: d.exams.map((x, i) => {
                                      if (i !== idx) return x;
                                      const next = checked
                                        ? x.invigilators.filter((n) => n !== name)
                                        : [...x.invigilators, name];
                                      return { ...x, invigilators: next };
                                    }),
                                  }));
                                }}
                              />
                              <span>{name}</span>
                            </label>
                          );
                        })}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>

            <div className="row">
              <button
                type="submit"
                className="btn btn-primary"
                disabled={setupMutation.isPending}
              >
                <Save size={15} strokeWidth={1.5} aria-hidden="true" />
                <span>{setupMutation.isPending ? "Saving…" : "Save Exam Setup"}</span>
              </button>
            </div>
          </form>

          {/* Optional Collapsible Advanced JSON Editor */}
          {showAdvancedJson && (
            <div style={{ marginTop: 18, borderTop: "1px solid var(--border)", paddingTop: 14 }}>
              <div className="field">
                <label htmlFor="exam-setup-json">Advanced Exam Setup JSON</label>
                <textarea
                  id="exam-setup-json"
                  className="textarea mono"
                  rows={10}
                  style={{ fontSize: "0.8rem" }}
                  value={advancedJson}
                  onChange={(e) => setAdvancedJson(e.target.value)}
                />
              </div>
              <div className="row" style={{ marginTop: 10 }}>
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  disabled={setupMutation.isPending}
                  onClick={handleSaveAdvancedJson}
                >
                  Save JSON Directly
                </button>
              </div>
            </div>
          )}
        </section>
      )}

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
          <EmptyState
            icon={<GraduationCap size={18} />}
            title="No exam versions generated yet"
            description="Configure exam days, slots, invigilators, and exams above, then click Generate Exam Schedule."
          />
        )}

        {versionList.length > 0 && (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Version</th>
                  <th>Status</th>
                  <th>Schedule Quality</th>
                  <th>Rule Checks</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {versionList.map((v) => {
                  const vCount = v.violations_count ?? 0;
                  const blocked = vCount > 0;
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
                      <td>
                        {(() => {
                          const q = formatSolverQuality(v.solver_status);
                          return (
                            <span title={q.tooltip || undefined} style={{ cursor: q.tooltip ? "help" : undefined }}>
                              {q.label}
                            </span>
                          );
                        })()}
                      </td>
                      <td>
                        <span
                          className={`badge ${vCount === 0 ? "badge-success" : "badge-danger"}`}
                        >
                          {vCount} {vCount === 1 ? "violation" : "violations"}
                        </span>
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
                                ? `Export disabled while ${vCount} violation(s) exist.`
                                : undefined
                            }
                            onClick={() =>
                              setExportModal({
                                versionId: v.id,
                                versionNumber: v.version_number,
                                isPublished: v.status === "published",
                                format: "pdf",
                              })
                            }
                          >
                            <Download size={13} />
                            Export PDF
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={blocked}
                            title={
                              blocked
                                ? `Export disabled while ${vCount} violation(s) exist.`
                                : undefined
                            }
                            onClick={() =>
                              setExportModal({
                                versionId: v.id,
                                versionNumber: v.version_number,
                                isPublished: v.status === "published",
                                format: "excel",
                              })
                            }
                          >
                            <FileSpreadsheet size={13} />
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

      {exportModal && (
        <ExportExamModal
          format={exportModal.format}
          versionNumber={exportModal.versionNumber}
          isPublished={exportModal.isPublished}
          busy={exportBusy}
          onClose={() => setExportModal(null)}
          onConfirmPdf={(layout) =>
            void handleExport(
              exportModal.versionId,
              exportModal.versionNumber,
              "pdf",
              layout,
              "bdu"
            )
          }
          onConfirmExcel={(layout) =>
            void handleExport(
              exportModal.versionId,
              exportModal.versionNumber,
              "excel",
              "bdu",
              layout
            )
          }
        />
      )}
    </div>
  );
}
