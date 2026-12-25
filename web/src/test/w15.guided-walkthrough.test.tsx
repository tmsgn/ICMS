import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { setToken, type ExamSetupResponse, type ImportBatchItem, type JobStatusResponse, type TermSummary, type VersionSummary } from "../api/client";
import { AuthProvider } from "../auth/AuthContext";
import { GuideProvider } from "../context/GuideContext";
import { AppShell } from "../components/Layout";
import { TermsImportsPage } from "../pages/TermsImportsPage";
import { GenerateVersionsPage } from "../pages/GenerateVersionsPage";
import { ExamSchedulePage } from "../pages/ExamSchedulePage";
import { VersionViewerPage } from "../pages/VersionViewerPage";
import {
  AUTO_TOUR_DELAY_MS,
  AUTO_TOUR_MAX_ELAPSED_MS,
  computeClassGuideState,
  computeExamGuideState,
  hasSeenSpotlightTour,
  isGuideHidden,
  scheduleFirstLoginTour,
  setGuideHidden,
  setSpotlightTourSeen,
} from "../utils/walkthrough";

const SAMPLE_TERM: TermSummary = {
  id: 1,
  name: "2019 EC Semester I",
  academic_year: "2019 EC",
  semester: "Semester I",
  working_days: [1, 2, 3, 4, 5],
};

const COMMITTED_BATCH: ImportBatchItem = {
  batch_id: 10,
  kind: "class",
  filename: "computing.xlsx",
  status: "committed",
  uploaded_by: 2,
  counts: { sections: 4, courses: 12, teachers: 8, rooms: 6, offerings: 12 },
  created_at: "2026-01-01T08:00:00Z",
  committed_at: "2026-01-01T08:01:00Z",
};

const DRAFT_VERSION: VersionSummary = {
  id: 101,
  term_id: 1,
  schedule_type: "class",
  version_number: 1,
  status: "draft",
  solver_status: "OPTIMAL",
  objective_value: 12,
  seed: 42,
  manually_edited: false,
  violations_count: 0,
  metrics: {},
  published_at: null,
};

const PUBLISHED_VERSION: VersionSummary = {
  ...DRAFT_VERSION,
  status: "published",
  published_at: "2026-01-01T08:10:00Z",
};

const READY_EXAM_SETUP: ExamSetupResponse = {
  term_id: 1,
  has_setup: true,
  exam_days: ["7/3/2019", "8/3/2019"],
  slots: [
    { code: "MORNING", label: "Morning (2:30-4:00 EC)", sort_order: 1, start_time: "2:30", duration_minutes: 90 },
    { code: "AFTERNOON", label: "Afternoon (8:00-9:30 EC)", sort_order: 2, start_time: "8:00", duration_minutes: 90 },
  ],
  invigilators: [],
  exams: [
    {
      code: "EX-01",
      course_code: "CS101",
      course_name: "Programming",
      section_codes: ["CS1A"],
      common_group: "",
      invigilators: [],
      min_capacity: 40,
      allowed_slots: [],
    },
  ],
};

function makeQc() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
}

