import type {
  ExamSetupResponse,
  ImportBatchItem,
  JobStatusResponse,
  TermSummary,
  VersionSummary,
} from "../api/client";

export type GuideFlow = "class" | "exam";

export type GuideStepId =
  | "create-term"
  | "import-data"
  | "generate"
  | "review"
  | "publish"
  | "export-pdf";

export type GuideStepStatus = "done" | "current" | "stuck" | "upcoming";

export interface GuideStep {
  id: GuideStepId;
  label: string;
  status: GuideStepStatus;
}

export interface GuideAction {
  label: string;
  to: string;
  targetId: string;
  tab?: "schedule" | "exams" | "calendar" | "import";
  subTab?: "workbook" | "offerings" | "validate";
}

export interface GuideState {
  flow: GuideFlow;
  title: string;
  steps: GuideStep[];
  completedCount: number;
  totalCount: number;
  allDone: boolean;
  activeStep: GuideStep | null;
  isStuck: boolean;
  headline: string;
  instruction: string;
  recoveryNote: string | null;
  action: GuideAction | null;
}

const HIDDEN_PREFIX = "icms_guide_hidden_";
const REVIEWED_PREFIX = "icms_guide_reviewed_";
const EXPORTED_PREFIX = "icms_guide_exported_pdf_";
const TOUR_SEEN_PREFIX = "icms_spotlight_tour_done_";

function safeGet(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeSet(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // ignore storage errors in restricted environments
  }
}

function safeRemove(key: string): void {
  try {
    window.localStorage.removeItem(key);
  } catch {
    // ignore
  }
}

function readIdList(key: string): number[] {
  const raw = safeGet(key);
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((x): x is number => typeof x === "number" && Number.isFinite(x));
  } catch {
    return [];
  }
}

function addIdToList(key: string, id: number): number[] {
  const existing = readIdList(key);
  if (existing.includes(id)) return existing;
  const next = [...existing, id];
  safeSet(key, JSON.stringify(next));
  return next;
}

export function isGuideHidden(flow: GuideFlow): boolean {
  return safeGet(`${HIDDEN_PREFIX}${flow}`) === "1";
}

export function setGuideHidden(flow: GuideFlow, hidden: boolean): void {
  safeSet(`${HIDDEN_PREFIX}${flow}`, hidden ? "1" : "0");
}

export function hasSeenSpotlightTour(username?: string | null): boolean {
  const key = (username || "staff").trim().toLowerCase();
  return safeGet(`${TOUR_SEEN_PREFIX}${key}`) === "1";
}

export function setSpotlightTourSeen(username?: string | null, seen = true): void {
  const key = (username || "staff").trim().toLowerCase();
  safeSet(`${TOUR_SEEN_PREFIX}${key}`, seen ? "1" : "0");
}

export const AUTO_TOUR_DELAY_MS = 80;
export const AUTO_TOUR_MAX_ELAPSED_MS = 1000;

function isInteractiveInputFocused(): boolean {
  if (typeof document === "undefined") return false;
  const el = document.activeElement as HTMLElement | null;
  if (!el) return false;
  const tag = el.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable;
}

export interface ScheduleFirstLoginTourOptions {
  delayMs?: number;
  maxElapsedMs?: number;
  now?: () => number;
  onTrigger: () => void;
  onCancel?: (reason: "user_interaction" | "input_focused" | "too_late") => void;
}

/**
 * Schedules the one-time first-login spotlight tour without waiting for slow network data.
 * Safe under React 18 StrictMode double-mount/cleanup, cancels immediately if the user
 * starts clicking or typing, and refuses to pop up late if throttled past `maxElapsedMs`.
 */
