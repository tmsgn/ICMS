import React from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthProvider } from "../auth/AuthContext";
import { ExamSchedulePage } from "../pages/ExamSchedulePage";
import { LandingPage } from "../pages/LandingPage";
import { PublicExamPage } from "../pages/PublicExamPage";
import { PublicTimetablePage } from "../pages/PublicTimetablePage";
import { setToken } from "../api/client";

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AuthProvider>{ui}</AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("W5: Public Timetable & Exam Schedule", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    setToken(null);
    vi.restoreAllMocks();
  });

  it("public page shows empty state when no timetable is published (404) and never calls officer routes", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: "No published timetable is available." }), {
        status: 404,
      })
    );

    wrap(<PublicTimetablePage />);

    expect(await screen.findByTestId("public-empty-state")).toHaveTextContent(
      /No Published Timetable Yet/i
    );
    for (const call of fetchMock.mock.calls) {
      expect(String(call[0])).toContain("/public/timetable/");
    }
  });

  it("public page lists published departments and renders read-only section grid without login", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/public/timetable/departments")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              code: "CS",
              name: "Computer Science",
              sections: [
                { code: "CS-3A", display_name: "CS Year 3 A", program: "BSc CS", year: 3 },
                { code: "CS-3B", display_name: "CS Year 3 B", program: "BSc CS", year: 3 },
              ],
            },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/public/timetable/departments/CS/sections/CS-3A")) {
        return new Response(
          JSON.stringify({
            term_name: "2019 EC Semester I",
            department: { code: "CS", name: "Computer Science" },
            section: { code: "CS-3A", display_name: "CS Year 3 A", program: "BSc CS", year: 3 },
            days: ["Monday", "Tuesday"],
            rows: [
              [
                { type: "time", label: "3:50-4:30" },
                { type: "session", rowspan: 1, colspan: 1, lines: ["Algorithms", "Dr. Abebe", "R101"] },
                { type: "empty" },
              ],
              [{ type: "lunch", colspan: 3, label: "Lunch break", time: "6:30-7:30" }],
            ],
            published_at: "2026-12-15T12:00:00Z",
          }),
          { status: 200 }
        );
      }
      if (url.includes("/public/timetable/departments/CS/sections/CS-3B")) {
        return new Response(
          JSON.stringify({
            term_name: "2019 EC Semester I",
            department: { code: "CS", name: "Computer Science" },
            section: { code: "CS-3B", display_name: "CS Year 3 B", program: "BSc CS", year: 3 },
            days: ["Monday", "Tuesday"],
            rows: [
              [
                { type: "time", label: "3:50-4:30" },
                { type: "empty" },
                { type: "session", rowspan: 1, colspan: 1, lines: ["Operating Systems", "R102"] },
              ],
            ],
            published_at: "2026-12-15T12:00:00Z",
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    wrap(<PublicTimetablePage />);

    expect((await screen.findAllByText("Algorithms")).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/3:50-4:30/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/Lunch break/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByTestId("public-mobile-agenda")).toBeInTheDocument();

    // Switch section
    await user.selectOptions(screen.getByLabelText(/^Section$/i), "CS-3B");
    expect(await screen.findAllByText("Operating Systems")).not.toHaveLength(0);

    // Strictly public routes only, no Authorization header
    for (const [url, init] of fetchMock.mock.calls) {
      expect(String(url)).toContain("/public/timetable/");
      const headers = (init?.headers ?? {}) as Record<string, string>;
      expect(headers["Authorization"]).toBeUndefined();
    }
  });

  it("exam schedule page lists exam versions and disables export when violations exist", async () => {
    setToken("officer-token");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({ id: 1, username: "tt", role: "timetable_officer" }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([{ id: 1, name: "2019 Sem I", academic_year: "2019", semester: "I", working_days: [1, 2, 3, 4, 5] }]),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/1/versions?schedule_type=exam")) {
        return new Response(
          JSON.stringify([
            {
              id: 71,
              term_id: 1,
              schedule_type: "exam",
              version_number: 1,
              status: "draft",
              seed: 1,
              solver_status: "OPTIMAL",
              objective_value: 0,
              manually_edited: false,
              published_at: null,
              violations_count: 0,
            },
            {
              id: 72,
              term_id: 1,
              schedule_type: "exam",
              version_number: 2,
              status: "draft",
              seed: 2,
              solver_status: "FEASIBLE",
              objective_value: 5,
              manually_edited: false,
              published_at: null,
              violations_count: 1,
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/versions/71")) {
        return new Response(
          JSON.stringify({
            id: 71,
            term_id: 1,
            schedule_type: "exam",
            version_number: 1,
            status: "draft",
            seed: 1,
            solver_status: "OPTIMAL",
            objective_value: 0,
            manually_edited: false,
            published_at: null,
            metrics: {},
            placements: [{ exam_code: "EX-01", day: "Day 1", slot_code: "AM", room_code: "R101" }],
            violations: [],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/versions/72")) {
        return new Response(
          JSON.stringify({
            id: 72,
            term_id: 1,
            schedule_type: "exam",
            version_number: 2,
            status: "draft",
            seed: 2,
            solver_status: "FEASIBLE",
            objective_value: 5,
            manually_edited: false,
            published_at: null,
            metrics: {},
            placements: [],
            violations: [{ kind: "exam_room_clash", message: "Room overlap" }],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    wrap(<ExamSchedulePage pollIntervalMs={30} />);

    expect(await screen.findByText(/Exams are scheduled per section/i)).toBeInTheDocument();
    expect(await screen.findByText("0 violations")).toBeInTheDocument();
    expect(await screen.findByText("1 violation")).toBeInTheDocument();

    const pdfButtons = screen.getAllByRole("button", { name: /export pdf/i });
    expect(pdfButtons[0]).toBeEnabled();
    expect(pdfButtons[1]).toBeDisabled();
  });

  it("public landing page explains student and staff portals without requiring login", () => {
    wrap(<LandingPage />);
    expect(
      screen.getByRole("heading", { name: /Official class timetables and campus operations/i })
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /View Published Timetable/i })).toHaveAttribute(
      "href",
      "/timetable"
    );
    expect(screen.getByText(/Dormitory Allocation/i)).toBeInTheDocument();
    expect(screen.getByText(/Cafeteria Gate Check-In/i)).toBeInTheDocument();
  });

  it("exam schedule structured form validates inline and submits structured payload without JSON editing", async () => {
    setToken("officer-token");
    let savedPayload: Record<string, unknown> | null = null;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(JSON.stringify({ id: 1, username: "tt", role: "timetable_officer" }), {
          status: 200,
        });
      }
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([{ id: 3, name: "2019 Sem I", academic_year: "2019", semester: "I", working_days: [1, 2, 3, 4, 5] }]),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/3/versions?schedule_type=exam")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/3/exams/setup") && init?.method === "POST") {
        savedPayload = JSON.parse(String(init.body));
        return new Response(JSON.stringify({ term_id: 3, exams: 2, slots: 2 }), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    wrap(<ExamSchedulePage pollIntervalMs={30} />);

    // Structured form visible by default, Advanced JSON collapsed
    expect(await screen.findByText(/1\. Exam Days/i)).toBeInTheDocument();
    expect(screen.queryByLabelText(/Advanced Exam Setup JSON/i)).not.toBeInTheDocument();

    // Add a second exam with empty required fields -> inline validation blocks submit
    await user.click(screen.getByRole("button", { name: /Add Exam/i }));
    await user.click(screen.getByRole("button", { name: /Save Exam Setup/i }));
    expect(await screen.findByTestId("exam-validation-errors")).toHaveTextContent(
      /Exam #2 needs both a course code and course name/i
    );

    // Fill Exam #2 fields and submit
    await user.type(screen.getByLabelText("Course Code", { selector: "#ex-ccode-1" }), "CS202");
    await user.type(screen.getByLabelText("Course Name", { selector: "#ex-cname-1" }), "Algorithms");
    await user.type(screen.getByLabelText(/Section Codes/i, { selector: "#ex-secs-1" }), "CS-2B");
    await user.click(screen.getByRole("button", { name: /Save Exam Setup/i }));

    expect(await screen.findByText(/Saved exam setup: 2 exam\(s\)/i)).toBeInTheDocument();
    expect(savedPayload).not.toBeNull();
  });

  it("loads saved exam setup from GET /exams/setup and displays referenced-item warnings", async () => {
    setToken("officer-token");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(JSON.stringify({ id: 1, username: "tt", role: "timetable_officer" }), {
          status: 200,
        });
      }
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([{ id: 4, name: "2019 Sem I", academic_year: "2019", semester: "I", working_days: [1, 2, 3, 4, 5] }]),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/4/versions?schedule_type=exam")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/4/exams/setup") && (!init?.method || init.method === "GET")) {
        return new Response(
          JSON.stringify({
            term_id: 4,
            has_setup: true,
            exam_days: ["7/3/2019", "8/3/2019"],
            slots: [{ code: "AM", label: "Morning (2:30 EC)", sort_order: 0 }],
            invigilators: [{ name: "Inv Alpha", available_days: ["7/3/2019"] }],
            exams: [
              {
                code: "EX-SAVED",
                course_code: "CoSc3021",
                course_name: "Analysis of Algorithms",
                section_codes: ["CS-3A"],
                common_group: "",
                invigilators: ["Inv Alpha"],
                min_capacity: 50,
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms/4/exams/setup") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            term_id: 4,
            exams: 1,
            slots: 1,
            warnings: ["Exam 'EX-OLD' was kept because an existing exam version references it."],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    wrap(<ExamSchedulePage pollIntervalMs={30} />);

    expect(await screen.findByDisplayValue("7/3/2019")).toBeInTheDocument();
    expect(screen.getByDisplayValue("Analysis of Algorithms")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Save Exam Setup/i }));
    expect(await screen.findByTestId("exam-setup-warnings")).toHaveTextContent(
      /Exam 'EX-OLD' was kept/i
    );
  });

  it("supports Stage E3 exam workbook preview/confirm, derive from offerings, and BDU flat-sheet validation", async () => {
    setToken("officer-token");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(JSON.stringify({ id: 1, username: "tt", role: "timetable_officer" }), {
          status: 200,
        });
      }
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([{ id: 5, name: "2019 Sem I", academic_year: "2019", semester: "I", working_days: [1, 2, 3, 4, 5] }]),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/5/versions?schedule_type=exam")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/5/exams/import/batches")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/5/exams/setup") && (!init?.method || init.method === "GET")) {
        return new Response(
          JSON.stringify({ term_id: 5, has_setup: false, exam_days: [], slots: [], invigilators: [], exams: [] }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms/5/exams/import/preview") && init?.method === "POST") {
        expect(init.body).toBeInstanceOf(FormData);
        return new Response(
          JSON.stringify({
            batch_id: 88,
            term_id: 5,
            status: "preview",
            ok: true,
            counts: { errors: 0, warnings: 0, days: 5, slots: 2, exams: 4, invigilators: 2 },
            errors: [],
            warnings: [],
            exam_days: ["7/3/2019"],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms/5/exams/import/88/confirm") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            batch_id: 88,
            term_id: 5,
            status: "committed",
            counts: { days: 5, slots: 2, exams: 4 },
            warnings: [],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms/5/exams/from-offerings/preview") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            term_id: 5,
            counts: { exams: 2, sections: 2, common_groups: 1 },
            exams: [
              {
                code: "EX-CS-2A-CS201",
                department: "CS",
                year: 2,
                section_codes: ["CS-2A"],
                course_code: "CS201",
                course_name: "Data Structures",
                common_group: "CMN-CS201",
                min_capacity: 50,
              },
              {
                code: "EX-CS-2B-CS201",
                department: "CS",
                year: 2,
                section_codes: ["CS-2B"],
                course_code: "CS201",
                course_name: "Data Structures",
                common_group: "CMN-CS201",
                min_capacity: 45,
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms/5/exams/from-offerings/confirm") && init?.method === "POST") {
        return new Response(
          JSON.stringify({ term_id: 5, counts: { exams: 2, common_groups: 1 }, warnings: [] }),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/5/exams/validate-sheet") && init?.method === "POST") {
        expect(init.body).toBeInstanceOf(FormData);
        return new Response(
          JSON.stringify({
            term_id: 5,
            filename: "mid_exam.xlsx",
            ok: false,
            rows_parsed: 60,
            counts: {
              rows_parsed: 60,
              violations: 1,
              errors: 1,
              warnings: 1,
              suggested_sections: 1,
              suggested_rooms: 1,
            },
            violations: [
              {
                kind: "room_time_overlap",
                rule_label: "Room time overlap",
                message: "Room HALL-2B has overlapping exams on 9/3/2019",
                rows: [4, 22],
              },
            ],
            issues: [
              {
                severity: "error",
                row: 12,
                column: "Date",
                kind: "invalid_ethiopian_date",
                rule_label: "Invalid ethiopian date",
                message: "Row 12: Invalid year 209",
              },
            ],
            suggested_sections: [{ code: "Cyber S-Y3-G-1", department: "Cyber S", year: 3, section: "G-1", first_row: 32 }],
            suggested_rooms: [{ code: "EXT-HALL-9", normalized_code: "EXT-HALL-9", first_row: 31 }],
            draft_version_id: null,
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    wrap(<ExamSchedulePage pollIntervalMs={30} />);

    // 1. Exam Workbook Import preview & confirm
    const wbInput = (await screen.findByLabelText(/Exam Workbook \(.xlsx\)/i)) as HTMLInputElement;
    const wbFile = new File(["dummy"], "exam_list.xlsx", {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    });
    await user.upload(wbInput, wbFile);
    await user.click(screen.getByRole("button", { name: /Upload & Preview/i }));
    expect(await screen.findByTestId("exam-workbook-preview")).toHaveTextContent(/Batch #88/i);
    await user.click(screen.getByRole("button", { name: /Confirm Import/i }));
    expect(await screen.findByText(/Imported exam workbook: 4 exam\(s\)/i)).toBeInTheDocument();

    // 2. Derive from Class Offerings
    await user.click(screen.getByRole("tab", { name: /From Class Offerings/i }));
    await user.click(screen.getByRole("button", { name: /Preview Exam List from Offerings/i }));
    expect(await screen.findByTestId("exam-offerings-preview")).toHaveTextContent(/CMN-CS201/i);
    await user.click(screen.getByRole("button", { name: /Confirm & Save 2 Exam\(s\)/i }));
    expect(await screen.findByText(/Saved 2 exam\(s\) derived from class offerings/i)).toBeInTheDocument();

    // 3. Validate Existing BDU Sheet
    await user.click(screen.getByRole("tab", { name: /Validate BDU Sheet/i }));
    const bduInput = screen.getByLabelText(/Existing BDU Exam Schedule \(.xlsx\)/i) as HTMLInputElement;
    const bduFile = new File(["dummy"], "mid_exam.xlsx", {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    });
    await user.upload(bduInput, bduFile);
    await user.click(screen.getByRole("button", { name: /Validate BDU Sheet/i }));
    const results = await screen.findByTestId("bdu-validation-results");
    expect(results).toHaveTextContent(/Room time overlap/i);
    expect(results).toHaveTextContent(/4, 22/);
    expect(results).toHaveTextContent(/EXT-HALL-9/);
  });

  it("public exam page shows empty state on 404 and renders published section exams without login or invigilators", async () => {
    const fetch404 = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: "No published exam schedule is available." }), {
        status: 404,
      })
    );
    const { unmount } = wrap(<PublicExamPage />);
    expect(await screen.findByTestId("public-exam-empty-state")).toHaveTextContent(
      /No published exam schedule yet/i
    );
    for (const call of fetch404.mock.calls) {
      expect(String(call[0])).toContain("/public/timetable/exams/");
    }
    unmount();

    vi.restoreAllMocks();
    const fetchOk = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/public/timetable/exams/departments")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              code: "CS",
              name: "Computer Science",
              sections: [{ code: "CS-2A", display_name: "CS Year 2 A", program: "BSc CS", year: 2 }],
            },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/public/timetable/exams/departments/CS/sections/CS-2A")) {
        return new Response(
          JSON.stringify({
            term_name: "2019 EC Semester I",
            academic_year: "2019",
            semester: "I",
            department: { code: "CS", name: "Computer Science" },
            section: { code: "CS-2A", display_name: "CS Year 2 A", program: "BSc CS", year: 2 },
            exams: [
              {
                date: "7/3/2019",
                date_display: "7 Hidar 2019",
                weekday: "Monday",
                time: "2:30 EC",
                slot_label: "Morning (2:30-5:30 EC)",
                course_code: "CS201",
                course_title: "Data Structures",
                room: "HALL-1A",
              },
            ],
            published_at: "2026-12-22T07:00:00Z",
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    wrap(<PublicExamPage />);
    const card = await screen.findByTestId("public-exam-card");
    expect(card).toHaveTextContent(/7 Hidar 2019/i);
    expect(card).toHaveTextContent(/Data Structures/i);
    expect(card).toHaveTextContent(/HALL-1A/i);
    expect(card).toHaveTextContent(/2:30 EC/i);
    expect(card.textContent).not.toMatch(/invigilator/i);

    for (const [url, init] of fetchOk.mock.calls) {
      expect(String(url)).toContain("/public/timetable/exams/");
      const headers = (init?.headers ?? {}) as Record<string, string>;
      expect(headers["Authorization"]).toBeUndefined();
    }
  });

  it("opens Exam Export Layout Picker modal and downloads BDU layout PDF", async () => {
    setToken("officer-token");
    const requestedUrls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      requestedUrls.push(url);
      if (url.endsWith("/auth/me")) {
        return new Response(JSON.stringify({ id: 1, username: "tt", role: "timetable_officer" }), {
          status: 200,
        });
      }
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([{ id: 1, name: "2019 Sem I", academic_year: "2019", semester: "I", working_days: [1, 2, 3, 4, 5] }]),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/1/versions?schedule_type=exam")) {
        return new Response(
          JSON.stringify([
            {
              id: 91,
              term_id: 1,
              schedule_type: "exam",
              version_number: 1,
              status: "published",
              seed: 1,
              solver_status: "OPTIMAL",
              objective_value: 0,
              manually_edited: false,
              published_at: "2026-12-22T07:00:00Z",
              violations_count: 0,
            },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/versions/91/export/exam-pdf")) {
        return new Response(new Blob(["%PDF-1.4"], { type: "application/pdf" }), { status: 200 });
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    // Stub URL.createObjectURL for blob download in JSDOM
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => "blob:test");
    URL.revokeObjectURL = vi.fn();

    try {
      const user = userEvent.setup();
      wrap(<ExamSchedulePage pollIntervalMs={30} />);
      const exportBtn = await screen.findByRole("button", { name: /Export PDF/i });
      await user.click(exportBtn);

      const modal = await screen.findByTestId("export-exam-modal");
      expect(modal).toHaveTextContent(/BDU Official Flat Table/i);
      await user.click(screen.getByRole("button", { name: /Download PDF/i }));

      await vi.waitFor(() => {
        expect(requestedUrls.some((u) => u.includes("/timetable/versions/91/export/exam-pdf?layout=bdu"))).toBe(
          true
        );
      });
    } finally {
      URL.createObjectURL = origCreate;
      URL.revokeObjectURL = origRevoke;
    }
  });
});