describe("W15: Guided Walkthrough state computation (real-data ticks & stuck recovery)", () => {
  it("ticks class timetable steps strictly from live server/download data", () => {
    const s0 = computeClassGuideState({
      terms: [],
      activeTermId: null,
      importBatches: [],
      versions: [],
      reviewedVersionIds: [999], // stale ID must never count
      exportedPdfVersionIds: [999],
      currentPath: "/staff/timetable/terms",
    });
    expect(s0.completedCount).toBe(0);
    expect(s0.activeStep?.id).toBe("create-term");

    const s1 = computeClassGuideState({
      terms: [SAMPLE_TERM],
      activeTermId: 1,
      importBatches: [{ ...COMMITTED_BATCH, status: "preview" }], // preview is not committed
      versions: [],
      reviewedVersionIds: [],
      exportedPdfVersionIds: [],
      currentPath: "/staff/timetable/terms",
    });
    expect(s1.completedCount).toBe(1);
    expect(s1.activeStep?.id).toBe("import-data");

    const s2 = computeClassGuideState({
      terms: [SAMPLE_TERM],
      activeTermId: 1,
      importBatches: [COMMITTED_BATCH],
      versions: [],
      reviewedVersionIds: [],
      exportedPdfVersionIds: [],
      currentPath: "/staff/timetable/generate",
    });
    expect(s2.completedCount).toBe(2);
    expect(s2.activeStep?.id).toBe("generate");

    const s3 = computeClassGuideState({
      terms: [SAMPLE_TERM],
      activeTermId: 1,
      importBatches: [COMMITTED_BATCH],
      versions: [DRAFT_VERSION],
      reviewedVersionIds: [],
      exportedPdfVersionIds: [],
      currentPath: "/staff/timetable/generate",
    });
    expect(s3.completedCount).toBe(3);
    expect(s3.activeStep?.id).toBe("review");

    const s4 = computeClassGuideState({
      terms: [SAMPLE_TERM],
      activeTermId: 1,
      importBatches: [COMMITTED_BATCH],
      versions: [DRAFT_VERSION],
      reviewedVersionIds: [101],
      exportedPdfVersionIds: [],
      currentPath: "/staff/timetable/versions/101",
      currentVersionId: 101,
      currentVersionViolationsCount: 0,
    });
    expect(s4.completedCount).toBe(4);
    expect(s4.activeStep?.id).toBe("publish");

    const s5 = computeClassGuideState({
      terms: [SAMPLE_TERM],
      activeTermId: 1,
      importBatches: [COMMITTED_BATCH],
      versions: [PUBLISHED_VERSION],
      reviewedVersionIds: [101],
      exportedPdfVersionIds: [],
      currentPath: "/staff/timetable/versions/101",
      currentVersionId: 101,
      currentVersionViolationsCount: 0,
    });
    expect(s5.completedCount).toBe(5);
    expect(s5.activeStep?.id).toBe("export-pdf");

    const s6 = computeClassGuideState({
      terms: [SAMPLE_TERM],
      activeTermId: 1,
      importBatches: [COMMITTED_BATCH],
      versions: [PUBLISHED_VERSION],
      reviewedVersionIds: [101],
      exportedPdfVersionIds: [101],
      currentPath: "/staff/timetable/versions/101",
      currentVersionId: 101,
      currentVersionViolationsCount: 0,
    });
    expect(s6.completedCount).toBe(6);
    expect(s6.allDone).toBe(true);
    expect(s6.activeStep).toBeNull();
    expect(s6.action?.label).toBe("View public timetable");

    // Plain-word button labels (never jargon like "Focus..." or "Highlight...")
    expect(s0.action?.label).toBe("Show me");
    expect(s2.action?.label).toBe("Show me");
    expect(s4.action?.label).toBe("Show me");
    expect(s5.action?.label).toBe("Show me");
  });

  it("explains stuck recovery states for import errors, infeasible solver, timeout, and publish conflicts", () => {
    const badImport = computeClassGuideState({
      terms: [SAMPLE_TERM],
      activeTermId: 1,
      importBatches: [],
      versions: [],
      reviewedVersionIds: [],
      exportedPdfVersionIds: [],
      currentPath: "/staff/timetable/terms",
      importPreviewErrorCount: 3,
    });
    expect(badImport.isStuck).toBe(true);
    expect(badImport.activeStep?.id).toBe("import-data");
    expect(badImport.headline).toMatch(/3 validation errors/i);

    const infeasibleJob: JobStatusResponse = {
      job_id: 7,
      term_id: 1,
      schedule_type: "class",
      status: "failed",
      seed: 1,
      version_id: null,
      error_message: "Model is infeasible: room capacity too small",
      diagnostics: ["CS1A requires 80 seats but max lecture hall is 60"],
      started_at: null,
      finished_at: null,
    };
    const stuckSolver = computeClassGuideState({
      terms: [SAMPLE_TERM],
      activeTermId: 1,
      importBatches: [COMMITTED_BATCH],
      versions: [],
      reviewedVersionIds: [],
      exportedPdfVersionIds: [],
      currentPath: "/staff/timetable/generate",
      activeJob: infeasibleJob,
    });
    expect(stuckSolver.isStuck).toBe(true);
    expect(stuckSolver.headline).toMatch(/no clash-free schedule found/i);
    expect(stuckSolver.instruction).toMatch(/diagnostics/i);

    const timeoutJob: JobStatusResponse = {
      ...infeasibleJob,
      error_message: "Solver reached time limit before finding a solution",
      diagnostics: [],
    };
    const stuckTimeout = computeClassGuideState({
      terms: [SAMPLE_TERM],
      activeTermId: 1,
      importBatches: [COMMITTED_BATCH],
      versions: [],
      reviewedVersionIds: [],
      exportedPdfVersionIds: [],
      currentPath: "/staff/timetable/generate",
      activeJob: timeoutJob,
    });
    expect(stuckTimeout.isStuck).toBe(true);
    expect(stuckTimeout.headline).toMatch(/ran out of time/i);
    expect(stuckTimeout.instruction).toMatch(/Time Limit/i);

    const publishBlocked = computeClassGuideState({
      terms: [SAMPLE_TERM],
      activeTermId: 1,
      importBatches: [COMMITTED_BATCH],
      versions: [DRAFT_VERSION],
      reviewedVersionIds: [101],
      exportedPdfVersionIds: [],
      currentPath: "/staff/timetable/versions/101",
      currentVersionId: 101,
      currentVersionViolationsCount: 0,
      publishError: "Shared room NDA-5 already booked by Engineering.",
    });
    expect(publishBlocked.isStuck).toBe(true);
    expect(publishBlocked.activeStep?.id).toBe("publish");
    expect(publishBlocked.recoveryNote).toMatch(/NDA-5/);
  });

  it("computes the separate exam guide independently including missing days/slots recovery", () => {
    const missingDays = computeExamGuideState({
      terms: [SAMPLE_TERM],
      activeTermId: 1,
      classImportBatches: [COMMITTED_BATCH],
      examSetup: { ...READY_EXAM_SETUP, exam_days: [] },
      versions: [],
      reviewedVersionIds: [],
      exportedPdfVersionIds: [],
      currentPath: "/staff/timetable/exams",
    });
    expect(missingDays.isStuck).toBe(true);
    expect(missingDays.activeStep?.id).toBe("import-data");
    expect(missingDays.headline).toMatch(/add exam days/i);

    const readyToGen = computeExamGuideState({
      terms: [SAMPLE_TERM],
      activeTermId: 1,
      classImportBatches: [COMMITTED_BATCH],
      examSetup: READY_EXAM_SETUP,
      versions: [],
      reviewedVersionIds: [],
      exportedPdfVersionIds: [],
      currentPath: "/staff/timetable/exams",
    });
    expect(readyToGen.isStuck).toBe(false);
    expect(readyToGen.completedCount).toBe(2);
    expect(readyToGen.activeStep?.id).toBe("generate");
  });
});