export function scheduleFirstLoginTour({
  delayMs = AUTO_TOUR_DELAY_MS,
  maxElapsedMs = AUTO_TOUR_MAX_ELAPSED_MS,
  now = () => Date.now(),
  onTrigger,
  onCancel,
}: ScheduleFirstLoginTourOptions): () => void {
  if (isInteractiveInputFocused()) {
    onCancel?.("input_focused");
    return () => {};
  }

  let finished = false;
  const scheduledAt = now();

  const cleanupListeners = () => {
    window.removeEventListener("pointerdown", onUserInteract, true);
    window.removeEventListener("keydown", onUserInteract, true);
    window.removeEventListener("input", onUserInteract, true);
  };

  const onUserInteract = () => {
    if (finished) return;
    finished = true;
    window.clearTimeout(timer);
    cleanupListeners();
    onCancel?.("user_interaction");
  };

  window.addEventListener("pointerdown", onUserInteract, true);
  window.addEventListener("keydown", onUserInteract, true);
  window.addEventListener("input", onUserInteract, true);

  const timer = window.setTimeout(() => {
    if (finished) return;
    finished = true;
    cleanupListeners();

    if (isInteractiveInputFocused()) {
      onCancel?.("input_focused");
      return;
    }
    if (now() - scheduledAt > maxElapsedMs) {
      onCancel?.("too_late");
      return;
    }
    onTrigger();
  }, delayMs);

  return () => {
    if (finished) return;
    finished = true;
    window.clearTimeout(timer);
    cleanupListeners();
  };
}

export function getReviewedVersionIds(termId: number, flow: GuideFlow): number[] {
  return readIdList(`${REVIEWED_PREFIX}${flow}_${termId}`);
}

export function recordVersionReviewed(termId: number, flow: GuideFlow, versionId: number): void {
  addIdToList(`${REVIEWED_PREFIX}${flow}_${termId}`, versionId);
  try {
    window.dispatchEvent(new CustomEvent("icms:guide-progress"));
  } catch {
    // ignore in non-browser envs
  }
}

export function getExportedPdfVersionIds(termId: number, flow: GuideFlow): number[] {
  return readIdList(`${EXPORTED_PREFIX}${flow}_${termId}`);
}

export function recordPdfExported(termId: number, flow: GuideFlow, versionId: number): void {
  addIdToList(`${EXPORTED_PREFIX}${flow}_${termId}`, versionId);
  try {
    window.dispatchEvent(new CustomEvent("icms:guide-progress"));
  } catch {
    // ignore
  }
}

export function clearWalkthroughSessionData(): void {
  try {
    const keysToRemove: string[] = [];
    for (let i = 0; i < window.localStorage.length; i += 1) {
      const k = window.localStorage.key(i);
      if (k && (k.startsWith(REVIEWED_PREFIX) || k.startsWith(EXPORTED_PREFIX))) {
        keysToRemove.push(k);
      }
    }
    for (const k of keysToRemove) {
      safeRemove(k);
    }
  } catch {
    // ignore
  }
}

export interface ClassGuideInput {
  terms: TermSummary[];
  activeTermId: number | null;
  importBatches: ImportBatchItem[];
  versions: VersionSummary[];
  reviewedVersionIds: number[];
  exportedPdfVersionIds: number[];
  currentPath: string;
  currentVersionId?: number | null;
  currentVersionViolationsCount?: number | null;
  importPreviewErrorCount?: number;
  importUnresolvedLecturerCount?: number;
  importPreviewReady?: boolean;
  activeJob?: JobStatusResponse | null;
  publishError?: string | null;
  isUnscoped403?: boolean;
}

export interface ExamGuideInput {
  terms: TermSummary[];
  activeTermId: number | null;
  classImportBatches: ImportBatchItem[];
  examSetup: ExamSetupResponse | null;
  versions: VersionSummary[];
  reviewedVersionIds: number[];
  exportedPdfVersionIds: number[];
  currentPath: string;
  currentVersionId?: number | null;
  currentVersionViolationsCount?: number | null;
  examPreviewErrorCount?: number;
  activeJob?: JobStatusResponse | null;
  publishError?: string | null;
  isUnscoped403?: boolean;
}

