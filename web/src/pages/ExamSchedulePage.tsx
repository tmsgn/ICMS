import React, { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CalendarClock,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Code2,
  Download,
  FileSpreadsheet,
  GraduationCap,
  Info,
  ListChecks,
  Pencil,
  Pin,
  Play,
  Plus,
  Save,
  Search,
  Trash2,
  Upload,
  Users,
  XCircle,
} from "lucide-react";
import {
  api,
  ApiError,
  ExamExcelLayout,
  ExamKind,
  ExamPdfLayout,
} from "../api/client";
import { ExportExamModal } from "../components/ExportExamModal";
import { GettingStartedGuide } from "../components/GettingStartedGuide";
import { ExamEditModal } from "../components/exam/ExamEditModal";
import { ExamHallsPanel } from "../components/exam/ExamHallsPanel";
import { ExamImportValidateTab, ImportSubTab } from "../components/exam/ExamImportValidateTab";
import {
  draftToPayload,
  EMPTY_DRAFT,
  emptyDraftForKind,
  ExamItemDraft,
  ExamSetupDraft,
  FINAL_EXAM_PRESET_SLOTS,
  MID_EXAM_PRESET_SLOTS,
  parseSectionMeta,
  setupResponseToDraft,
  validateDraft,
} from "../components/exam/types";
import { EmptyState, useDocumentTitle } from "../components/ui";
import { triggerBlobDownload } from "../utils/download";
import { formatSolverQuality } from "../utils/solverQuality";
import { getSavedTermId, setSavedTermId } from "../utils/termStorage";
import { recordPdfExported } from "../utils/walkthrough";

type PageTab = "schedule" | "exams" | "calendar" | "import";

const EXAMS_PAGE_SIZE = 25;
const INVIGILATORS_PAGE_SIZE = 20;

const TOP_TABS: ReadonlyArray<{ id: PageTab; label: string }> = [
  { id: "schedule", label: "Schedule & Versions" },
  { id: "exams", label: "Exams" },
  { id: "calendar", label: "Days, Slots & Halls" },
  { id: "import", label: "Import & Validate" },
];