describe("W15: Guided Walkthrough UI integration", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    window.localStorage.clear();
    setToken("officer-token");
    vi.restoreAllMocks();
    Element.prototype.scrollIntoView = vi.fn();
  });

  it("places Create Term at the top of Terms & Imports when there are 0 terms and highlights it from the guide", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/terms")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/timetable/faculties")) {
        return new Response(JSON.stringify([{ id: 1, code: "FCSE", name: "Computing" }]), { status: 200 });
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    const user = userEvent.setup();
    render(
      <QueryClientProvider client={makeQc()}>
        <MemoryRouter initialEntries={["/staff/timetable/terms"]}>
          <GuideProvider>
            <TermsImportsPage />
          </GuideProvider>
        </MemoryRouter>
      </QueryClientProvider>
    );

    const topSlot = await screen.findByTestId("create-term-top-slot");
    expect(within(topSlot).getByRole("heading", { name: /create academic term/i })).toBeInTheDocument();

    const importHeading = screen.getByRole("heading", { name: /^workbook import$/i, level: 2 });
    expect(
      Boolean(topSlot.compareDocumentPosition(importHeading) & Node.DOCUMENT_POSITION_FOLLOWING)
    ).toBe(true);

    const guidePanel = screen.getByTestId("getting-started-class");
    expect(within(guidePanel).getByTestId("guide-progress-badge")).toHaveTextContent("0 of 6 done");
    expect(within(guidePanel).getByTestId("guide-step-create-term")).toHaveAttribute("aria-current", "step");
    expect(within(guidePanel).getByTestId("guide-action-btn")).toHaveTextContent("Show me");

    await user.click(within(guidePanel).getByTestId("guide-action-btn"));
    const highlighted = document.querySelector('[data-guide-target="create-term"]');
    expect(highlighted).toHaveClass("guide-highlight");
  });

  it("returns Create Term to its normal secondary column once a term exists", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/terms")) {
        return new Response(JSON.stringify([SAMPLE_TERM]), { status: 200 });
      }
      if (url.includes("/import/batches")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.includes("/versions")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    render(
      <QueryClientProvider client={makeQc()}>
        <MemoryRouter initialEntries={["/staff/timetable/terms"]}>
          <GuideProvider>
            <TermsImportsPage />
          </GuideProvider>
        </MemoryRouter>
      </QueryClientProvider>
    );

    expect(await screen.findByText("2019 EC Semester I")).toBeInTheDocument();
    expect(screen.queryByTestId("create-term-top-slot")).not.toBeInTheDocument();
    expect(screen.getByTestId("guide-progress-badge")).toHaveTextContent("1 of 6 done");
    expect(screen.getByTestId("guide-step-create-term")).toHaveAttribute("data-status", "done");
    expect(screen.getByTestId("guide-step-import-data")).toHaveAttribute("aria-current", "step");
  });

  it("can hide the guide without blocking the page and reopen it from the topbar Help menu", async () => {
    setSpotlightTourSeen("officer", true);
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({
            id: 2,
            username: "officer",
            role: "timetable_officer",
            faculty_id: 1,
            faculty_code: "FCSE",
            faculty_name: "Computing",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms")) {
        return new Response(JSON.stringify([SAMPLE_TERM]), { status: 200 });
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    const user = userEvent.setup();
    render(
      <QueryClientProvider client={makeQc()}>
        <MemoryRouter initialEntries={["/staff/timetable/terms"]}>
          <AuthProvider>
            <GuideProvider>
              <Routes>
                <Route path="/staff" element={<AppShell />}>
                  <Route path="timetable/terms" element={<TermsImportsPage />} />
                </Route>
              </Routes>
            </GuideProvider>
          </AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>
    );

    expect(await screen.findByTestId("getting-started-class")).toBeInTheDocument();
    const helpBtn = await screen.findByTestId("topbar-help-btn");

    // Hide from panel
    await user.click(screen.getByTestId("guide-hide-btn"));
    expect(screen.queryByTestId("getting-started-class")).not.toBeInTheDocument();
    expect(isGuideHidden("class")).toBe(true);

    // Reopen from Help menu
    await user.click(helpBtn);
    await user.click(await screen.findByTestId("help-toggle-guide-btn"));
    expect(await screen.findByTestId("getting-started-class")).toBeInTheDocument();
    expect(isGuideHidden("class")).toBe(false);
  });

  it("shows the spotlight tour once on first login, supports Back/Next/Escape, replays from Help, and collapses staff menu behind Menu button", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({
            id: 2,
            username: "new_officer",
            role: "timetable_officer",
            faculty_id: 1,
            faculty_code: "FCSE",
            faculty_name: "Computing",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    const user = userEvent.setup();
    render(
      <QueryClientProvider client={makeQc()}>
        <MemoryRouter initialEntries={["/staff/timetable/terms"]}>
          <AuthProvider>
            <GuideProvider>
              <Routes>
                <Route path="/staff" element={<AppShell />}>
                  <Route path="timetable/terms" element={<TermsImportsPage />} />
                </Route>
              </Routes>
            </GuideProvider>
          </AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>
    );

    // Spotlight tour opens automatically on first login
    const tour = await screen.findByTestId("spotlight-tour");
    expect(within(tour).getByTestId("tour-step-counter")).toHaveTextContent(/^Step 1 of [1-5]$/);
    expect(within(tour).getByTestId("tour-back-btn")).toBeDisabled();

    // Advance with Next, return with Back
    await user.click(within(tour).getByTestId("tour-next-btn"));
    expect(within(tour).getByTestId("tour-step-counter")).toHaveTextContent(/^Step 2 of [1-5]$/);
    expect(within(tour).getByTestId("tour-back-btn")).toBeEnabled();
    await user.click(within(tour).getByTestId("tour-back-btn"));
    expect(within(tour).getByTestId("tour-step-counter")).toHaveTextContent(/^Step 1 of [1-5]$/);

    // Close on Escape and mark seen
    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByTestId("spotlight-tour")).not.toBeInTheDocument();
    });
    expect(hasSeenSpotlightTour("new_officer")).toBe(true);

    // Mobile Menu toggle opens/closes the staff sidebar drawer
    const menuBtn = screen.getByTestId("mobile-menu-btn");
    expect(menuBtn).toHaveAttribute("aria-expanded", "false");
    await user.click(menuBtn);
    expect(menuBtn).toHaveAttribute("aria-expanded", "true");
    expect(document.getElementById("staff-sidebar-nav")).toHaveClass("sidebar-mobile-open");
    await user.keyboard("{Escape}");
    expect(menuBtn).toHaveAttribute("aria-expanded", "false");

    // Help -> Replay quick tour reopens the tour at Step 1
    await user.click(screen.getByTestId("topbar-help-btn"));
    await user.click(await screen.findByTestId("help-replay-tour-btn"));
    const replayed = await screen.findByTestId("spotlight-tour");
    expect(within(replayed).getByTestId("tour-step-counter")).toHaveTextContent(/^Step 1 of [1-5]$/);
    await user.click(within(replayed).getByTestId("tour-skip-btn"));
    await waitFor(() => {
      expect(screen.queryByTestId("spotlight-tour")).not.toBeInTheDocument();
    });
  });

  it("renders the all-done action button as an active primary button (not muted)", async () => {
    window.localStorage.setItem("icms_guide_exported_pdf_exam_1", JSON.stringify([202]));
    const publishedExam: VersionSummary = {
      ...PUBLISHED_VERSION,
      id: 202,
      schedule_type: "exam",
    };
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/terms")) {
        return new Response(JSON.stringify([SAMPLE_TERM]), { status: 200 });
      }
      if (url.includes("/import/batches")) {
        return new Response(JSON.stringify([COMMITTED_BATCH]), { status: 200 });
      }
      if (url.includes("/exams/setup")) {
        return new Response(JSON.stringify(READY_EXAM_SETUP), { status: 200 });
      }
      if (url.includes("/versions")) {
        return new Response(JSON.stringify([publishedExam]), { status: 200 });
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    render(
      <QueryClientProvider client={makeQc()}>
        <MemoryRouter initialEntries={["/staff/timetable/exams"]}>
          <GuideProvider>
            <ExamSchedulePage />
          </GuideProvider>
        </MemoryRouter>
      </QueryClientProvider>
    );

    const btn = await screen.findByRole("button", { name: /view public exams/i });
    expect(btn).toBeEnabled();
    expect(btn).toHaveClass("btn-primary");
  });

  it("keeps the exam guide separate from the class guide and shows plain-language explanations", async () => {
    setGuideHidden("class", true);
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/terms")) {
        return new Response(JSON.stringify([SAMPLE_TERM]), { status: 200 });
      }
      if (url.includes("/import/batches")) {
        return new Response(JSON.stringify([COMMITTED_BATCH]), { status: 200 });
      }
      if (url.includes("/exams/setup")) {
        return new Response(JSON.stringify(READY_EXAM_SETUP), { status: 200 });
      }
      if (url.includes("/versions")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.includes("/settings")) {
        return new Response(
          JSON.stringify({ term_id: 1, settings: { solver_time_limit_seconds: 60 } }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    const qc = makeQc();
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={["/staff/timetable/exams"]}>
          <GuideProvider>
            <ExamSchedulePage />
          </GuideProvider>
        </MemoryRouter>
      </QueryClientProvider>
    );

    // Exam guide is visible even when class guide is hidden
    const examGuide = await screen.findByTestId("getting-started-exam");
    expect(within(examGuide).getByText(/getting started — exam schedule/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(within(examGuide).getByTestId("guide-progress-badge")).toHaveTextContent("2 of 6 done");
    });

    // Plain-language explanation beside Time Limit and Versions
    expect(screen.getByText(/how long the solver searches for a clash-free/i)).toBeInTheDocument();
    expect(screen.getByText(/each run saves a separate draft version/i)).toBeInTheDocument();
  });

  it("shows plain-language hints on Generate & Versions and Publish explanation on Version Viewer", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/terms")) {
        return new Response(JSON.stringify([SAMPLE_TERM]), { status: 200 });
      }
      if (url.includes("/import/batches")) {
        return new Response(JSON.stringify([COMMITTED_BATCH]), { status: 200 });
      }
      if (url.includes("/settings")) {
        return new Response(
          JSON.stringify({ term_id: 1, settings: { solver_time_limit_seconds: 60 } }),
          { status: 200 }
        );
      }
      if (url.includes("/versions") && !url.includes("/versions/101")) {
        return new Response(JSON.stringify([DRAFT_VERSION]), { status: 200 });
      }
      if (url.endsWith("/versions/101")) {
        return new Response(
          JSON.stringify({
            ...DRAFT_VERSION,
            placements: [],
            violations: [],
            edit_history: [],
            can_undo: false,
            can_redo: false,
            last_modified: "2026-01-01T08:05:00Z",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/versions/101/resources")) {
        return new Response(JSON.stringify({ sections: [], teachers: [], rooms: [] }), { status: 200 });
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    const { unmount } = render(
      <QueryClientProvider client={makeQc()}>
        <MemoryRouter initialEntries={["/staff/timetable/generate"]}>
          <GuideProvider>
            <GenerateVersionsPage />
          </GuideProvider>
        </MemoryRouter>
      </QueryClientProvider>
    );

    expect(await screen.findByText(/how long the solver searches — higher gives cleaner layouts/i)).toBeInTheDocument();
    expect(screen.getByText(/each generate run saves a separate draft version/i)).toBeInTheDocument();
    unmount();

    render(
      <QueryClientProvider client={makeQc()}>
        <MemoryRouter initialEntries={["/staff/timetable/versions/101"]}>
          <GuideProvider>
            <Routes>
              <Route path="/staff/timetable/versions/:versionId" element={<VersionViewerPage />} />
            </Routes>
          </GuideProvider>
        </MemoryRouter>
      </QueryClientProvider>
    );

    expect(
      await screen.findByText(/publishing makes this version live for students and locks it against edits/i)
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByTestId("guide-progress-badge")).toHaveTextContent("4 of 6 done");
    });
  });

  it("auto-opens the spotlight tour cleanly under React.StrictMode double-mount", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({
            id: 2,
            username: "strict_officer",
            role: "timetable_officer",
            faculty_id: 1,
            faculty_code: "FCSE",
            faculty_name: "Computing",
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    render(
      <React.StrictMode>
        <QueryClientProvider client={makeQc()}>
          <MemoryRouter initialEntries={["/staff/timetable/terms"]}>
            <AuthProvider>
              <GuideProvider>
                <Routes>
                  <Route path="/staff" element={<AppShell />}>
                    <Route path="timetable/terms" element={<TermsImportsPage />} />
                  </Route>
                </Routes>
              </GuideProvider>
            </AuthProvider>
          </MemoryRouter>
        </QueryClientProvider>
      </React.StrictMode>
    );

    const tour = await screen.findByTestId("spotlight-tour");
    expect(within(tour).getByTestId("tour-step-counter")).toHaveTextContent(/^Step 1 of [1-5]$/);
  });
});