function classifySolverFailure(job: JobStatusResponse): {
  headline: string;
  instruction: string;
  recoveryNote: string;
} {
  const combined = [job.error_message ?? "", ...(job.diagnostics ?? [])]
    .join(" ")
    .toLowerCase();
  if (combined.includes("time") && (combined.includes("limit") || combined.includes("timeout"))) {
    return {
      headline: "Generation ran out of time",
      instruction:
        "Increase Time Limit (seconds) to 120–180 and start generation again so the solver has enough time to find a layout.",
      recoveryNote:
        "Larger faculties with many sections or labs often need 60–180 seconds on the first run.",
    };
  }
  if (
    combined.includes("infeasible") ||
    combined.includes("no feasible") ||
    combined.includes("could not") ||
    combined.includes("conflict") ||
    combined.includes("clash") ||
    combined.includes("capacity") ||
    combined.includes("room")
  ) {
    return {
      headline: "No clash-free schedule found",
      instruction:
        "Review the solver diagnostics below to see which rule, room, or teacher caused the conflict, then update your workbook or Solver Settings and generate again.",
      recoveryNote:
        "Common fixes: add a room/hall with enough capacity, relax a teacher's availability, or adjust band/rest-day rules in Solver Settings.",
    };
  }
  return {
    headline: "Generation failed",
    instruction:
      "Read the error details below, fix the reported issue in your setup or workbook, and try generating again.",
    recoveryNote: job.error_message || "Check the diagnostics list below for the exact cause.",
  };
}

function pickBestVersion(versions: VersionSummary[]): VersionSummary | null {
  if (versions.length === 0) return null;
  const published = versions.find((v) => v.status === "published");
  if (published) return published;
  const clean = versions.find((v) => (v.violations_count ?? 0) === 0);
  return clean ?? versions[0];
}

function buildSteps(
  defs: ReadonlyArray<{ id: GuideStepId; label: string; done: boolean }>,
  stuckStepId: GuideStepId | null
): { steps: GuideStep[]; activeStep: GuideStep | null; completedCount: number } {
  let foundCurrent = false;
  let activeStep: GuideStep | null = null;
  const steps: GuideStep[] = defs.map((d) => {
    if (d.done && stuckStepId !== d.id) {
      return { id: d.id, label: d.label, status: "done" };
    }
    if (!foundCurrent) {
      foundCurrent = true;
      const status: GuideStepStatus = stuckStepId === d.id ? "stuck" : "current";
      const step: GuideStep = { id: d.id, label: d.label, status };
      activeStep = step;
      return step;
    }
    return { id: d.id, label: d.label, status: "upcoming" };
  });
  const completedCount = steps.filter((s) => s.status === "done").length;
  return { steps, activeStep, completedCount };
}

