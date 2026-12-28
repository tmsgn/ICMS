import React from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthProvider } from "../auth/AuthContext";
import { ExamSchedulePage } from "../pages/ExamSchedulePage";
import { VersionViewerPage } from "../pages/VersionViewerPage";
import { PublicExamPage } from "../pages/PublicExamPage";
import { setToken } from "../api/client";

function wrap(ui: React.ReactElement, initialEntries = ["/"]) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={initialEntries}>
        <AuthProvider>{ui}</AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("W16: BDU Mid & Final Exam Scheduling UI", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    setToken(null);
    vi.restoreAllMocks();
  });

  it("switches between Mid-Exam and Final Exam, resolves cross-year common group time, and saves editable year usual times", async () => {
    setToken("officer-token");
    const setupCalls: string[] = [];
    let commonGroupBody: Record<string, unknown> | null = null;
    let savedSetupBody: Record<string, unknown> | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({ id: 1, username: "tt", role: "timetable_officer" }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              name: "2019 Sem I",
              academic_year: "2019",
              semester: "I",
              working_days: [1, 2, 3, 4, 5],
            },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/1/versions?schedule_type=exam")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.includes("/timetable/terms/1/exams/setup") && (!init?.method || init.method === "GET")) {
        setupCalls.push(url);
        const isFinal = url.includes("exam_kind=final");
        return new Response(
          JSON.stringify({
            term_id: 1,
            exam_kind: isFinal ? "final" : "mid",
            has_setup: true,
            exam_days: isFinal ? ["4/5/2019", "6/5/2019", "8/5/2019"] : ["7/3/2019", "8/3/2019"],
            exam_duration_minutes: isFinal ? 180 : 90,
            min_rest_days: isFinal ? 1 : 0,
            min_rest_days_hard: isFinal,
            year_usual_slots: { "2": "8:00", "3+": "2:30" },
            slots: [
              { code: "AM", label: "Morning (2:30 EC)", sort_order: 0, start_time: "2:30", duration_minutes: isFinal ? 180 : 90, is_exception_only: false },
              { code: "EX4", label: "Exception (4:00 EC)", sort_order: 1, start_time: "4:00", duration_minutes: isFinal ? 180 : 90, is_exception_only: true },
              { code: "PM", label: "Afternoon (8:00 EC)", sort_order: 2, start_time: "8:00", duration_minutes: isFinal ? 180 : 90, is_exception_only: false },
            ],
            invigilators: [],
            exams: isFinal
              ? [
                  {
                    code: "EX-DM-CS3A",
                    course_code: "CoSc3021",
                    course_name: "Discrete Mathematics",
                    section_codes: ["CS-3A"],
                    common_group: "CMN-DM",
                    invigilators: [],
                    min_capacity: 40,
                    allowed_slots: [],
                    rest_day_exception: false,
                    rest_day_exception_reason: "",
                  },
                  {
                    code: "EX-DM-SE2A",
                    course_code: "SEng2021",
                    course_name: "Discrete Mathematics",
                    section_codes: ["SE-2A"],
                    common_group: "CMN-DM",
                    invigilators: [],
                    min_capacity: 40,
                    allowed_slots: [],
                    rest_day_exception: false,
                    rest_day_exception_reason: "",
                  },
                ]
              : [],
            cross_year_common_groups: isFinal
              ? [
                  {
                    common_group: "CMN-DM",
                    course_names: ["Discrete Mathematics"],
                    section_codes: ["CS-3A", "SE-2A"],
                    years: [2, 3],
                    usual_times_by_year: { "2": "8:00", "3": "2:30" },
                    sections_by_year: { "2": ["SE-2A"], "3": ["CS-3A"] },
                    chosen_slot_code: null,
                    needs_officer_choice: true,
                  },
                ]
              : [],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/1/exams/common-group-time") && init?.method === "POST") {
        commonGroupBody = JSON.parse(String(init.body));
        return new Response(
          JSON.stringify({
            term_id: 1,
            exam_kind: "final",
            common_group: "CMN-DM",
            slot_code: "EX4",
            updated_exams: 2,
          }),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/1/exams/setup") && init?.method === "POST") {
        savedSetupBody = JSON.parse(String(init.body));
        return new Response(JSON.stringify({ term_id: 1, exam_kind: "final", exams: 2, slots: 3 }), {
          status: 200,
        });
      }
      if (url.endsWith("/timetable/terms/1/rooms")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    wrap(<ExamSchedulePage pollIntervalMs={30} />);

    // Switch to Final Exam
    const switcher = await screen.findByTestId("exam-kind-switcher");
    await user.click(within(switcher).getByRole("tab", { name: /Final Exam/i }));

    // Cross-year common group prompt appears
    const prompt = await screen.findByTestId("cross-year-common-panel");
    expect(prompt).toHaveTextContent("Discrete Mathematics");
    expect(prompt).toHaveTextContent(/Year 2/);
    expect(prompt).toHaveTextContent(/Year 3/);

    await user.selectOptions(within(prompt).getByLabelText(/Choose time for CMN-DM/i), "EX4");
    await user.click(within(prompt).getByRole("button", { name: /Apply Time/i }));

    await waitFor(() => {
      expect(commonGroupBody).toEqual({
        exam_kind: "final",
        common_group: "CMN-DM",
        slot_code: "EX4",
      });
    });

    // Switch to Days, Slots & Halls and edit 2nd Year usual time
    await user.click(screen.getByRole("tab", { name: /Days, Slots & Halls/i }));
    const year2Input = await screen.findByLabelText(/Usual Time — 2nd Year/i);
    expect(year2Input).toHaveValue("8:00");
    await user.clear(year2Input);
    await user.type(year2Input, "2:30");

    await user.click(screen.getAllByRole("button", { name: /Save Changes/i })[0]);
    await waitFor(() => {
      expect(savedSetupBody).not.toBeNull();
    });
    const payload = savedSetupBody as Record<string, unknown> | null;
    expect(payload?.exam_kind).toBe("final");
    expect(payload?.year_usual_slots).toEqual({ "2": "2:30", "3+": "2:30" });
    expect(setupCalls.some((u) => u.includes("exam_kind=final"))).toBe(true);
  });

  it("shows Officer Exceptions and Room Stability panels on VersionViewerPage and supports exception override on ExamMoveModal", async () => {
    setToken("officer-token");
    let moveBodies: Array<Record<string, unknown>> = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/88")) {
        return new Response(
          JSON.stringify({
            id: 88,
            term_id: 2,
            schedule_type: "exam",
            exam_kind: "final",
            exam_duration_minutes: 180,
            min_rest_days: 1,
            min_rest_days_hard: true,
            version_number: 1,
            status: "draft",
            seed: 1,
            solver_status: "OPTIMAL",
            objective_value: 0,
            manually_edited: false,
            published_at: null,
            metrics: {},
            violations: [],
            exam_days: ["3/5/2019", "4/5/2019", "5/5/2019", "6/5/2019"],
            normal_exam_days: ["4/5/2019", "5/5/2019", "6/5/2019"],
            exam_slots: [
              { code: "AM", label: "Morning (2:30 EC)", order: 0 },
              { code: "EX4", label: "Exception (4:00 EC)", order: 1 },
              { code: "PM", label: "Afternoon (8:00 EC)", order: 2 },
            ],
            placements: [
              {
                exam_code: "EX-DM",
                course_code: "CoSc3021",
                course_name: "Discrete Mathematics",
                section_codes: ["CS-3A"],
                common_group: "CMN-DM",
                invigilators: [],
                is_early_exception: true,
                day: "3/5/2019",
                slot_code: "EX4",
                slot_label: "Exception (4:00 EC)",
                room_code: "HALL-1",
              },
            ],
            room_summary: {
              sections_total: 2,
              sections_single_room: 1,
              sections_moved: 1,
              section_rooms: [
                {
                  section_code: "CS-3A",
                  primary_room: "HALL-1",
                  room_count: 2,
                  rooms: ["HALL-1", "HALL-2"],
                  moved_exams: [
                    {
                      exam_code: "EX-ALG",
                      course_code: "CoSc3031",
                      course_name: "Algorithms",
                      day: "6/5/2019",
                      time: "2:30",
                      primary_room: "HALL-1",
                      room_code: "HALL-2",
                      reason: "HALL-1 capacity (45) is below exam need (70).",
                    },
                  ],
                },
              ],
            },
            exceptions: {
              total_count: 3,
              early_date_exceptions: [
                {
                  exam_code: "EX-DM",
                  course_code: "CoSc3021",
                  course_name: "Discrete Mathematics",
                  section_codes: ["CS-3A"],
                  common_group: "CMN-DM",
                  day: "3/5/2019",
                  slot_code: "EX4",
                  time: "4:00",
                  period_start: "4/5/2019",
                  days_early: 1,
                  reason: "Early exam scheduled 1 day(s) before the exam period (starts 4/5/2019).",
                },
              ],
              rest_day_exceptions: [
                {
                  section_code: "CS-3A",
                  first_course: "CoSc3021",
                  first_day: "4/5/2019",
                  second_course: "CoSc3031",
                  second_day: "5/5/2019",
                  free_days: 0,
                  required_free_days: 1,
                  reason: "Officer approved consecutive day.",
                },
              ],
              unusual_time_exceptions: [
                {
                  exam_code: "EX-DM",
                  course_code: "CoSc3021",
                  course_name: "Discrete Mathematics",
                  section_codes: ["CS-3A"],
                  day: "4/5/2019",
                  time: "4:00",
                  reason: "Exception-only time slot (4:00 EC) approved by officer.",
                },
              ],
            },
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms/2/rooms")) {
        return new Response(
          JSON.stringify([
            { id: 1, code: "HALL-1", building: "B1", capacity: 60, room_type: "lecture_hall", display_name: "Hall 1" },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/versions/88/exams/move") && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        moveBodies.push(body);
        if (!body.allow_rest_day_exception) {
          return new Response(
            JSON.stringify({
              ok: false,
              version_id: 88,
              display_message: "Move rejected due to exam rule violations; schedule unchanged.",
              violation_kinds: ["min_rest_days"],
              violations: [
                {
                  kind: "min_rest_days",
                  rule_label: "Rest day between exams",
                  message: "CS-3A needs at least 1 free day between exams.",
                  display_message: "CS-3A needs at least 1 free day between exams.",
                },
              ],
            }),
            { status: 200 }
          );
        }
        return new Response(
          JSON.stringify({
            ok: true,
            version_id: 88,
            display_message: "Moved CoSc3021 with officer rest-day exception.",
            violation_kinds: [],
            violations: [],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={["/staff/timetable/versions/88"]}>
          <Routes>
            <Route path="/staff/timetable/versions/:versionId" element={<VersionViewerPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    );

    const exceptionsPanel = await screen.findByTestId("exam-exceptions-panel");
    expect(exceptionsPanel).toHaveTextContent(/Officer Exceptions \(3\) — Review Before Publishing/i);
    expect(exceptionsPanel).toHaveTextContent(/Early Exam Exceptions \(1\)/i);
    expect(exceptionsPanel).toHaveTextContent(/Officer approved consecutive day/i);

    const roomPanel = await screen.findByTestId("exam-room-stability-panel");
    expect(roomPanel).toHaveTextContent(/HALL-1 capacity \(45\) is below exam need \(70\)/i);

    // Open Move / Swap modal, trigger min_rest_days rejection, then opt into Officer Exception Override
    await user.click(screen.getByRole("button", { name: /move \/ swap cosc3021/i }));
    const modal = await screen.findByTestId("exam-move-modal");
    await user.selectOptions(within(modal).getByLabelText(/^day$/i), "5/5/2019");
    await user.click(within(modal).getByRole("button", { name: /apply move/i }));

    expect(await within(modal).findByTestId("exam-adjust-error")).toHaveTextContent(
      /Rest day between exams/i
    );
    const overridePanel = await within(modal).findByTestId("exam-move-exception-box");
    await user.click(
      within(overridePanel).getByRole("checkbox", { name: /Approve rest-day exception/i })
    );
    await user.click(within(modal).getByRole("button", { name: /apply move/i }));

    await waitFor(() => {
      expect(screen.queryByTestId("exam-move-modal")).not.toBeInTheDocument();
    });
    expect(moveBodies[1]).toMatchObject({
      allow_rest_day_exception: true,
    });
  });

  it("lets students switch between published Mid-Exam and Final Exam on PublicExamPage", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/public/timetable/exams/departments/CS/sections/CS-3A")) {
        const isFinal = url.includes("exam_kind=final");
        return new Response(
          JSON.stringify({
            term_name: "2019 EC Semester I",
            academic_year: "2019",
            semester: "I",
            exam_kind: isFinal ? "final" : "mid",
            available_exam_kinds: ["mid", "final"],
            department: { code: "CS", name: "Computer Science" },
            section: { code: "CS-3A", display_name: "CS Year 3 A", program: "BSc CS", year: 3 },
            exams: [
              {
                date: isFinal ? "3/5/2019" : "7/3/2019",
                date_display: isFinal ? "3 Tir 2019" : "7 Hidar 2019",
                weekday: isFinal ? "Monday" : "Tuesday",
                time: "2:30 EC",
                slot_label: "Morning (2:30 EC)",
                course_code: "CoSc3021",
                course_title: isFinal ? "Final Algorithms" : "Midterm Algorithms",
                room: "HALL-1",
                is_early_exception: isFinal,
              },
            ],
            published_at: "2026-12-26T06:00:00Z",
          }),
          { status: 200 }
        );
      }
      if (url.includes("/public/timetable/exams/faculties")) {
        return new Response(
          JSON.stringify([
            {
              code: "FC",
              name: "Faculty of Computing",
              term_id: 1,
              term_name: "2019 EC Semester I",
              available_exam_kinds: ["mid", "final"],
              departments: [
                {
                  id: 1,
                  code: "CS",
                  name: "Computer Science",
                  sections: [{ code: "CS-3A", display_name: "CS Year 3 A", program: "BSc CS", year: 3 }],
                },
              ],
            },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/public/timetable/exams/departments")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              code: "CS",
              name: "Computer Science",
              sections: [{ code: "CS-3A", display_name: "CS Year 3 A", program: "BSc CS", year: 3 }],
            },
          ]),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    wrap(<PublicExamPage />);

    expect((await screen.findAllByText(/Midterm Algorithms/i)).length).toBeGreaterThanOrEqual(1);
    const kindSelect = await screen.findByLabelText(/Exam Period/i);
    await user.selectOptions(kindSelect, "final");
    expect((await screen.findAllByText(/Final Algorithms/i)).length).toBeGreaterThanOrEqual(1);
    expect((await screen.findAllByText(/Early exam/i)).length).toBeGreaterThanOrEqual(1);
  });

  it("allows officer to pin an early exam date before the normal exam period in ExamEditModal", async () => {
    const { ExamEditModal } = await import("../components/exam/ExamEditModal");
    let savedFixedDay = "";
    const user = userEvent.setup();
    render(
      <ExamEditModal
        mode="edit"
        initialExam={{
          code: "EX-1",
          course_code: "CS301",
          course_name: "Algorithms",
          section_codes_text: "CS-3A",
          common_group: "",
          invigilators: [],
          min_capacity: 40,
          allowed_slots: [],
          fixed_day: "",
          fixed_slot_code: "",
          rest_day_exception: false,
          rest_day_exception_reason: "",
        }}
        examDays={["4/5/2019", "6/5/2019", "8/5/2019"]}
        slots={[
          { code: "AM", label: "Morning (2:30 EC)", sort_order: 0, start_time: "2:30", duration_minutes: "180", is_exception_only: false },
        ]}
        invigilatorNames={[]}
        onSave={(item) => {
          savedFixedDay = item.fixed_day;
        }}
        onClose={() => {}}
      />
    );

    const earlyInput = screen.getByLabelText(/Or Early Exam Date Before Exam Period/i);
    await user.type(earlyInput, "3/5/2019");
    await user.click(screen.getByRole("button", { name: /Apply Changes/i }));
    expect(savedFixedDay).toBe("3/5/2019");
  });

  it("lets officer add and save program+year usual exam time overrides", async () => {
    setToken("officer-token");
    let savedBody: Record<string, unknown> | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({ id: 1, username: "tt", role: "timetable_officer" }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              name: "2019 Sem I",
              academic_year: "2019",
              semester: "I",
              working_days: [1, 2, 3, 4, 5],
            },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/1/versions?schedule_type=exam")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.includes("/timetable/terms/1/exams/setup") && (!init?.method || init.method === "GET")) {
        return new Response(
          JSON.stringify({
            term_id: 1,
            exam_kind: "mid",
            has_setup: true,
            exam_days: ["7/3/2019", "8/3/2019"],
            exam_duration_minutes: 90,
            min_rest_days: 0,
            min_rest_days_hard: false,
            year_usual_slots: { "2": "8:00", "3+": "2:30" },
            program_year_usual_slots: {},
            programs: ["CE", "EE"],
            slots: [
              { code: "AM", label: "Morning (2:30 EC)", sort_order: 0, start_time: "2:30", duration_minutes: 90, is_exception_only: false },
              { code: "PM", label: "Afternoon (8:00 EC)", sort_order: 1, start_time: "8:00", duration_minutes: 90, is_exception_only: false },
            ],
            invigilators: [],
            exams: [
              {
                code: "EX-1",
                course_code: "EE301",
                course_name: "EM Fields",
                section_codes: ["EE-3A"],
                common_group: "",
                invigilators: [],
                min_capacity: 40,
                allowed_slots: [],
                rest_day_exception: false,
                rest_day_exception_reason: "",
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/1/exams/setup") && init?.method === "POST") {
        savedBody = JSON.parse(String(init.body || "{}"));
        return new Response(
          JSON.stringify({
            term_id: 1,
            exam_kind: "mid",
            slots: 2,
            invigilators: 0,
            exams: 1,
            warnings: [],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/1/rooms")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    const user = userEvent.setup();
    wrap(<ExamSchedulePage pollIntervalMs={50} />, ["/exams?tab=calendar"]);

    const panel = await screen.findByTestId("program-year-usual-panel");
    const addBtn = within(panel).getByRole("button", { name: /Add Program Override/i });
    await user.click(addBtn);
    await user.click(addBtn);

    await user.type(screen.getByLabelText("Override 1 program"), "EE");
    await user.selectOptions(screen.getByLabelText("Override 1 year"), "3");
    const time1 = screen.getByLabelText("Override 1 usual time");
    await user.clear(time1);
    await user.type(time1, "2:30");

    await user.type(screen.getByLabelText("Override 2 program"), "CE");
    await user.selectOptions(screen.getByLabelText("Override 2 year"), "3");
    const time2 = screen.getByLabelText("Override 2 usual time");
    await user.clear(time2);
    await user.type(time2, "8:00");

    await user.click(screen.getAllByRole("button", { name: /Save Changes/i })[0]);
    await waitFor(() => {
      expect(savedBody).not.toBeNull();
    });
    expect((savedBody as unknown as Record<string, unknown>).program_year_usual_slots).toEqual({
      "EE:3": "2:30",
      "CE:3": "8:00",
    });
  });
});
