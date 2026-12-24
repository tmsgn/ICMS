import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  OfficerGridResponse,
  PublicSectionTimetable,
  setToken,
  TermSettings,
} from "../api/client";
import { AuthProvider } from "../auth/AuthContext";
import { BduOfficerGrid, BduPublicDayAgenda, BduPublicGrid } from "../components/BduGrid";
import { ExamHallsPanel, formatRoomTypeLabel } from "../components/exam/ExamHallsPanel";
import { GenerateVersionsPage } from "../pages/GenerateVersionsPage";
import { TermsImportsPage } from "../pages/TermsImportsPage";
import { TimetableSettingsPage } from "../pages/TimetableSettingsPage";
import { VersionViewerPage } from "../pages/VersionViewerPage";

function wrap(ui: React.ReactElement, initialEntries: string[] = ["/"]) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={initialEntries}>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

describe("W13: Stage 3 multi-faculty, custom rooms, Saturday/band settings, reserved slots, and INFEASIBLE diagnostics", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    setToken("admin-jwt");
    vi.restoreAllMocks();
  });

  it("ExamHallsPanel accepts arbitrary custom & multi-type rooms and formats snake_case labels in Title Case", async () => {
    let postedBody: Record<string, unknown> | null = null;
    const rooms = [
      {
        id: 1,
        code: "EE-101",
        building: "Power Block",
        capacity: 40,
        room_type: "high_voltage_lab",
        room_types: ["high_voltage_lab", "electrical_workshop"],
        display_name: "EE-101",
      },
    ];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/terms/5/rooms") && (!init?.method || init.method === "GET")) {
        return new Response(JSON.stringify(rooms), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/5/rooms") && init?.method === "POST") {
        postedBody = JSON.parse(String(init.body));
        const saved = {
          id: 2,
          code: String(postedBody!.code),
          building: String(postedBody!.building ?? ""),
          capacity: Number(postedBody!.capacity),
          room_type: String(postedBody!.room_type),
          room_types: (postedBody!.room_types as string[]) ?? [String(postedBody!.room_type)],
          display_name: String(postedBody!.code),
        };
        rooms.push(saved);
        return new Response(JSON.stringify(saved), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    expect(formatRoomTypeLabel("high_voltage_lab")).toBe("High Voltage Lab");
    expect(formatRoomTypeLabel("chemical_process_lab")).toBe("Chemical Process Lab");
    expect(formatRoomTypeLabel("thermodynamics_lab")).toBe("Thermodynamics Lab");

    const user = userEvent.setup();
    wrap(<ExamHallsPanel termId={5} />);

    expect(await screen.findByText("High Voltage Lab")).toBeInTheDocument();
    expect(screen.getByText("Electrical Workshop")).toBeInTheDocument();

    const codeInput = screen.getByLabelText(/Hall Code/i);
    const buildingInput = screen.getByLabelText(/Building/i);
    const capacityInput = screen.getByLabelText(/Capacity/i);
    const typeInput = screen.getByLabelText(/^Room Type$/i);
    const extraInput = screen.getByLabelText(/Additional Room Types/i);

    await user.type(codeInput, "ME-204");
    await user.type(buildingInput, "Thermo Wing");
    await user.clear(capacityInput);
    await user.type(capacityInput, "35");
    await user.clear(typeInput);
    await user.type(typeInput, "thermodynamics_lab");
    await user.type(extraInput, "chemical_process_lab, tutorial_room");

    const preview = screen.getByTestId("room-types-preview");
    expect(within(preview).getByText("Thermodynamics Lab")).toBeInTheDocument();
    expect(within(preview).getByText("Chemical Process Lab")).toBeInTheDocument();
    expect(within(preview).getByText("Tutorial Room")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Add Hall/i }));

    await waitFor(() => {
      expect(postedBody).not.toBeNull();
    });
    expect(postedBody).toMatchObject({
      code: "ME-204",
      building: "Thermo Wing",
      capacity: 35,
      room_type: "thermodynamics_lab",
      room_types: ["thermodynamics_lab", "chemical_process_lab", "tutorial_room"],
    });
    expect(await screen.findByText(/Saved hall ME-204/i)).toBeInTheDocument();
  });

  it("TimetableSettingsPage supports Saturday working_days toggle, validation, and engineering band settings", async () => {
    const baseDefaults: TermSettings = {
      working_days: [1, 2, 3, 4, 5],
      solver_time_limit_seconds: 60,
      w_gap: 10,
      w_day_length: 10,
      w_home_room: 120,
      w_extra_room: 50,
      w_room_switch: 30,
      w_afternoon: 5,
      w_start: 2,
      band_mode: false,
      allow_single_period_in_band_mode: true,
      allow_cross_band_sessions: false,
      one_lab_per_half_day: true,
      random_seed: null,
      exam_duration_minutes: 90,
      w_exam_room_stability: 30,
      min_rest_days: 0,
      min_rest_days_hard: false,
      seating_ratio: 1.0,
      use_ethiopian_clock: true,
    };
    let saved: TermSettings = { ...baseDefaults };
    let patchedBody: Record<string, unknown> | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes("/timetable/terms") && !url.includes("/settings")) {
        return new Response(
          JSON.stringify([
            {
              id: 8,
              name: "2019 EC Sem II",
              academic_year: "2019 EC",
              semester: "Semester II",
              working_days: saved.working_days,
              faculty_id: 3,
              faculty_code: "ELECTRICAL",
              faculty_name: "Faculty of Electrical Engineering",
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms/8/settings") && (!init?.method || init.method === "GET")) {
        return new Response(
          JSON.stringify({ term_id: 8, settings: saved, defaults: baseDefaults }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms/8/settings") && init?.method === "PATCH") {
        patchedBody = JSON.parse(String(init.body));
        saved = { ...saved, ...(patchedBody as Partial<TermSettings>) };
        return new Response(
          JSON.stringify({ term_id: 8, settings: saved, defaults: baseDefaults }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    wrap(<TimetableSettingsPage />);

    const satCheckbox = await screen.findByRole("checkbox", { name: /Saturday/i });
    expect(satCheckbox).not.toBeChecked();

    const singlePeriodBox = screen.getByRole("checkbox", { name: /Allow 1-period sessions in band mode/i });
    const crossBandBox = screen.getByRole("checkbox", { name: /Allow sessions to span across bands/i });
    expect(singlePeriodBox).toBeChecked();
    expect(crossBandBox).not.toBeChecked();

    // Unchecking every day blocks save with an inline error
    for (const dayName of ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]) {
      await user.click(screen.getByRole("checkbox", { name: new RegExp(dayName, "i") }));
    }
    expect(await screen.findByText(/Select at least one working day/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Save Settings/i })).toBeDisabled();

    // Re-enable Mon-Fri + Saturday and toggle band options
    for (const dayName of ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]) {
      await user.click(screen.getByRole("checkbox", { name: new RegExp(dayName, "i") }));
    }
    await user.click(singlePeriodBox);
    await user.click(crossBandBox);
    await user.click(screen.getByRole("button", { name: /Save Settings/i }));

    await waitFor(() => {
      expect(patchedBody).not.toBeNull();
    });
    expect(patchedBody).toMatchObject({
      working_days: [1, 2, 3, 4, 5, 6],
      allow_single_period_in_band_mode: false,
      allow_cross_band_sessions: true,
    });
    expect(await screen.findByText(/Solver settings saved/i)).toBeInTheDocument();
  });

  it("BduOfficerGrid & BduPublicGrid render custom API period times, 6-day headers, reserved slots, Prac badges, parallel lab pill, and TA cue", async () => {
    const officerGrid: OfficerGridResponse = {
      version_id: 21,
      term_id: 8,
      term_name: "2019 EC Sem II",
      version_number: 1,
      status: "draft",
      manually_edited: false,
      kind: "section",
      key: "ME-Y2-S1",
      label: "Mechanical Y2 S1",
      days: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"],
      day_numbers: [1, 2, 3, 4, 5, 6],
      rows: [
        [
          { type: "time", code: "P3", label: "3:50-4:40" },
          {
            type: "session",
            day: 1,
            start_block: "P3",
            rowspan: 1,
            colspan: 1,
            entries: [
              {
                session_code: "ME201-P",
                occurrence: 1,
                day: 1,
                day_name: "Monday",
                start: 600,
                end: 660,
                start_block: "P3",
                end_block: "P3",
                start_label: "3:50-4:40",
                end_label: "3:50-4:40",
                rowspan: 1,
                course_code: "ME201",
                course_name: "Thermodynamics Lab",
                session_type: "Prac",
                group: "G1",
                parallel_lab_key: "THERMO-PAR-1",
                teacher_roles: { "Eng. Beta": "ta", "Dr. Alpha": "instructor" },
                instructor_attends_lab: false,
                teachers: ["Dr. Alpha", "Eng. Beta"],
                sections: ["ME Y2 S1"],
                section_codes: ["ME-Y2-S1"],
                room: "ME-204",
                room_display: "ME-204",
                lines: ["Thermodynamics Lab", "Prac G1"],
                manually_edited: false,
              },
            ],
          },
          { type: "empty", day: 2, start_block: "P3" },
          {
            type: "reserved",
            day: 3,
            start_block: "P3",
            rowspan: 1,
            colspan: 1,
            label: "Industrial Visit",
            lines: ["Industrial Visit"],
          },
          { type: "empty", day: 4, start_block: "P3" },
          { type: "empty", day: 5, start_block: "P3" },
          { type: "empty", day: 6, start_block: "P3" },
        ],
      ],
      cells: [],
    };

    const { rerender } = render(<BduOfficerGrid grid={officerGrid} />);

    // Strictly uses API period label, not hardcoded 3:50-4:30
    expect(screen.getByText("3:50-4:40")).toBeInTheDocument();
    expect(screen.queryByText("3:50-4:30")).not.toBeInTheDocument();

    // 6-day Mon-Sat header
    expect(screen.getByRole("columnheader", { name: "Saturday" })).toBeInTheDocument();
    expect(screen.getByRole("table")).toHaveClass("bdu-grid-6day");

    // Reserved cell rendered cleanly
    const reservedCell = screen.getByTestId("reserved-cell-3-P3");
    expect(reservedCell).toHaveClass("bdu-cell-reserved");
    expect(within(reservedCell).getByText("Industrial Visit")).toBeInTheDocument();

    // Prac badge, parallel lab pill, and TA cue
    const pracBadge = screen.getByText("Prac");
    expect(pracBadge).toHaveClass("cell-tag-prac");
    expect(screen.getByTestId("parallel-lab-pill-ME201-P-1")).toHaveTextContent("Parallel");
    expect(screen.getByText(/Dr\. Alpha, Eng\. Beta \(TA\)/)).toBeInTheDocument();
    expect(screen.getByText(/TA-led/)).toBeInTheDocument();

    // Public grid & agenda also render reserved slot and custom period time
    const pub: PublicSectionTimetable = {
      term_name: "2019 EC Sem II",
      department: { code: "ME", name: "Mechanical Engineering" },
      section: { code: "ME-Y2-S1", display_name: "ME Y2 S1", program: "Regular", year: 2 },
      days: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"],
      rows: [
        [
          { type: "time", label: "3:50-4:40" },
          { type: "session", lines: ["Fluid Mechanics", "Prac · ME-204"] },
          { type: "empty" },
          { type: "reserved", label: "Department Seminar", lines: ["Department Seminar"] },
          { type: "empty" },
          { type: "empty" },
          { type: "empty" },
        ],
      ],
      published_at: null,
    };

    rerender(
      <>
        <BduPublicGrid timetable={pub} />
        <BduPublicDayAgenda timetable={pub} />
      </>
    );

    expect(screen.getByText("3:50-4:40")).toBeInTheDocument();
    expect(screen.getAllByText("Department Seminar").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole("columnheader", { name: "Saturday" })).toBeInTheDocument();
    const agenda = screen.getByTestId("public-mobile-agenda");
    await userEvent.click(within(agenda).getByRole("tab", { name: "Wed" }));
    expect(within(agenda).getByText("Department Seminar")).toBeInTheDocument();
  });

  it("TermsImportsPage admin Add Faculty modal creates arbitrary faculties", async () => {
    let createdPayload: Record<string, unknown> | null = null;
    const faculties: Array<{
      id: number;
      code: string;
      name: string;
      short_name: string | null;
      is_active: boolean;
    }> = [
      { id: 1, code: "FAC1", name: "Faculty One", short_name: "F1", is_active: true },
    ];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({ id: 1, username: "admin", role: "admin" }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/faculties") && (!init?.method || init.method === "GET")) {
        return new Response(JSON.stringify(faculties), { status: 200 });
      }
      if (url.endsWith("/timetable/faculties") && init?.method === "POST") {
        createdPayload = JSON.parse(String(init.body));
        const created = {
          id: 99,
          code: String(createdPayload!.code),
          name: String(createdPayload!.name),
          short_name: (createdPayload!.short_name as string | null) ?? null,
          is_active: true,
        };
        faculties.push(created);
        return new Response(JSON.stringify(created), { status: 201 });
      }
      if (url.includes("/timetable/terms")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    wrap(
      <AuthProvider>
        <TermsImportsPage />
      </AuthProvider>
    );

    const addBtn = await screen.findByRole("button", { name: /^Add Faculty$/i });
    await user.click(addBtn);

    const modal = await screen.findByTestId("add-faculty-modal");
    await user.type(within(modal).getByLabelText(/Faculty Code/i), "chemical");
    await user.type(within(modal).getByLabelText(/Faculty Name/i), "Faculty of Chemical Engineering");
    await user.type(within(modal).getByLabelText(/Short Name/i), "Chemical");
    await user.click(within(modal).getByRole("button", { name: /Create Faculty/i }));

    await waitFor(() => {
      expect(createdPayload).not.toBeNull();
    });
    expect(createdPayload).toEqual({
      code: "CHEMICAL",
      name: "Faculty of Chemical Engineering",
      short_name: "Chemical",
    });
    expect(
      await screen.findByText(/Added faculty Faculty of Chemical Engineering \(CHEMICAL\)/i)
    ).toBeInTheDocument();
  });

  it("GenerateVersionsPage prominently displays all INFEASIBLE blocker diagnostic lines", async () => {
    const diagnostics = [
      "Room type 'High Voltage Lab' needs 24 periods, only 12 free — held by Faculty of Electrical Engineering (18 periods), Faculty of Mechanical Engineering (10 periods).",
      "Shared lecturer 'Dr. Sample Gamma' needs 14 periods, only 8 free — held by Faculty of Chemical Engineering (12 periods).",
    ];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes("/timetable/terms") && !url.includes("/settings") && !url.includes("/versions") && !url.includes("/generate")) {
        return new Response(
          JSON.stringify([
            {
              id: 12,
              name: "2019 EC Sem I",
              academic_year: "2019 EC",
              semester: "Semester I",
              working_days: [1, 2, 3, 4, 5, 6],
              faculty_id: 5,
              faculty_code: "MECHANICAL",
              faculty_name: "Faculty of Mechanical Engineering",
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms/12/settings")) {
        return new Response(
          JSON.stringify({
            term_id: 12,
            settings: { solver_time_limit_seconds: 30 },
            defaults: { solver_time_limit_seconds: 30 },
          }),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/12/versions")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/12/generate") && init?.method === "POST") {
        return new Response(JSON.stringify({ job_id: 404, status: "queued", seed: 7 }), { status: 202 });
      }
      if (url.endsWith("/timetable/jobs/404")) {
        return new Response(
          JSON.stringify({
            job_id: 404,
            term_id: 12,
            schedule_type: "class",
            status: "failed",
            seed: 7,
            version_id: null,
            error_message: "Solver status: INFEASIBLE — no valid timetable satisfies all hard rules.",
            diagnostics,
            started_at: null,
            finished_at: null,
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    wrap(<GenerateVersionsPage pollIntervalMs={50} />);

    const genBtn = await screen.findByRole("button", { name: /^Generate$/i });
    await user.click(genBtn);

    const diagBox = await screen.findByTestId("job-diagnostics-list");
    expect(diagBox).toHaveAttribute("role", "alert");
    expect(within(diagBox).getByText(/Blocking issues \/ solver diagnostics \(2\)/i)).toBeInTheDocument();
    expect(within(diagBox).getByText(/High Voltage Lab/)).toBeInTheDocument();
    expect(within(diagBox).getByText(/Faculty of Electrical Engineering/)).toBeInTheDocument();
    expect(within(diagBox).getByText(/Dr\. Sample Gamma/)).toBeInTheDocument();
    expect(within(diagBox).getByText(/Faculty of Chemical Engineering/)).toBeInTheDocument();
  });

  it("VersionViewerPage Move period dropdown strictly uses API grid blocks without leaking Computing P1..P10 or 3:50-4:30", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/77/resources")) {
        return new Response(
          JSON.stringify({
            version_id: 77,
            term_id: 12,
            sections: [
              {
                key: "EE-Y1-S1",
                code: "EE-Y1-S1",
                display_name: "EE Y1 S1",
                department: "EE",
                program: "BSc EE",
                year: 1,
                home_rooms: ["EE-101"],
                reserved_slots: [],
              },
            ],
            teachers: [],
            rooms: [
              {
                key: "EE-101",
                code: "EE-101",
                display_name: "Power Lab",
                building: "Block E",
                room_type: "high_voltage_lab",
                room_types: ["high_voltage_lab"],
                capacity: 40,
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/versions/77/grid")) {
        return new Response(
          JSON.stringify({
            version_id: 77,
            term_id: 12,
            term_name: "EE Term",
            version_number: 1,
            status: "draft",
            manually_edited: false,
            kind: "section",
            key: "EE-Y1-S1",
            label: "EE Y1 S1",
            days: ["Monday", "Tuesday", "Wednesday", "Thursday"],
            day_numbers: [1, 2, 3, 4],
            rows: [
              [
                { type: "time", code: "M1", label: "2:00-2:55" },
                {
                  type: "session",
                  day: 1,
                  start_block: "M1",
                  rowspan: 1,
                  colspan: 1,
                  entries: [
                    {
                      session_code: "EE101-LEC",
                      occurrence: 0,
                      day: 1,
                      day_name: "Monday",
                      start: 480,
                      end: 535,
                      start_block: "M1",
                      end_block: "M1",
                      start_label: "2:00-2:55",
                      end_label: "2:00-2:55",
                      rowspan: 1,
                      course_code: "EE101",
                      course_name: "Circuit Analysis",
                      session_type: "Lec",
                      group: null,
                      teachers: [],
                      sections: ["EE Y1 S1"],
                      section_codes: ["EE-Y1-S1"],
                      room: "EE-101",
                      room_display: "Power Lab",
                      lines: ["Circuit Analysis", "Lec"],
                      manually_edited: false,
                    },
                  ],
                },
                { type: "empty", day: 2, start_block: "M1" },
                { type: "empty", day: 3, start_block: "M1" },
                { type: "empty", day: 4, start_block: "M1" },
              ],
              [
                { type: "time", code: "M2", label: "3:00-3:55" },
                { type: "empty", day: 1, start_block: "M2" },
                { type: "empty", day: 2, start_block: "M2" },
                { type: "empty", day: 3, start_block: "M2" },
                { type: "empty", day: 4, start_block: "M2" },
              ],
              [
                { type: "time", code: "M3", label: "4:00-4:55" },
                { type: "empty", day: 1, start_block: "M3" },
                { type: "empty", day: 2, start_block: "M3" },
                { type: "empty", day: 3, start_block: "M3" },
                { type: "empty", day: 4, start_block: "M3" },
              ],
            ],
            cells: [],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/versions/77")) {
        return new Response(
          JSON.stringify({
            id: 77,
            term_id: 12,
            schedule_type: "class",
            version_number: 1,
            status: "draft",
            seed: 1,
            solver_status: "OPTIMAL",
            objective_value: 0,
            manually_edited: false,
            published_at: null,
            metrics: {},
            placements: [
              {
                session_code: "EE101-LEC",
                occurrence: 0,
                day: 1,
                start: 480,
                end: 535,
                room_code: "EE-101",
                course_name: "Circuit Analysis",
                session_type: "Lec",
              },
            ],
            violations: [],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    wrap(
      <Routes>
        <Route path="/staff/timetable/versions/:versionId" element={<VersionViewerPage />} />
      </Routes>,
      ["/staff/timetable/versions/77"]
    );

    await screen.findByText("Circuit Analysis");
    const periodSelect = screen.getByLabelText(/target start period/i) as HTMLSelectElement;
    const optionTexts = Array.from(periodSelect.options).map((o) => o.textContent);
    expect(optionTexts).toEqual([
      "M1 (2:00-2:55)",
      "M2 (3:00-3:55)",
      "M3 (4:00-4:55)",
    ]);
    expect(periodSelect.innerHTML).not.toContain("3:50-4:30");
    expect(periodSelect.innerHTML).not.toContain("P1");
    expect(periodSelect.innerHTML).not.toContain("P10");
  });
});