export function computeClassGuideState(input: ClassGuideInput): GuideState {
  const hasTerm = input.terms.length > 0 && input.activeTermId !== null;
  const hasCommittedImport =
    hasTerm && input.importBatches.some((b) => b.status === "committed");
  const hasGenerated = hasTerm && input.versions.length > 0;

  const versionIds = new Set(input.versions.map((v) => v.id));
  const bestVersion = pickBestVersion(input.versions);
  const publishedVersion = input.versions.find((v) => v.status === "published") ?? null;

  const anyCleanVersion = input.versions.some((v) => (v.violations_count ?? 0) === 0);
  const currentVersionClean =
    input.currentVersionId != null &&
    versionIds.has(input.currentVersionId) &&
    (input.currentVersionViolationsCount ?? 0) === 0;
  const hasReviewedVersion =
    hasGenerated &&
    anyCleanVersion &&
    (publishedVersion !== null ||
      input.versions.some(
        (v) => (v.violations_count ?? 0) === 0 && v.manually_edited
      ) ||
      input.reviewedVersionIds.some((id) => {
        const match = input.versions.find((v) => v.id === id);
        return Boolean(match && (match.violations_count ?? 0) === 0);
      }) ||
      currentVersionClean);

  const hasPublished = hasTerm && publishedVersion !== null;
  const hasExportedPdf =
    hasPublished &&
    input.exportedPdfVersionIds.some((id) => versionIds.has(id));

  // Determine stuck condition on the first incomplete step (or active failure)
  let stuckStepId: GuideStepId | null = null;
  if (input.isUnscoped403 && !hasTerm) {
    stuckStepId = "create-term";
  } else if (
    hasTerm &&
    !hasCommittedImport &&
    ((input.importPreviewErrorCount ?? 0) > 0 || (input.importUnresolvedLecturerCount ?? 0) > 0)
  ) {
    stuckStepId = "import-data";
  } else if (
    hasTerm &&
    hasCommittedImport &&
    !hasGenerated &&
    input.activeJob?.status === "failed"
  ) {
    stuckStepId = "generate";
  } else if (hasGenerated && !anyCleanVersion) {
    stuckStepId = "review";
  } else if (hasGenerated && !hasPublished && Boolean(input.publishError)) {
    stuckStepId = "publish";
  }

  const { steps, activeStep, completedCount } = buildSteps(
    [
      { id: "create-term", label: "Create term", done: hasTerm },
      { id: "import-data", label: "Import workbook", done: hasCommittedImport },
      { id: "generate", label: "Generate", done: hasGenerated },
      { id: "review", label: "Review", done: hasReviewedVersion },
      { id: "publish", label: "Publish", done: hasPublished },
      { id: "export-pdf", label: "Export PDF", done: hasExportedPdf },
    ],
    stuckStepId
  );

  const onTerms = input.currentPath.startsWith("/staff/timetable/terms");
  const onGenerate = input.currentPath.startsWith("/staff/timetable/generate");
  const onViewer =
    input.currentPath.startsWith("/staff/timetable/versions/") &&
    input.currentVersionId != null;

  if (!activeStep) {
    return {
      flow: "class",
      title: "Getting started — Class Timetable",
      steps,
      completedCount,
      totalCount: 6,
      allDone: true,
      activeStep: null,
      isStuck: false,
      headline: "All 6 steps complete",
      instruction:
        "Your published class timetable is live for students on the public page and exported to PDF.",
      recoveryNote: null,
      action: {
        label: "View public timetable",
        to: "/timetable",
        targetId: "",
      },
    };
  }

  const isStuck = activeStep.status === "stuck";
  let headline = "";
  let instruction = "";
  let recoveryNote: string | null = null;
  let action: GuideAction | null = null;

  switch (activeStep.id) {
    case "create-term":
      if (input.isUnscoped403) {
        headline = "Faculty assignment required";
        instruction =
          "Your account is not linked to a faculty yet. Ask an administrator to assign your faculty before creating terms.";
        recoveryNote = "Once assigned, sign out and sign back in to reload your faculty permissions.";
        action = null;
      } else {
        headline = "Step 1 of 6: Create your academic term";
        instruction =
          "Enter a term name, academic year, and semester to hold this semester's courses, rooms, and schedules.";
        action = {
          label: onTerms ? "Show me" : "Go to Terms & Imports",
          to: "/staff/timetable/terms",
          targetId: "create-term",
        };
      }
      break;

    case "import-data":
      if ((input.importPreviewErrorCount ?? 0) > 0) {
        const n = input.importPreviewErrorCount!;
        headline = `Workbook has ${n} validation ${n === 1 ? "error" : "errors"}`;
        instruction =
          "Fix the listed rows in your Excel workbook, save the file, and upload it again. Nothing was saved to the term yet.";
        recoveryNote =
          "Tip: you can download the blank template on this page to compare column headers and sheet names.";
        action = {
          label: "Show errors",
          to: "/staff/timetable/terms",
          targetId: "import-errors",
        };
      } else if ((input.importUnresolvedLecturerCount ?? 0) > 0) {
        const n = input.importUnresolvedLecturerCount!;
        headline = `Confirm ${n} similar lecturer ${n === 1 ? "match" : "matches"}`;
        instruction =
          "Choose whether each matched instructor is the same campus lecturer or a new person, then confirm the import.";
        recoveryNote =
          "Use 'Link all exact matches' or 'Treat all remaining as new' to finish quickly.";
        action = {
          label: "Show matches",
          to: "/staff/timetable/terms",
          targetId: "lecturer-matches",
        };
      } else if (input.importPreviewReady) {
        headline = "Step 2 of 6: Confirm your workbook import";
        instruction =
          "Your workbook passed all checks with 0 errors. Click Confirm Import below to save it into this term.";
        action = {
          label: "Show me",
          to: "/staff/timetable/terms",
          targetId: "confirm-import-btn",
        };
      } else {
        headline = "Step 2 of 6: Import your Excel workbook";
        instruction =
          "Upload your term's .xlsx workbook to validate sections, teachers, rooms, and sessions before saving.";
        action = {
          label: onTerms ? "Show me" : "Go to Terms & Imports",
          to: "/staff/timetable/terms",
          targetId: "import-workbook",
        };
      }
      break;

    case "generate":
      if (input.activeJob?.status === "failed") {
        const info = classifySolverFailure(input.activeJob);
        headline = info.headline;
        instruction = info.instruction;
        recoveryNote = info.recoveryNote;
        action = {
          label: onGenerate ? "Show details" : "Go to Generate & Versions",
          to: "/staff/timetable/generate",
          targetId: "job-diagnostics",
        };
      } else if (input.activeJob?.status === "running" || input.activeJob?.status === "queued") {
        headline = "Step 3 of 6: Generating schedule…";
        instruction =
          "The solver is searching for a clash-free class timetable in the background. Wait for the job to finish.";
        action = {
          label: "Watch progress",
          to: "/staff/timetable/generate",
          targetId: "job-status-strip",
        };
      } else {
        headline = "Step 3 of 6: Generate a draft timetable";
        instruction =
          "Run the solver to place every class session without room, teacher, or student-group clashes.";
        action = {
          label: onGenerate ? "Show me" : "Go to Generate & Versions",
          to: "/staff/timetable/generate",
          targetId: "generate-class-btn",
        };
      }
      break;

    case "review": {
      const targetVer = bestVersion;
      const vCount = targetVer?.violations_count ?? 0;
      if (vCount > 0 && targetVer) {
        headline = `Resolve ${vCount} rule ${vCount === 1 ? "violation" : "violations"}`;
        instruction =
          "Publish and Export stay locked while violations exist. Open the draft and move conflicting sessions until violations reach 0.";
        recoveryNote =
          "You can drag any class card onto a green slot, or use Manual Review & Adjust below the grid.";
        action = {
          label: onViewer ? "Show issues" : `Open draft v${targetVer.version_number}`,
          to: `/staff/timetable/versions/${targetVer.id}`,
          targetId: onViewer ? "violations-panel" : "class-viewer-grid",
        };
      } else if (targetVer) {
        headline = "Step 4 of 6: Review your draft schedule";
        instruction =
          "Open your generated draft to inspect sections, teachers, and rooms, and drag or adjust any class if needed.";
        action = {
          label: onViewer ? "Show me" : `Open draft v${targetVer.version_number}`,
          to: `/staff/timetable/versions/${targetVer.id}`,
          targetId: "class-viewer-grid",
        };
      }
      break;
    }

    case "publish": {
      const targetVer = bestVersion;
      if (input.publishError && targetVer) {
        headline = "Publishing blocked by a conflict";
        instruction =
          "Another faculty may already use a shared room or instructor at that time. Adjust the conflicting session or regenerate, then try publishing again.";
        recoveryNote = input.publishError;
        action = {
          label: onViewer ? "Show adjust panel" : `Open draft v${targetVer.version_number}`,
          to: `/staff/timetable/versions/${targetVer.id}`,
          targetId: "manual-adjust-panel",
        };
      } else if (targetVer) {
        headline = "Step 5 of 6: Publish the official timetable";
        instruction =
          "Publishing makes this version live for students on the public page and locks it against accidental edits.";
        action = {
          label: onViewer ? "Show me" : `Open v${targetVer.version_number} to publish`,
          to: `/staff/timetable/versions/${targetVer.id}`,
          targetId: "publish-btn",
        };
      }
      break;
    }

    case "export-pdf": {
      const targetVer = publishedVersion ?? bestVersion;
      if (targetVer) {
        headline = "Step 6 of 6: Export the printable PDF";
        instruction =
          "Download the clean A4 landscape PDF for noticeboards (full booklet or sections, teachers, or rooms only).";
        action = {
          label: onViewer ? "Show me" : `Open v${targetVer.version_number} to export`,
          to: `/staff/timetable/versions/${targetVer.id}`,
          targetId: "export-pdf-btn",
        };
      }
      break;
    }
  }

  return {
    flow: "class",
    title: "Getting started — Class Timetable",
    steps,
    completedCount,
    totalCount: 6,
    allDone: false,
    activeStep,
    isStuck,
    headline,
    instruction,
    recoveryNote,
    action,
  };
}