describe("W15: First-login tour timing and interaction guards", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  it("triggers promptly within AUTO_TOUR_DELAY_MS when the user has not interacted", () => {
    const onTrigger = vi.fn();
    const onCancel = vi.fn();
    const dispose = scheduleFirstLoginTour({ onTrigger, onCancel });

    vi.advanceTimersByTime(AUTO_TOUR_DELAY_MS - 1);
    expect(onTrigger).not.toHaveBeenCalled();

    vi.advanceTimersByTime(1);
    expect(onTrigger).toHaveBeenCalledTimes(1);
    expect(onCancel).not.toHaveBeenCalled();
    dispose();
    vi.useRealTimers();
  });

  it("cancels immediately if the user starts typing or clicking before it opens", () => {
    const onTrigger = vi.fn();
    const onCancel = vi.fn();
    const dispose = scheduleFirstLoginTour({ onTrigger, onCancel });

    window.dispatchEvent(new KeyboardEvent("keydown", { key: "a" }));
    vi.advanceTimersByTime(AUTO_TOUR_DELAY_MS + 500);
    expect(onTrigger).not.toHaveBeenCalled();
    expect(onCancel).toHaveBeenCalledWith("user_interaction");
    dispose();

    const onTriggerClick = vi.fn();
    const onCancelClick = vi.fn();
    const dispose2 = scheduleFirstLoginTour({
      onTrigger: onTriggerClick,
      onCancel: onCancelClick,
    });
    window.dispatchEvent(new Event("pointerdown"));
    vi.advanceTimersByTime(AUTO_TOUR_DELAY_MS + 500);
    expect(onTriggerClick).not.toHaveBeenCalled();
    expect(onCancelClick).toHaveBeenCalledWith("user_interaction");
    dispose2();
    vi.useRealTimers();
  });

  it("refuses to pop up if an input is already focused or if throttled past maxElapsedMs", () => {
    const input = document.createElement("input");
    document.body.appendChild(input);
    input.focus();

    const onTriggerFocus = vi.fn();
    const onCancelFocus = vi.fn();
    const disposeFocus = scheduleFirstLoginTour({
      onTrigger: onTriggerFocus,
      onCancel: onCancelFocus,
    });
    vi.advanceTimersByTime(AUTO_TOUR_DELAY_MS + 50);
    expect(onTriggerFocus).not.toHaveBeenCalled();
    expect(onCancelFocus).toHaveBeenCalledWith("input_focused");
    disposeFocus();
    input.remove();

    let fakeNow = 1000;
    const onTriggerLate = vi.fn();
    const onCancelLate = vi.fn();
    const disposeLate = scheduleFirstLoginTour({
      now: () => fakeNow,
      onTrigger: onTriggerLate,
      onCancel: onCancelLate,
    });
    fakeNow += AUTO_TOUR_MAX_ELAPSED_MS + 2000;
    vi.advanceTimersByTime(AUTO_TOUR_DELAY_MS);
    expect(onTriggerLate).not.toHaveBeenCalled();
    expect(onCancelLate).toHaveBeenCalledWith("too_late");
    disposeLate();
    vi.useRealTimers();
  });
});