export function ExamSchedulePage({ pollIntervalMs = 1000 }: { pollIntervalMs?: number }) {
  useDocumentTitle("Exam Schedule");

  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const requestedTab = searchParams.get("tab");
  const requestedKind = searchParams.get("kind");
  const initialKind: ExamKind = requestedKind === "final" ? "final" : "mid";

  const [examKind, setExamKind] = useState<ExamKind>(initialKind);
  const [cgSlotDraft, setCgSlotDraft] = useState<Record<string, string>>({});

  useEffect(() => {
    if (requestedKind === "final" || requestedKind === "mid") {
      setExamKind(requestedKind);
    }
  }, [requestedKind]);

  const resolveInitialTabs = (param: string | null): { main: PageTab; sub: ImportSubTab } => {
    if (param === "validate" || param === "offerings" || param === "workbook") {
      return { main: "import", sub: param };
    }
    if (param === "exams" || param === "calendar" || param === "import" || param === "schedule") {
      return { main: param, sub: "workbook" };
    }
    return { main: "schedule", sub: "workbook" };
  };

  const initTabs = resolveInitialTabs(requestedTab);
  const [activeTab, setActiveTab] = useState<PageTab>(initTabs.main);
  const [importSubTab, setImportSubTab] = useState<ImportSubTab>(initTabs.sub);

  useEffect(() => {
    if (requestedTab === "validate" || requestedTab === "offerings" || requestedTab === "workbook") {
      setActiveTab("import");
      setImportSubTab(requestedTab);
    } else if (
      requestedTab === "exams" ||
      requestedTab === "calendar" ||
      requestedTab === "schedule"
    ) {
      setActiveTab(requestedTab);
    }
  }, [requestedTab]);

  const [selectedTermId, setSelectedTermId] = useState<number | null>(() => getSavedTermId());
  const [timeLimit, setTimeLimit] = useState("60");
  const [draft, setDraft] = useState<ExamSetupDraft>(EMPTY_DRAFT);
  const [isDirty, setIsDirty] = useState(false);
  const [validationIssues, setValidationIssues] = useState<string[]>([]);
  const [showAdvancedJson, setShowAdvancedJson] = useState(false);
  const [advancedJson, setAdvancedJson] = useState(() =>
    JSON.stringify(draftToPayload(EMPTY_DRAFT), null, 2)
  );
  const [activeJobId, setActiveJobId] = useState<number | null>(null);
  const [banner, setBanner] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [setupWarnings, setSetupWarnings] = useState<string[]>([]);
  const [examPreviewErrorCount, setExamPreviewErrorCount] = useState(0);

  // Exams tab filters & pagination
  const [examSearch, setExamSearch] = useState("");
  const [deptFilter, setDeptFilter] = useState("");
  const [yearFilter, setYearFilter] = useState("");
  const [shiftFilter, setShiftFilter] = useState("");
  const [examPage, setExamPage] = useState(0);

  // Exam edit modal state (index === null means adding a new exam)
  const [editingExamModal, setEditingExamModal] = useState<{
    mode: "add" | "edit";
    index: number | null;
    exam: ExamItemDraft;
  } | null>(null);

  // Invigilators optional section (collapsed by default)
  const [showInvigilators, setShowInvigilators] = useState(false);
  const [invigSearch, setInvigSearch] = useState("");
  const [invigPage, setInvigPage] = useState(0);

  // Export modal state
  const [exportModal, setExportModal] = useState<{
    versionId: number;
    versionNumber: number;
    isPublished: boolean;
    format: "pdf" | "excel";
  } | null>(null);
  const [exportBusy, setExportBusy] = useState(false);

  // Strict double-submit lock for Generate Exam Schedule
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

  const setupQuery = useQuery({
    queryKey: ["timetable", "exams", "setup", selectedTermId, examKind],
    queryFn: () => api.getExamSetup(selectedTermId!, examKind),
    enabled: Boolean(selectedTermId),
    retry: false,
  });

  useEffect(() => {
    const saved = setupQuery.data;
    if (!saved) return;
    const next = saved.has_setup
      ? setupResponseToDraft(saved, examKind)
      : emptyDraftForKind(examKind);
    setDraft(next);
    setAdvancedJson(JSON.stringify(draftToPayload(next), null, 2));
    setIsDirty(false);
    setValidationIssues([]);
    setSetupWarnings([]);
    const nextChoices: Record<string, string> = {};
    for (const cg of saved.cross_year_common_groups ?? []) {
      if (cg.chosen_slot_code) {
        nextChoices[cg.common_group] = cg.chosen_slot_code;
      }
    }
    setCgSlotDraft(nextChoices);
  }, [setupQuery.data, examKind]);

  const versionsQuery = useQuery({
    queryKey: ["timetable", "versions", selectedTermId, "exam", examKind],
    queryFn: () => api.listVersions(selectedTermId!, "exam", examKind),
    enabled: Boolean(selectedTermId),
  });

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
      api.setupExams(selectedTermId!, payload, examKind),
    onSuccess: (res) => {
      setValidationIssues([]);
      setIsDirty(false);
      setSetupWarnings(res.warnings ?? []);
      setBanner({
        kind: "success",
        text: `Saved ${examKind === "final" ? "final" : "mid"} exam setup: ${res.exams} exam(s) across ${res.slots} daily slot(s).`,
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

  const commonGroupTimeMutation = useMutation({
    mutationFn: ({ common_group, slot_code }: { common_group: string; slot_code: string }) =>
      api.setCommonGroupExamTime(selectedTermId!, {
        common_group,
        slot_code,
        exam_kind: examKind,
      }),
    onSuccess: (res) => {
      setBanner({
        kind: "success",
        text: `Assigned slot ${res.slot_code} to common exam ${res.common_group} (${res.updated_exams} exam(s)).`,
      });
      queryClient.invalidateQueries({
        queryKey: ["timetable", "exams", "setup", selectedTermId],
      });
    },
    onError: (err) => {
      setBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Could not update common exam time.",
      });
    },
  });

  const generateMutation = useMutation({
    mutationFn: () => api.startExamGeneration(selectedTermId!, Number(timeLimit) || 60, examKind),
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
    onSettled: () => {
      generateLockRef.current = false;
    },
  });

  const cancelMutation = useMutation({
    mutationFn: (jobId: number) => api.cancelJob(jobId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["timetable", "job", activeJobId] });
    },
  });

  const updateDraft = (updater: (prev: ExamSetupDraft) => ExamSetupDraft) => {
    setDraft(updater);
    setIsDirty(true);
  };

  const handleSaveSetup = () => {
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

  const activeJob = jobQuery.data;
  const isJobActive = activeJob?.status === "queued" || activeJob?.status === "running";

  const handleGenerateClick = () => {
    if (!selectedTermId || generateLockRef.current || generateMutation.isPending || isJobActive) {
      return;
    }
    generateLockRef.current = true;
    generateMutation.mutate();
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
        `${examKind === "final" ? "final" : "mid"}_exam_timetable_v${versionNumber}${suffix}.${format === "pdf" ? "pdf" : "xlsx"}`
      );
      if (format === "pdf" && selectedTermId) {
        recordPdfExported(selectedTermId, "exam", versionId);
      }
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

  const handleSelectTopTab = (tab: PageTab) => {
    setActiveTab(tab);
    const nextParams = new URLSearchParams(searchParams);
    if (tab === "schedule") {
      nextParams.delete("tab");
    } else if (tab === "import") {
      nextParams.set("tab", importSubTab);
    } else {
      nextParams.set("tab", tab);
    }
    setSearchParams(nextParams, { replace: true });
  };

  const handleSelectImportSubTab = (sub: ImportSubTab) => {
    setImportSubTab(sub);
    const nextParams = new URLSearchParams(searchParams);
    nextParams.set("tab", sub);
    setSearchParams(nextParams, { replace: true });
  };

  const handleTabKeyDown = (e: React.KeyboardEvent, idx: number) => {
    if (e.key === "ArrowRight") {
      e.preventDefault();
      const next = TOP_TABS[(idx + 1) % TOP_TABS.length];
      handleSelectTopTab(next.id);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      const prev = TOP_TABS[(idx - 1 + TOP_TABS.length) % TOP_TABS.length];
      handleSelectTopTab(prev.id);
    }
  };

  const terms = termsQuery.data ?? [];
  const versionList = versionsQuery.data ?? [];
  const validDays = useMemo(() => draft.exam_days.map((d) => d.trim()).filter(Boolean), [draft.exam_days]);
  const invigilatorNames = useMemo(
    () => draft.invigilators.map((i) => i.name.trim()).filter(Boolean),
    [draft.invigilators]
  );

  // Derived filter options & filtered exam rows (with original draft index preserved)
  const { deptOptions, yearOptions, filteredExams } = useMemo(() => {
    const depts = new Set<string>();
    const years = new Set<string>();
    const enriched = draft.exams.map((ex, index) => {
      const meta = parseSectionMeta(ex.section_codes_text);
      meta.departments.forEach((d) => depts.add(d));
      meta.years.forEach((y) => years.add(y));
      return { ex, index, meta };
    });

    const q = examSearch.trim().toLowerCase();
    const filtered = enriched.filter(({ ex, meta }) => {
      if (deptFilter && !meta.departments.includes(deptFilter)) return false;
      if (yearFilter && !meta.years.includes(yearFilter)) return false;
      if (shiftFilter) {
        const matchesAllowed = ex.allowed_slots.includes(shiftFilter);
        const matchesPinned = ex.fixed_slot_code === shiftFilter;
        const allowsAny = ex.allowed_slots.length === 0 && !ex.fixed_slot_code;
        if (!matchesAllowed && !matchesPinned && !(shiftFilter === "__any__" && allowsAny)) {
          return false;
        }
      }
      if (!q) return true;
      return (
        ex.course_code.toLowerCase().includes(q) ||
        ex.course_name.toLowerCase().includes(q) ||
        ex.section_codes_text.toLowerCase().includes(q) ||
        ex.common_group.toLowerCase().includes(q) ||
        ex.code.toLowerCase().includes(q)
      );
    });

    return {
      deptOptions: Array.from(depts).sort(),
      yearOptions: Array.from(years).sort(),
      filteredExams: filtered,
    };
  }, [draft.exams, examSearch, deptFilter, yearFilter, shiftFilter]);

  const examTotalPages = Math.max(1, Math.ceil(filteredExams.length / EXAMS_PAGE_SIZE));
  const safeExamPage = Math.min(examPage, examTotalPages - 1);
  const visibleExams = filteredExams.slice(
    safeExamPage * EXAMS_PAGE_SIZE,
    (safeExamPage + 1) * EXAMS_PAGE_SIZE
  );

  // Filtered & paginated invigilators (with original draft index preserved)
  const filteredInvigilators = useMemo(() => {
    const q = invigSearch.trim().toLowerCase();
    return draft.invigilators
      .map((inv, index) => ({ inv, index }))
      .filter(({ inv }) => !q || inv.name.toLowerCase().includes(q));
  }, [draft.invigilators, invigSearch]);

  const invigTotalPages = Math.max(1, Math.ceil(filteredInvigilators.length / INVIGILATORS_PAGE_SIZE));
  const safeInvigPage = Math.min(invigPage, invigTotalPages - 1);
  const visibleInvigilators = filteredInvigilators.slice(
    safeInvigPage * INVIGILATORS_PAGE_SIZE,
    (safeInvigPage + 1) * INVIGILATORS_PAGE_SIZE
  );

  const handleSelectExamKind = (nextKind: ExamKind) => {
    if (nextKind === examKind) return;
    setExamKind(nextKind);
    setActiveJobId(null);
    setBanner(null);
    setIsDirty(false);
    setValidationIssues([]);
    setExamPage(0);
    setInvigPage(0);
    const nextParams = new URLSearchParams(searchParams);
    if (nextKind === "mid") {
      nextParams.delete("kind");
    } else {
      nextParams.set("kind", nextKind);
    }
    setSearchParams(nextParams, { replace: true });
  };

  const openAddExamModal = () => {
    const nextNum = draft.exams.length + 1;
    setEditingExamModal({
      mode: "add",
      index: null,
      exam: {
        code: `EX-${String(nextNum).padStart(2, "0")}`,
        course_code: "",
        course_name: "",
        section_codes_text: "",
        common_group: "",
        invigilators: [],
        min_capacity: 0,
        allowed_slots: [],
        fixed_day: "",
        fixed_slot_code: "",
        rest_day_exception: false,
        rest_day_exception_reason: "",
      },
    });
  };

  const openEditExamModal = (index: number) => {
    setEditingExamModal({
      mode: "edit",
      index,
      exam: draft.exams[index],
    });
  };

  const handleApplyExamModal = (savedExam: ExamItemDraft) => {
    if (!editingExamModal) return;
    if (editingExamModal.mode === "add") {
      updateDraft((d) => ({ ...d, exams: [...d.exams, savedExam] }));
    } else if (editingExamModal.index !== null) {
      const targetIdx = editingExamModal.index;
      updateDraft((d) => ({
        ...d,
        exams: d.exams.map((x, i) => (i === targetIdx ? savedExam : x)),
      }));
    }
    setEditingExamModal(null);
  };

  const applyMidExamPreset = () => {
    updateDraft((d) => ({
      ...d,
      exam_duration_minutes: 90,
      min_rest_days: 0,
      min_rest_days_hard: false,
      slots: MID_EXAM_PRESET_SLOTS.map((s) => ({ ...s })),
    }));
    setBanner({
      kind: "success",
      text: "Applied Mid-Exam preset (90 min: 2:30, 4:00 exception, 8:00 EC). Click Save Changes to persist.",
    });
  };

  const applyFinalExamPreset = () => {
    updateDraft((d) => ({
      ...d,
      exam_duration_minutes: 180,
      min_rest_days: 1,
      min_rest_days_hard: true,
      slots: FINAL_EXAM_PRESET_SLOTS.map((s) => ({ ...s })),
    }));
    setBanner({
      kind: "success",
      text: "Applied Final-Exam preset (180 min: 2:30, 4:00 exception, 8:00 EC; hard >= 1 free day). Click Save Changes to persist.",
    });
  };

  const crossYearGroups = setupQuery.data?.cross_year_common_groups ?? [];
  const unresolvedCrossYearGroups = crossYearGroups.filter((g) => g.needs_officer_choice);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Exam Schedule</h1>
          <p className="page-subtitle">
            Generate clash-free exam schedules, manage courses and halls, and import or audit BDU exam sheets
          </p>
        </div>

        {terms.length > 0 && (
          <div className="row" style={{ gap: 12, alignItems: "flex-end", flexWrap: "wrap" }}>
            <div className="tabs" role="tablist" aria-label="Exam schedule period" data-testid="exam-kind-switcher">
              <button
                type="button"
                role="tab"
                className="tab-btn"
                aria-selected={examKind === "mid"}
                onClick={() => handleSelectExamKind("mid")}
              >
                Mid-Exam
              </button>
              <button
                type="button"
                role="tab"
                className="tab-btn"
                aria-selected={examKind === "final"}
                onClick={() => handleSelectExamKind("final")}
              >
                Final Exam
              </button>
            </div>

            <div className="field" style={{ minWidth: 220 }}>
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
                  setIsDirty(false);
                  setValidationIssues([]);
                  setExamPreviewErrorCount(0);
                  setExamPage(0);
                  setInvigPage(0);
                }}
              >
                {terms.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                    {t.faculty_name || t.faculty_code ? ` — ${t.faculty_name || t.faculty_code}` : ""}
                  </option>
                ))}
              </select>
            </div>
          </div>
        )}
      </div>

      <GettingStartedGuide
        flow="exam"
        termId={selectedTermId}
        activeJob={activeJob ?? null}
        examPreviewErrorCount={examPreviewErrorCount}
        onSwitchExamTab={(tab, subTab) => {
          setActiveTab(tab);
          if (subTab) {
            setImportSubTab(subTab);
          }
          const nextParams = new URLSearchParams(searchParams);
          if (tab === "schedule") {
            nextParams.delete("tab");
          } else if (tab === "import") {
            nextParams.set("tab", subTab ?? importSubTab);
          } else {
            nextParams.set("tab", tab);
          }
          setSearchParams(nextParams, { replace: true });
        }}
      />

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

      {terms.length === 0 ? (
        <section className="card">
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
        </section>
      ) : (
        <>
          {/* 4-Tab Navigation Bar */}
          <div
            className="row"
            style={{ justifyContent: "space-between", marginBottom: 16, gap: 12 }}
          >
            <div
              className="tabs"
              role="tablist"
              aria-label="Exam schedule sections"
              style={{ flexWrap: "wrap" }}
            >
              {TOP_TABS.map((tab, idx) => {
                const selected = activeTab === tab.id;
                const displayLabel =
                  tab.id === "exams" ? `Exams (${draft.exams.length})` : tab.label;
                return (
                  <button
                    key={tab.id}
                    id={`exam-tab-${tab.id}`}
                    type="button"
                    role="tab"
                    className="tab-btn"
                    aria-selected={selected}
                    aria-controls={`exam-panel-${tab.id}`}
                    tabIndex={selected ? 0 : -1}
                    onClick={() => handleSelectTopTab(tab.id)}
                    onKeyDown={(e) => handleTabKeyDown(e, idx)}
                  >
                    {tab.id === "schedule" && <Play size={13} strokeWidth={1.75} aria-hidden="true" />}
                    {tab.id === "exams" && <ListChecks size={14} strokeWidth={1.5} aria-hidden="true" />}
                    {tab.id === "calendar" && <CalendarClock size={14} strokeWidth={1.5} aria-hidden="true" />}
                    {tab.id === "import" && <Upload size={14} strokeWidth={1.5} aria-hidden="true" />}
                    <span>{displayLabel}</span>
                  </button>
                );
              })}
            </div>

            {isDirty && (
              <div className="row" style={{ gap: 8 }}>
                <span className="badge badge-warning" data-testid="exam-unsaved-indicator">
                  Unsaved changes
                </span>
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  disabled={setupMutation.isPending}
                  onClick={handleSaveSetup}
                >
                  <Save size={14} strokeWidth={1.5} aria-hidden="true" />
                  <span>{setupMutation.isPending ? "Saving…" : "Save Changes"}</span>
                </button>
              </div>
            )}
          </div>

          {validationIssues.length > 0 && (
            <div className="alert alert-error" role="alert" data-testid="exam-validation-errors">
              <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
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

          {/* TAB 1: Schedule & Versions */}
          {activeTab === "schedule" && (
            <div
              id="exam-panel-schedule"
              role="tabpanel"
              aria-labelledby="exam-tab-schedule"
              className="stack"
              style={{ gap: 18, minWidth: 0 }}
            >
              <div className="summary-ribbon" style={{ marginBottom: 0 }} aria-label="Exam setup summary">
                <div className="summary-ribbon-item">
                  <span className="summary-ribbon-label">Schedule</span>
                  <span className="summary-ribbon-value">
                    {examKind === "final" ? "Final" : "Mid"} ({draft.exam_duration_minutes}m)
                  </span>
                </div>
                <div className="summary-ribbon-item">
                  <span className="summary-ribbon-label">Days</span>
                  <span className="summary-ribbon-value">{validDays.length}</span>
                </div>
                <div className="summary-ribbon-item">
                  <span className="summary-ribbon-label">Slots</span>
                  <span className="summary-ribbon-value">{draft.slots.length}</span>
                </div>
                <div className="summary-ribbon-item">
                  <span className="summary-ribbon-label">Exams</span>
                  <span className="summary-ribbon-value">{draft.exams.length}</span>
                </div>
              </div>

              {crossYearGroups.length > 0 && (
                <section
                  className="card"
                  style={{ marginBottom: 0, minWidth: 0 }}
                  aria-labelledby="cross-year-heading"
                  data-testid="cross-year-common-panel"
                >
                  <div className="card-header" style={{ marginBottom: 10 }}>
                    <div>
                      <h2 id="cross-year-heading" className="card-title">
                        Cross-Year Common Exams ({crossYearGroups.length})
                      </h2>
                      <p className="card-desc">
                        Common exams spanning years or programs with different usual times need an officer-chosen time before generating.
                      </p>
                    </div>
                    {unresolvedCrossYearGroups.length > 0 ? (
                      <span className="badge badge-warning">
                        {unresolvedCrossYearGroups.length} time choice required
                      </span>
                    ) : (
                      <span className="badge badge-success">All times set</span>
                    )}
                  </div>
                  <div className="stack" style={{ gap: 10 }}>
                    {[...crossYearGroups]
                      .sort((a, b) => Number(b.needs_officer_choice) - Number(a.needs_officer_choice))
                      .map((g) => {
                      const selectedCode = cgSlotDraft[g.common_group] ?? g.chosen_slot_code ?? "";
                      return (
                        <div
                          key={g.common_group}
                          className="inset-band row"
                          style={{ justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}
                        >
                          <div style={{ minWidth: 0 }}>
                            <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                              <strong>{g.course_names.join(" / ")}</strong>
                              <span className="badge badge-neutral mono">{g.common_group}</span>
                              {g.needs_officer_choice && (
                                <span className="badge badge-warning">Choose time</span>
                              )}
                            </div>
                            <div style={{ fontSize: "0.875rem", color: "var(--text-secondary)", marginTop: 4 }}>
                              {g.years
                                .map(
                                  (yr) =>
                                    `Year ${yr} (usual ${g.usual_times_by_year[String(yr)] ?? "any"}): ${(g.sections_by_year[String(yr)] ?? []).join(", ")}`
                                )
                                .join(" · ")}
                            </div>
                          </div>
                          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                            <select
                              aria-label={`Choose time for ${g.common_group}`}
                              className="select"
                              style={{ minWidth: 210 }}
                              value={selectedCode}
                              onChange={(e) =>
                                setCgSlotDraft((prev) => ({
                                  ...prev,
                                  [g.common_group]: e.target.value,
                                }))
                              }
                            >
                              <option value="">Select exam time…</option>
                              {draft.slots
                                .filter((s) => s.code.trim())
                                .map((s) => (
                                  <option key={s.code} value={s.code.trim()}>
                                    {s.code.trim()} — {s.label || s.start_time}
                                    {s.is_exception_only ? " (Exception)" : ""}
                                  </option>
                                ))}
                            </select>
                            <button
                              type="button"
                              className="btn btn-sm btn-primary"
                              disabled={!selectedCode || commonGroupTimeMutation.isPending}
                              onClick={() =>
                                commonGroupTimeMutation.mutate({
                                  common_group: g.common_group,
                                  slot_code: selectedCode,
                                })
                              }
                            >
                              Apply Time
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </section>
              )}

              <section
                className="card"
                style={{ marginBottom: 0, minWidth: 0 }}
                aria-labelledby="exam-controls-heading"
              >
                <div className="card-header" style={{ marginBottom: 12 }}>
                  <div>
                    <h2 id="exam-controls-heading" className="card-title">
                      Run Exam Solver
                    </h2>
                    <p className="card-desc">
                      How long the solver searches for a clash-free, balanced exam layout.
                    </p>
                  </div>
                </div>

                <div className="exam-generate-bar">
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

                  <button
                    type="button"
                    className="btn btn-primary"
                    data-guide-target="generate-exam-btn"
                    disabled={!selectedTermId || generateMutation.isPending || isJobActive}
                    onClick={handleGenerateClick}
                  >
                    <Play size={15} strokeWidth={1.5} aria-hidden="true" />
                    <span>
                      {generateMutation.isPending ? "Starting…" : "Generate Exam Schedule"}
                    </span>
                  </button>
                </div>

                {draft.exams.length === 0 && (
                  <div
                    className="inset-band row"
                    style={{ marginTop: 14, justifyContent: "space-between", gap: 10 }}
                  >
                    <span style={{ fontSize: "0.875rem", color: "var(--text-secondary)" }}>
                      Configure exam days, shifts, and courses before generating.
                    </span>
                    <div className="row" style={{ gap: 8 }}>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => handleSelectTopTab("import")}
                      >
                        Import or Derive Exams
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => handleSelectTopTab("calendar")}
                      >
                        Set Days &amp; Slots
                      </button>
                    </div>
                  </div>
                )}

                {activeJobId && (
                  <div
                    className="job-strip"
                    data-testid="exam-job-panel"
                    data-guide-target="exam-job-status"
                    role="status"
                    aria-live="polite"
                  >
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
                          data-testid={hasDiags ? "exam-job-diagnostics-list" : undefined}
                          data-guide-target="exam-job-diagnostics"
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

              <section className="card" style={{ marginBottom: 0, minWidth: 0 }} aria-labelledby="exam-versions-heading">
                <div className="card-header">
                  <div>
                    <h2 id="exam-versions-heading" className="card-title">
                      Exam Schedule Versions ({versionList.length} / 10 max)
                    </h2>
                    <p className="card-desc">
                      Each run saves a separate draft version. Open a version to review, move exams,
                      publish, or export PDF.
                    </p>
                  </div>
                </div>

                {versionsQuery.isLoading && (
                  <p style={{ color: "var(--text-muted)" }}>Loading exam versions…</p>
                )}
                {!versionsQuery.isLoading && versionList.length === 0 && (
                  <EmptyState
                    icon={<GraduationCap size={18} strokeWidth={1.5} />}
                    title="No exam versions generated yet"
                    description="Configure days, slots, and exams first, then click Generate Exam Schedule."
                    action={
                      <div className="row" style={{ justifyContent: "center" }}>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => handleSelectTopTab("exams")}
                        >
                          Manage Exams
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => handleSelectTopTab("calendar")}
                        >
                          Days, Slots &amp; Halls
                        </button>
                      </div>
                    }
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
                          const q = formatSolverQuality(v.solver_status);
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
                                <span
                                  title={q.tooltip || undefined}
                                  style={{ cursor: q.tooltip ? "help" : undefined }}
                                >
                                  {q.label}
                                </span>
                              </td>
                              <td>
                                <span
                                  className={`badge ${vCount === 0 ? "badge-success" : "badge-danger"}`}
                                >
                                  {vCount} {vCount === 1 ? "violation" : "violations"}
                                </span>
                              </td>
                              <td>
                                <div className="row" style={{ flexWrap: "nowrap", gap: 6 }}>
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
                                    <Download size={13} strokeWidth={1.5} aria-hidden="true" />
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
                                    <FileSpreadsheet size={13} strokeWidth={1.5} aria-hidden="true" />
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
          )}

          {/* TAB 2: Exams (paginated 25/page, modal editor, zero inline checkbox walls) */}
          {activeTab === "exams" && (
            <div
              id="exam-panel-exams"
              role="tabpanel"
              aria-labelledby="exam-tab-exams"
              className="stack"
              style={{ gap: 18, minWidth: 0 }}
            >
              <section className="card" style={{ marginBottom: 0, minWidth: 0 }} aria-labelledby="exams-table-heading">
                <div className="card-header">
                  <div>
                    <h2 id="exams-table-heading" className="card-title">
                      Exams ({draft.exams.length})
                    </h2>
                    <p className="card-desc">
                      Click Edit on any exam to change sections, allowed shifts, pinned date/shift, or invigilators.
                    </p>
                  </div>
                  <div className="row" style={{ gap: 8 }}>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={openAddExamModal}
                    >
                      <Plus size={14} strokeWidth={1.5} aria-hidden="true" />
                      <span>Add Exam</span>
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      disabled={setupMutation.isPending}
                      onClick={handleSaveSetup}
                    >
                      <Save size={14} strokeWidth={1.5} aria-hidden="true" />
                      <span>{setupMutation.isPending ? "Saving…" : "Save Changes"}</span>
                    </button>
                  </div>
                </div>

                {/* Filters */}
                <div className="exam-filter-bar">
                  <div className="field">
                    <label htmlFor="exams-search">Search Exams</label>
                    <div style={{ position: "relative" }}>
                      <Search
                        size={14}
                        strokeWidth={1.5}
                        aria-hidden="true"
                        style={{
                          position: "absolute",
                          left: 10,
                          top: "50%",
                          transform: "translateY(-50%)",
                          color: "var(--text-muted)",
                          pointerEvents: "none",
                        }}
                      />
                      <input
                        id="exams-search"
                        type="search"
                        className="input"
                        style={{ paddingLeft: 32 }}
                        placeholder="Course code, title, section, group…"
                        value={examSearch}
                        onChange={(e) => {
                          setExamSearch(e.target.value);
                          setExamPage(0);
                        }}
                      />
                    </div>
                  </div>

                  <div className="field">
                    <label htmlFor="exams-dept-filter">Department</label>
                    <select
                      id="exams-dept-filter"
                      className="select"
                      value={deptFilter}
                      onChange={(e) => {
                        setDeptFilter(e.target.value);
                        setExamPage(0);
                      }}
                    >
                      <option value="">All departments</option>
                      {deptOptions.map((d) => (
                        <option key={d} value={d}>
                          {d}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="field">
                    <label htmlFor="exams-year-filter">Year</label>
                    <select
                      id="exams-year-filter"
                      className="select"
                      value={yearFilter}
                      onChange={(e) => {
                        setYearFilter(e.target.value);
                        setExamPage(0);
                      }}
                    >
                      <option value="">All years</option>
                      {yearOptions.map((y) => (
                        <option key={y} value={y}>
                          Year {y}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="field">
                    <label htmlFor="exams-shift-filter">Shift</label>
                    <select
                      id="exams-shift-filter"
                      className="select"
                      value={shiftFilter}
                      onChange={(e) => {
                        setShiftFilter(e.target.value);
                        setExamPage(0);
                      }}
                    >
                      <option value="">All shifts</option>
                      <option value="__any__">Any shift</option>
                      {draft.slots
                        .filter((s) => s.code.trim())
                        .map((s) => (
                          <option key={s.code} value={s.code.trim()}>
                            {s.code.trim()}
                          </option>
                        ))}
                    </select>
                  </div>
                </div>

                {draft.exams.length === 0 ? (
                  <EmptyState
                    icon={<ListChecks size={18} strokeWidth={1.5} />}
                    title="No exams added yet"
                    description="Add exams manually, import a 4-sheet workbook, or derive exams from class offerings."
                    action={
                      <div className="row" style={{ justifyContent: "center" }}>
                        <button type="button" className="btn btn-primary btn-sm" onClick={openAddExamModal}>
                          <Plus size={14} strokeWidth={1.5} aria-hidden="true" />
                          Add Exam
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => handleSelectTopTab("import")}
                        >
                          Import &amp; Validate
                        </button>
                      </div>
                    }
                  />
                ) : filteredExams.length === 0 ? (
                  <EmptyState
                    icon={<Search size={18} strokeWidth={1.5} />}
                    title="No matching exams"
                    description="Adjust your search query or filter dropdowns."
                  />
                ) : (
                  <>
                    <div className="table-wrap">
                      <table className="data-table exams-data-table">
                        <thead>
                          <tr>
                            <th>Section</th>
                            <th>Course</th>
                            <th>Shift</th>
                            <th>Common Group</th>
                            <th>Pinned</th>
                            <th>Invigilators</th>
                            <th style={{ width: 100 }}>Actions</th>
                          </tr>
                        </thead>
                        <tbody>
                          {visibleExams.map(({ ex, index }) => {
                            const hasPin = Boolean(ex.fixed_day.trim() || ex.fixed_slot_code.trim());
                            return (
                              <tr key={`${ex.code}-${index}`}>
                                <td className="mono">{ex.section_codes_text || "—"}</td>
                                <td>
                                  <div style={{ fontWeight: 500 }}>
                                    <span className="mono" title={ex.code}>{ex.course_code}</span> — {ex.course_name}
                                  </div>
                                  {ex.min_capacity > 0 && (
                                    <div style={{ fontSize: "0.8125rem", color: "var(--text-muted)", marginTop: 2 }}>
                                      <span className="mono" style={{ whiteSpace: "nowrap" }}>
                                        {ex.min_capacity} seats
                                      </span>
                                    </div>
                                  )}
                                </td>
                                <td className="mono">
                                  {ex.allowed_slots.length > 0
                                    ? ex.allowed_slots.join(", ")
                                    : "Any"}
                                </td>
                                <td className="mono">
                                  {ex.common_group ? (
                                    <span
                                      className="badge badge-primary common-group-badge"
                                      title={ex.common_group}
                                    >
                                      {ex.common_group}
                                    </span>
                                  ) : (
                                    <span style={{ color: "var(--text-muted)" }}>—</span>
                                  )}
                                </td>
                                <td>
                                  {hasPin ? (
                                    <span className="badge badge-warning">
                                      <Pin size={11} strokeWidth={2} aria-hidden="true" />
                                      {[ex.fixed_day, ex.fixed_slot_code].filter(Boolean).join(" · ")}
                                    </span>
                                  ) : (
                                    <span style={{ color: "var(--text-muted)" }}>—</span>
                                  )}
                                </td>
                                <td>
                                  {ex.invigilators.length === 0 ? (
                                    <span style={{ color: "var(--text-muted)", fontSize: "0.8125rem" }}>
                                      Optional
                                    </span>
                                  ) : (
                                    <div className="row" style={{ gap: 4 }}>
                                      {ex.invigilators.slice(0, 2).map((name) => (
                                        <span key={name} className="badge badge-neutral">
                                          {name}
                                        </span>
                                      ))}
                                      {ex.invigilators.length > 2 && (
                                        <span className="badge badge-neutral">
                                          +{ex.invigilators.length - 2}
                                        </span>
                                      )}
                                    </div>
                                  )}
                                </td>
                                <td>
                                  <div className="row" style={{ gap: 4 }}>
                                    <button
                                      type="button"
                                      className="btn-icon"
                                      aria-label={`Edit exam ${ex.course_code || ex.code}`}
                                      onClick={() => openEditExamModal(index)}
                                    >
                                      <Pencil size={14} strokeWidth={1.5} aria-hidden="true" />
                                    </button>
                                    <button
                                      type="button"
                                      className="btn-icon"
                                      aria-label={`Delete exam ${ex.course_code || ex.code}`}
                                      onClick={() =>
                                        updateDraft((d) => ({
                                          ...d,
                                          exams: d.exams.filter((_, i) => i !== index),
                                        }))
                                      }
                                    >
                                      <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                                    </button>
                                  </div>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>

                    <div className="row" style={{ justifyContent: "space-between", marginTop: 12 }}>
                      <span style={{ fontSize: "0.8125rem", color: "var(--text-muted)" }}>
                        Showing {safeExamPage * EXAMS_PAGE_SIZE + 1}–
                        {Math.min((safeExamPage + 1) * EXAMS_PAGE_SIZE, filteredExams.length)} of{" "}
                        {filteredExams.length} exam{filteredExams.length === 1 ? "" : "s"}
                      </span>
                      <div className="row" style={{ gap: 8 }}>
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={safeExamPage === 0}
                          onClick={() => setExamPage((p) => Math.max(0, p - 1))}
                        >
                          Previous
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={safeExamPage >= examTotalPages - 1}
                          onClick={() => setExamPage((p) => Math.min(examTotalPages - 1, p + 1))}
                        >
                          Next
                        </button>
                      </div>
                    </div>
                  </>
                )}

                {/* Collapsed-by-default Advanced JSON editor */}
                <div>
                  <hr className="card-divider" style={{ margin: "18px 0 14px" }} />
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    aria-expanded={showAdvancedJson}
                    onClick={() => {
                      if (!showAdvancedJson) {
                        setAdvancedJson(JSON.stringify(draftToPayload(draft), null, 2));
                      }
                      setShowAdvancedJson((v) => !v);
                    }}
                  >
                    {showAdvancedJson ? (
                      <ChevronDown size={14} strokeWidth={1.5} aria-hidden="true" />
                    ) : (
                      <ChevronRight size={14} strokeWidth={1.5} aria-hidden="true" />
                    )}
                    <Code2 size={14} strokeWidth={1.5} aria-hidden="true" />
                    <span>Advanced: Edit as JSON</span>
                  </button>

                  {showAdvancedJson && (
                    <div style={{ marginTop: 10 }}>
                      <div className="field">
                        <label htmlFor="exam-setup-json">Advanced Exam Setup JSON</label>
                        <textarea
                          id="exam-setup-json"
                          className="textarea mono"
                          rows={10}
                          style={{ fontSize: "0.875rem" }}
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
                </div>
              </section>
            </div>
          )}

          {/* TAB 3: Days, Slots & Halls */}
          {activeTab === "calendar" && (
            <div
              id="exam-panel-calendar"
              role="tabpanel"
              aria-labelledby="exam-tab-calendar"
              className="stack"
              style={{ gap: 18, minWidth: 0 }}
            >
              <section
                className="card"
                style={{ marginBottom: 0, minWidth: 0 }}
                aria-labelledby="calendar-config-heading"
                data-guide-target="exam-calendar-panel"
              >
                <div className="card-header">
                  <div>
                    <h2 id="calendar-config-heading" className="card-title">
                      Exam Days &amp; Daily Shifts
                    </h2>
                    <p className="card-desc">
                      Use a quick preset for mid-exams (90 min) or final exams (180 min), or customize Ethiopian dates and shift times.
                    </p>
                  </div>
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    disabled={setupMutation.isPending}
                    onClick={handleSaveSetup}
                  >
                    <Save size={14} strokeWidth={1.5} aria-hidden="true" />
                    <span>{setupMutation.isPending ? "Saving…" : "Save Changes"}</span>
                  </button>
                </div>

                {/* Quick Shift Presets */}
                <div
                  className="inset-band row"
                  style={{ gap: 10, marginBottom: 18, flexWrap: "wrap" }}
                >
                  <span style={{ fontSize: "0.875rem", fontWeight: 600, color: "var(--text-secondary)" }}>
                    Quick Shift Presets:
                  </span>
                  <button type="button" className="btn btn-sm" onClick={applyMidExamPreset}>
                    Mid-Exam Preset (90 min: 2:30, 4:00, 8:00)
                  </button>
                  <button type="button" className="btn btn-sm" onClick={applyFinalExamPreset}>
                    Final-Exam Preset (180 min: 2:30, 4:00, 8:00)
                  </button>
                </div>

                {/* BDU Exam Rules: Duration, Rest Days, Usual Time per Year */}
                <div className="form-grid" style={{ marginBottom: 18 }} data-testid="exam-policy-fields">
                  <div className="field">
                    <label htmlFor="exam-duration-input">Exam Duration (minutes)</label>
                    <input
                      id="exam-duration-input"
                      type="number"
                      min={30}
                      max={360}
                      className="input mono"
                      value={draft.exam_duration_minutes}
                      onChange={(e) =>
                        updateDraft((d) => ({
                          ...d,
                          exam_duration_minutes: Math.max(30, Number(e.target.value) || 90),
                        }))
                      }
                    />
                    <span className="field-hint">
                      Mid-exam default 90 min; Final exam default 180 min.
                    </span>
                  </div>

                  <div className="field">
                    <label htmlFor="exam-min-rest-input">Free Rest Days Between Exams</label>
                    <div className="row" style={{ gap: 8 }}>
                      <input
                        id="exam-min-rest-input"
                        type="number"
                        min={0}
                        max={7}
                        className="input mono"
                        style={{ maxWidth: 96 }}
                        value={draft.min_rest_days}
                        onChange={(e) =>
                          updateDraft((d) => ({
                            ...d,
                            min_rest_days: Math.max(0, Number(e.target.value) || 0),
                          }))
                        }
                      />
                      <label className="check-chip" style={{ minHeight: 40 }}>
                        <input
                          type="checkbox"
                          checked={draft.min_rest_days_hard}
                          onChange={(e) =>
                            updateDraft((d) => ({
                              ...d,
                              min_rest_days_hard: e.target.checked,
                            }))
                          }
                        />
                        <span>Hard rule (finals)</span>
                      </label>
                    </div>
                    <span className="field-hint">
                      Finals require at least 1 free day; only officer exceptions can override.
                    </span>
                  </div>

                  <div className="field">
                    <label htmlFor="usual-time-y2">Usual Time — 2nd Year (EC)</label>
                    <input
                      id="usual-time-y2"
                      className="input mono"
                      placeholder="8:00"
                      value={draft.year_usual_slots["2"] ?? "8:00"}
                      onChange={(e) => {
                        const val = e.target.value;
                        updateDraft((d) => ({
                          ...d,
                          year_usual_slots: { ...d.year_usual_slots, "2": val },
                        }));
                      }}
                    />
                    <span className="field-hint">Default 8:00 EC (afternoon). 4:00 is exception-only.</span>
                  </div>

                  <div className="field">
                    <label htmlFor="usual-time-y3plus">Usual Time — 3rd Year &amp; Above (EC)</label>
                    <input
                      id="usual-time-y3plus"
                      className="input mono"
                      placeholder="2:30"
                      value={draft.year_usual_slots["3+"] ?? "2:30"}
                      onChange={(e) => {
                        const val = e.target.value;
                        updateDraft((d) => ({
                          ...d,
                          year_usual_slots: { ...d.year_usual_slots, "3+": val },
                        }));
                      }}
                    />
                    <span className="field-hint">Default 2:30 EC (morning). Editable per faculty and term.</span>
                  </div>
                </div>

                {/* Usual Time Overrides by Program & Year */}
                <div
                  className="inset-band"
                  style={{ marginBottom: 18 }}
                  data-testid="program-year-usual-panel"
                >
                  <div
                    className="row"
                    style={{ justifyContent: "space-between", alignItems: "center", gap: 10, marginBottom: 8, flexWrap: "wrap" }}
                  >
                    <div>
                      <strong style={{ fontSize: "0.9375rem" }}>
                        Usual Time Overrides by Program &amp; Year
                      </strong>
                      <p style={{ margin: "2px 0 0", fontSize: "0.875rem", color: "var(--text-secondary)" }}>
                        Optional overrides when programs in the same year use different times (e.g. 3rd EE at 2:30, 3rd CE at 8:00). Year defaults apply to all other programs.
                      </p>
                    </div>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() =>
                        updateDraft((d) => ({
                          ...d,
                          program_year_overrides: [
                            ...d.program_year_overrides,
                            { program: "", year: "3", time: "8:00" },
                          ],
                        }))
                      }
                    >
                      <Plus size={13} strokeWidth={1.5} aria-hidden="true" />
                      Add Program Override
                    </button>
                  </div>

                  <datalist id="program-override-options">
                    {Array.from(
                      new Set([...(setupQuery.data?.programs ?? []), ...deptOptions])
                    )
                      .sort()
                      .map((prog) => (
                        <option key={prog} value={prog} />
                      ))}
                  </datalist>

                  {draft.program_year_overrides.length === 0 ? (
                    <p style={{ margin: 0, fontSize: "0.875rem", color: "var(--text-muted)" }}>
                      No program overrides set. Every program uses the year defaults above.
                    </p>
                  ) : (
                    <div className="table-wrap">
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>Program</th>
                            <th style={{ width: 120 }}>Year</th>
                            <th style={{ width: 140 }}>Usual Time (EC)</th>
                            <th style={{ width: 52 }}>
                              <span className="sr-only">Remove override</span>
                            </th>
                          </tr>
                        </thead>
                        <tbody>
                          {draft.program_year_overrides.map((ov, idx) => (
                            <tr key={idx}>
                              <td>
                                <input
                                  aria-label={`Override ${idx + 1} program`}
                                  list="program-override-options"
                                  className="input"
                                  placeholder="e.g. EE or CE"
                                  value={ov.program}
                                  onChange={(e) => {
                                    const val = e.target.value;
                                    updateDraft((d) => ({
                                      ...d,
                                      program_year_overrides: d.program_year_overrides.map((r, i) =>
                                        i === idx ? { ...r, program: val } : r
                                      ),
                                    }));
                                  }}
                                />
                              </td>
                              <td>
                                <select
                                  aria-label={`Override ${idx + 1} year`}
                                  className="select mono"
                                  value={ov.year}
                                  onChange={(e) => {
                                    const val = e.target.value;
                                    updateDraft((d) => ({
                                      ...d,
                                      program_year_overrides: d.program_year_overrides.map((r, i) =>
                                        i === idx ? { ...r, year: val } : r
                                      ),
                                    }));
                                  }}
                                >
                                  <option value="1">1</option>
                                  <option value="2">2</option>
                                  <option value="3">3</option>
                                  <option value="4">4</option>
                                  <option value="5">5</option>
                                  <option value="6">6</option>
                                  <option value="3+">3+</option>
                                </select>
                              </td>
                              <td>
                                <input
                                  aria-label={`Override ${idx + 1} usual time`}
                                  className="input mono"
                                  placeholder="8:00"
                                  value={ov.time}
                                  onChange={(e) => {
                                    const val = e.target.value;
                                    updateDraft((d) => ({
                                      ...d,
                                      program_year_overrides: d.program_year_overrides.map((r, i) =>
                                        i === idx ? { ...r, time: val } : r
                                      ),
                                    }));
                                  }}
                                />
                              </td>
                              <td>
                                <button
                                  type="button"
                                  className="btn-icon"
                                  aria-label={`Remove program override ${idx + 1}`}
                                  onClick={() =>
                                    updateDraft((d) => ({
                                      ...d,
                                      program_year_overrides: d.program_year_overrides.filter(
                                        (_, i) => i !== idx
                                      ),
                                    }))
                                  }
                                >
                                  <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                                </button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>

                {/* Exam Days */}
                <div>
                  <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
                    <strong style={{ fontSize: "0.9375rem" }}>Exam Days ({validDays.length})</strong>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() =>
                        updateDraft((d) => ({
                          ...d,
                          exam_days: [...d.exam_days, `Day ${d.exam_days.length + 1}`],
                        }))
                      }
                    >
                      <Plus size={13} strokeWidth={1.5} aria-hidden="true" />
                      Add Day
                    </button>
                  </div>

                  {draft.exam_days.length === 0 ? (
                    <p style={{ margin: 0, fontSize: "0.875rem", color: "var(--text-muted)" }}>
                      No exam days configured. Click Add Day to enter dates (e.g. 7/3/2019).
                    </p>
                  ) : (
                    <div className="row" style={{ gap: 8 }}>
                      {draft.exam_days.map((day, idx) => (
                        <div key={idx} className="exam-day-chip">
                          <input
                            aria-label={`Exam day ${idx + 1}`}
                            className="exam-day-input mono"
                            value={day}
                            onChange={(e) => {
                              const val = e.target.value;
                              updateDraft((d) => ({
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
                              updateDraft((d) => ({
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
                  )}
                </div>

                <hr className="card-divider" />

                {/* Daily Exam Slots */}
                <div>
                  <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
                    <strong style={{ fontSize: "0.9375rem" }}>Daily Exam Slots ({draft.slots.length})</strong>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() =>
                        updateDraft((d) => ({
                          ...d,
                          slots: [
                            ...d.slots,
                            {
                              code: `S${d.slots.length + 1}`,
                              label: "",
                              sort_order: d.slots.length + 1,
                              start_time: "",
                              duration_minutes: String(d.exam_duration_minutes || 90),
                              is_exception_only: false,
                            },
                          ],
                        }))
                      }
                    >
                      <Plus size={13} strokeWidth={1.5} aria-hidden="true" />
                      Add Slot
                    </button>
                  </div>

                  <div className="table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th style={{ width: 100 }}>Code</th>
                          <th>Label</th>
                          <th style={{ width: 110 }}>Start (EC)</th>
                          <th style={{ width: 110 }}>Duration (min)</th>
                          <th style={{ width: 120 }}>Exception Only</th>
                          <th style={{ width: 80 }}>Order</th>
                          <th style={{ width: 52 }}>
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
                                value={slot.code}
                                onChange={(e) => {
                                  const val = e.target.value;
                                  updateDraft((d) => ({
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
                                placeholder="e.g. Morning (2:30-4:00 EC)"
                                value={slot.label}
                                onChange={(e) => {
                                  const val = e.target.value;
                                  updateDraft((d) => ({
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
                                placeholder="2:30"
                                value={slot.start_time}
                                onChange={(e) => {
                                  const val = e.target.value;
                                  updateDraft((d) => ({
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
                                placeholder="90"
                                value={slot.duration_minutes}
                                onChange={(e) => {
                                  const val = e.target.value;
                                  updateDraft((d) => ({
                                    ...d,
                                    slots: d.slots.map((s, i) =>
                                      i === idx ? { ...s, duration_minutes: val } : s
                                    ),
                                  }));
                                }}
                              />
                            </td>
                            <td>
                              <label className="check-chip" style={{ justifyContent: "center" }}>
                                <input
                                  type="checkbox"
                                  aria-label={`Slot ${idx + 1} exception only`}
                                  checked={Boolean(slot.is_exception_only)}
                                  onChange={(e) => {
                                    const checked = e.target.checked;
                                    updateDraft((d) => ({
                                      ...d,
                                      slots: d.slots.map((s, i) =>
                                        i === idx ? { ...s, is_exception_only: checked } : s
                                      ),
                                    }));
                                  }}
                                />
                                <span>4:00 / Exc</span>
                              </label>
                            </td>
                            <td>
                              <input
                                aria-label={`Slot ${idx + 1} order`}
                                type="number"
                                min={0}
                                className="input mono"
                                value={slot.sort_order}
                                onChange={(e) => {
                                  const parsed = Number(e.target.value);
                                  const val = Number.isFinite(parsed) ? parsed : 0;
                                  updateDraft((d) => ({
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
                                  updateDraft((d) => ({
                                    ...d,
                                    slots: d.slots.filter((_, i) => i !== idx),
                                  }))
                                }
                              >
                                <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </section>

              {/* Exam Halls / Rooms Panel */}
              {selectedTermId && <ExamHallsPanel termId={selectedTermId} />}

              {/* Invigilators (Optional) — collapsed by default, searchable + paginated (20/page) */}
              <section className="card" style={{ marginBottom: 0, minWidth: 0 }} aria-labelledby="exam-invig-heading">
                <div className="row" style={{ justifyContent: "space-between", gap: 12 }}>
                  <button
                    type="button"
                    className="btn btn-ghost"
                    style={{ padding: "0 6px", fontWeight: 600, color: "var(--text)" }}
                    aria-expanded={showInvigilators}
                    onClick={() => setShowInvigilators((v) => !v)}
                    data-testid="toggle-invigilators-btn"
                  >
                    {showInvigilators ? (
                      <ChevronDown size={16} strokeWidth={1.5} aria-hidden="true" />
                    ) : (
                      <ChevronRight size={16} strokeWidth={1.5} aria-hidden="true" />
                    )}
                    <Users size={16} strokeWidth={1.5} aria-hidden="true" />
                    <span id="exam-invig-heading">
                      Invigilators (Optional) — {draft.invigilators.length}
                    </span>
                  </button>

                  {showInvigilators && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        updateDraft((d) => ({
                          ...d,
                          invigilators: [
                            ...d.invigilators,
                            {
                              name: `Invigilator ${d.invigilators.length + 1}`,
                              available_days: [...validDays],
                            },
                          ],
                        }));
                      }}
                    >
                      <Plus size={13} strokeWidth={1.5} aria-hidden="true" />
                      Add Invigilator
                    </button>
                  )}
                </div>

                {showInvigilators && (
                  <div style={{ marginTop: 14 }}>
                    <div className="field" style={{ maxWidth: 340, marginBottom: 12 }}>
                      <label htmlFor="invig-search" className="sr-only">
                        Search invigilators
                      </label>
                      <div style={{ position: "relative" }}>
                        <Search
                          size={14}
                          strokeWidth={1.5}
                          aria-hidden="true"
                          style={{
                            position: "absolute",
                            left: 10,
                            top: "50%",
                            transform: "translateY(-50%)",
                            color: "var(--text-muted)",
                            pointerEvents: "none",
                          }}
                        />
                        <input
                          id="invig-search"
                          type="search"
                          className="input"
                          style={{ paddingLeft: 32 }}
                          placeholder="Search invigilators by name…"
                          value={invigSearch}
                          onChange={(e) => {
                            setInvigSearch(e.target.value);
                            setInvigPage(0);
                          }}
                        />
                      </div>
                    </div>

                    {filteredInvigilators.length === 0 ? (
                      <p style={{ margin: 0, fontSize: "0.8125rem", color: "var(--text-muted)" }}>
                        {draft.invigilators.length === 0
                          ? "No invigilators configured yet. You can leave this empty if invigilators are assigned separately."
                          : "No invigilators match your search."}
                      </p>
                    ) : (
                      <>
                        <div className="table-wrap">
                          <table className="data-table">
                            <thead>
                              <tr>
                                <th style={{ width: 220 }}>Name</th>
                                <th>Available Days</th>
                                <th style={{ width: 52 }}>
                                  <span className="sr-only">Remove invigilator</span>
                                </th>
                              </tr>
                            </thead>
                            <tbody>
                              {visibleInvigilators.map(({ inv, index }) => (
                                <tr key={index}>
                                  <td>
                                    <input
                                      aria-label={`Invigilator ${index + 1} name`}
                                      className="input"
                                      value={inv.name}
                                      onChange={(e) => {
                                        const val = e.target.value;
                                        updateDraft((d) => ({
                                          ...d,
                                          invigilators: d.invigilators.map((x, i) =>
                                            i === index ? { ...x, name: val } : x
                                          ),
                                        }));
                                      }}
                                    />
                                  </td>
                                  <td>
                                    <div className="row" style={{ gap: 6 }}>
                                      {validDays.length === 0 ? (
                                        <span style={{ fontSize: "0.8125rem", color: "var(--text-muted)" }}>
                                          Add exam days above first
                                        </span>
                                      ) : (
                                        validDays.map((day) => {
                                          const checked = inv.available_days.includes(day);
                                          return (
                                            <label key={day} className="check-chip">
                                              <input
                                                type="checkbox"
                                                checked={checked}
                                                onChange={() => {
                                                  updateDraft((d) => ({
                                                    ...d,
                                                    invigilators: d.invigilators.map((x, i) => {
                                                      if (i !== index) return x;
                                                      const next = checked
                                                        ? x.available_days.filter((dd) => dd !== day)
                                                        : [...x.available_days, day];
                                                      return { ...x, available_days: next };
                                                    }),
                                                  }));
                                                }}
                                              />
                                              <span className="mono">{day}</span>
                                            </label>
                                          );
                                        })
                                      )}
                                    </div>
                                  </td>
                                  <td>
                                    <button
                                      type="button"
                                      className="btn-icon"
                                      aria-label={`Remove invigilator ${index + 1}`}
                                      onClick={() =>
                                        updateDraft((d) => ({
                                          ...d,
                                          invigilators: d.invigilators.filter((_, i) => i !== index),
                                        }))
                                      }
                                    >
                                      <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                                    </button>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>

                        {filteredInvigilators.length > INVIGILATORS_PAGE_SIZE && (
                          <div className="row" style={{ justifyContent: "space-between", marginTop: 10 }}>
                            <span style={{ fontSize: "0.8125rem", color: "var(--text-muted)" }}>
                              Showing {safeInvigPage * INVIGILATORS_PAGE_SIZE + 1}–
                              {Math.min(
                                (safeInvigPage + 1) * INVIGILATORS_PAGE_SIZE,
                                filteredInvigilators.length
                              )}{" "}
                              of {filteredInvigilators.length}
                            </span>
                            <div className="row" style={{ gap: 8 }}>
                              <button
                                type="button"
                                className="btn btn-sm"
                                disabled={safeInvigPage === 0}
                                onClick={() => setInvigPage((p) => Math.max(0, p - 1))}
                              >
                                Previous
                              </button>
                              <button
                                type="button"
                                className="btn btn-sm"
                                disabled={safeInvigPage >= invigTotalPages - 1}
                                onClick={() =>
                                  setInvigPage((p) => Math.min(invigTotalPages - 1, p + 1))
                                }
                              >
                                Next
                              </button>
                            </div>
                          </div>
                        )}
                      </>
                    )}
                  </div>
                )}
              </section>
            </div>
          )}

          {/* TAB 4: Import & Validate */}
          {activeTab === "import" && selectedTermId && (
            <div
              id="exam-panel-import"
              role="tabpanel"
              aria-labelledby="exam-tab-import"
            >
              <ExamImportValidateTab
                termId={selectedTermId}
                examKind={examKind}
                availableSlots={draft.slots}
                subTab={importSubTab}
                onSubTabChange={handleSelectImportSubTab}
                onBanner={setBanner}
                onWarnings={setSetupWarnings}
                onPreviewErrorCountChange={setExamPreviewErrorCount}
              />
            </div>
          )}
        </>
      )}

      {editingExamModal && (
        <ExamEditModal
          mode={editingExamModal.mode}
          initialExam={editingExamModal.exam}
          examDays={draft.exam_days}
          slots={draft.slots}
          invigilatorNames={invigilatorNames}
          onClose={() => setEditingExamModal(null)}
          onSave={handleApplyExamModal}
        />
      )}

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