export function computeExamGuideState(input: ExamGuideInput): GuideState {
  const hasTerm = input.terms.length > 0 && input.activeTermId !== null;
  const hasClassImport =
    hasTerm && input.classImportBatches.some((b) => b.status === "committed");

  const examCount = input.examSetup?.exams?.length ?? 0;
  const dayCount = input.examSetup?.exam_days?.length ?? 0;
  const slotCount = input.examSetup?.slots?.length ?? 0;
  const hasExamSetupReady = hasTerm && examCount > 0 && dayCount > 0 && slotCount > 0;

  const hasGenerated = hasTerm && input.versions.length > 0;
  const versionIds = new Set(input.versions.map((v) => v.id));
  const bestVersion = pickBestVersion(input.versions);
  const publishedVersion = input.versions.find((v) => v.status === "published") ?? null;

  const anyCleanVersion = input.versions.some((v) => (v.violations_count ?? 0) === 0);
  const currentVersionClean =
    input.currentVersionId != null &&
    versionIds.has(input.currentVersionId) &&
    (input.currentVersionViolationsCount ?? 0) === 0;
  const hasReviewedVersion =
    hasGenerated &&
    anyCleanVersion &&
    (publishedVersion !== null ||
      input.versions.some(
        (v) => (v.violations_count ?? 0) === 0 && v.manually_edited
      ) ||
      input.reviewedVersionIds.some((id) => {
        const match = input.versions.find((v) => v.id === id);
        return Boolean(match && (match.violations_count ?? 0) === 0);
      }) ||
      currentVersionClean);

  const hasPublished = hasTerm && publishedVersion !== null;
  const hasExportedPdf =
    hasPublished &&
    input.exportedPdfVersionIds.some((id) => versionIds.has(id));

  let stuckStepId: GuideStepId | null = null;
  if (input.isUnscoped403 && !hasTerm) {
    stuckStepId = "create-term";
  } else if (
    hasTerm &&
    !hasExamSetupReady &&
    ((input.examPreviewErrorCount ?? 0) > 0 || (examCount > 0 && (dayCount === 0 || slotCount === 0)))
  ) {
    stuckStepId = "import-data";
  } else if (
    hasTerm &&
    hasExamSetupReady &&
    !hasGenerated &&
    input.activeJob?.status === "failed"
  ) {
    stuckStepId = "generate";
  } else if (hasGenerated && !anyCleanVersion) {
    stuckStepId = "review";
  } else if (hasGenerated && !hasPublished && Boolean(input.publishError)) {
    stuckStepId = "publish";
  }

  const { steps, activeStep, completedCount } = buildSteps(
    [
      { id: "create-term", label: "Create term", done: hasTerm },
      { id: "import-data", label: "Load exams", done: hasExamSetupReady },
      { id: "generate", label: "Generate", done: hasGenerated },
      { id: "review", label: "Review", done: hasReviewedVersion },
      { id: "publish", label: "Publish", done: hasPublished },
      { id: "export-pdf", label: "Export PDF", done: hasExportedPdf },
    ],
    stuckStepId
  );

  const onExams = input.currentPath.startsWith("/staff/timetable/exams");
  const onViewer =
    input.currentPath.startsWith("/staff/timetable/versions/") &&
    input.currentVersionId != null;

  if (!activeStep) {
    return {
      flow: "exam",
      title: "Getting started — Exam Schedule",
      steps,
      completedCount,
      totalCount: 6,
      allDone: true,
      activeStep: null,
      isStuck: false,
      headline: "All 6 steps complete",
      instruction:
        "Your published exam schedule is live for students on the public exam page and exported to PDF.",
      recoveryNote: null,
      action: {
        label: "View public exams",
        to: "/exams",
        targetId: "",
      },
    };
  }

  const isStuck = activeStep.status === "stuck";
  let headline = "";
  let instruction = "";
  let recoveryNote: string | null = null;
  let action: GuideAction | null = null;

  switch (activeStep.id) {
    case "create-term":
      headline = "Step 1 of 6: Create an academic term first";
      instruction =
        "Exams belong to an academic term (and share its rooms and sections). Create a term and import your class workbook first.";
      action = {
        label: "Go to Terms & Imports",
        to: "/staff/timetable/terms",
        targetId: "create-term",
      };
      break;

    case "import-data":
      if ((input.examPreviewErrorCount ?? 0) > 0) {
        const n = input.examPreviewErrorCount!;
        headline = `Exam workbook has ${n} validation ${n === 1 ? "error" : "errors"}`;
        instruction =
          "Fix the reported rows in Excel (section codes must match your imported class term), save, and upload again.";
        recoveryNote =
          "Tip: if you already imported the class workbook, Derive from Offerings creates the exam list automatically.";
        action = {
          label: "Show errors",
          to: "/staff/timetable/exams?tab=workbook",
          targetId: "exam-import-tools",
          tab: "import",
          subTab: "workbook",
        };
      } else if (examCount > 0 && (dayCount === 0 || slotCount === 0)) {
        headline = "Add exam days and time slots";
        instruction =
          "You have exams listed, but the solver needs at least one exam day and one time slot (e.g. Morning and Afternoon).";
        recoveryNote =
          "Open Days, Slots & Halls, pick the Mid-Exam or Final-Exam preset (or add dates), and click Save Changes.";
        action = {
          label: "Go to Days & Slots",
          to: "/staff/timetable/exams?tab=calendar",
          targetId: "exam-calendar-panel",
          tab: "calendar",
        };
      } else if (!hasClassImport) {
        headline = "Step 2 of 6: Import class data first, then load exams";
        instruction =
          "Import your class workbook on Terms & Imports so sections and exam halls exist, then return here to derive or import exams.";
        action = {
          label: "Go to Terms & Imports",
          to: "/staff/timetable/terms",
          targetId: "import-workbook",
        };
      } else {
        headline = "Step 2 of 6: Load exams, days, and slots";
        instruction =
          "Derive exams automatically from your imported class offerings (recommended), or upload a 4-sheet exam workbook.";
        action = {
          label: onExams ? "Open Derive from Offerings" : "Go to Exam Schedule",
          to: "/staff/timetable/exams?tab=offerings",
          targetId: "exam-import-tools",
          tab: "import",
          subTab: "offerings",
        };
      }
      break;

    case "generate":
      if (input.activeJob?.status === "failed") {
        const info = classifySolverFailure(input.activeJob);
        headline = info.headline;
        instruction = info.instruction;
        recoveryNote =
          "Check hall capacities under Days, Slots & Halls, or add an extra exam day if too many common-course sections overlap.";
        action = {
          label: "Show details",
          to: "/staff/timetable/exams?tab=schedule",
          targetId: "exam-job-diagnostics",
          tab: "schedule",
        };
      } else if (input.activeJob?.status === "running" || input.activeJob?.status === "queued") {
        headline = "Step 3 of 6: Generating exam schedule…";
        instruction =
          "The solver is balancing dates, Morning/Afternoon slots, and halls without student or room clashes.";
        action = {
          label: "Watch progress",
          to: "/staff/timetable/exams?tab=schedule",
          targetId: "exam-job-status",
          tab: "schedule",
        };
      } else {
        headline = "Step 3 of 6: Generate the exam schedule";
        instruction =
          "Run the exam solver to assign every course to a clash-free day, shift, and hall.";
        action = {
          label: onExams ? "Show me" : "Go to Schedule & Versions",
          to: "/staff/timetable/exams?tab=schedule",
          targetId: "generate-exam-btn",
          tab: "schedule",
        };
      }
      break;

    case "review": {
      const targetVer = bestVersion;
      const vCount = targetVer?.violations_count ?? 0;
      if (vCount > 0 && targetVer) {
        headline = `Resolve ${vCount} exam rule ${vCount === 1 ? "violation" : "violations"}`;
        instruction =
          "Open the draft exam schedule and use Move / Swap on any conflicting exam until violations reach 0.";
        action = {
          label: onViewer ? "Show issues" : `Open exam draft v${targetVer.version_number}`,
          to: `/staff/timetable/versions/${targetVer.id}`,
          targetId: onViewer ? "violations-panel" : "exam-viewer-grid",
        };
      } else if (targetVer) {
        headline = "Step 4 of 6: Review the exam grid";
        instruction =
          "Open the generated exam version to check dates, Morning/Afternoon balance, and rooms, or click Move / Swap to adjust.";
        action = {
          label: onViewer ? "Show me" : `Open exam draft v${targetVer.version_number}`,
          to: `/staff/timetable/versions/${targetVer.id}`,
          targetId: "exam-viewer-grid",
        };
      }
      break;
    }

    case "publish": {
      const targetVer = bestVersion;
      if (input.publishError && targetVer) {
        headline = "Exam publish blocked by a conflict";
        instruction =
          "Another faculty already holds a hall or instructor at that date and time. Use Move / Swap to pick another room or shift, then publish again.";
        recoveryNote = input.publishError;
        action = {
          label: onViewer ? "Show me" : `Open exam draft v${targetVer.version_number}`,
          to: `/staff/timetable/versions/${targetVer.id}`,
          targetId: "exam-viewer-grid",
        };
      } else if (targetVer) {
        headline = "Step 5 of 6: Publish the official exam schedule";
        instruction =
          "Publishing releases this exam schedule to students on the public exam page and locks it against accidental edits.";
        action = {
          label: onViewer ? "Show me" : `Open v${targetVer.version_number} to publish`,
          to: `/staff/timetable/versions/${targetVer.id}`,
          targetId: "publish-btn",
        };
      }
      break;
    }

    case "export-pdf": {
      const targetVer = publishedVersion ?? bestVersion;
      if (targetVer) {
        headline = "Step 6 of 6: Export the exam PDF";
        instruction =
          "Download the official BDU flat table or Master / Per-Section PDF to print and share.";
        action = {
          label: onViewer ? "Show me" : `Open v${targetVer.version_number} to export`,
          to: `/staff/timetable/versions/${targetVer.id}`,
          targetId: "export-pdf-btn",
        };
      }
      break;
    }
  }

  return {
    flow: "exam",
    title: "Getting started — Exam Schedule",
    steps,
    completedCount,
    totalCount: 6,
    allDone: false,
    activeStep,
    isStuck,
    headline,
    instruction,
    recoveryNote,
    action,
  };
}

const HIGHLIGHT_CLASS = "guide-highlight";
let activeHighlightTimer: number | null = null;
let activeHighlightEl: HTMLElement | null = null;

export function highlightGuideTarget(targetId: string): boolean {
  if (!targetId || typeof document === "undefined") return false;
  const el = document.querySelector<HTMLElement>(`[data-guide-target="${targetId}"]`);
  if (!el) return false;

  if (activeHighlightEl && activeHighlightEl !== el) {
    activeHighlightEl.classList.remove(HIGHLIGHT_CLASS);
  }
  if (activeHighlightTimer !== null) {
    window.clearTimeout(activeHighlightTimer);
    activeHighlightTimer = null;
  }

  const prefersReduced =
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  if (typeof el.scrollIntoView === "function") {
    el.scrollIntoView({
      behavior: prefersReduced ? "auto" : "smooth",
      block: "center",
    });
  }

  // Restart CSS highlight animation cleanly
  el.classList.remove(HIGHLIGHT_CLASS);
  void el.offsetWidth;
  el.classList.add(HIGHLIGHT_CLASS);
  activeHighlightEl = el;

  // Move focus cleanly to the control (or first interactive input/button inside a container)
  const focusTarget =
    el.matches("button:not(:disabled), a[href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled)")
      ? el
      : el.querySelector<HTMLElement>(
          'input:not([type="hidden"]):not(:disabled):not(.sr-only), select:not(:disabled), button:not(:disabled), a[href]'
        );

  if (focusTarget && typeof focusTarget.focus === "function") {
    focusTarget.focus({ preventScroll: true });
  }

  activeHighlightTimer = window.setTimeout(() => {
    el.classList.remove(HIGHLIGHT_CLASS);
    if (activeHighlightEl === el) activeHighlightEl = null;
    activeHighlightTimer = null;
  }, 2800);

  return true;
}
