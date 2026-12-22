import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthProvider } from "../auth/AuthContext";
import { setToken } from "../api/client";
import { ExamSchedulePage } from "../pages/ExamSchedulePage";
import { TermsImportsPage } from "../pages/TermsImportsPage";
import { TimetableSettingsPage } from "../pages/TimetableSettingsPage";
import { parseUtcIso } from "../utils/datetime";
import { formatSolverQuality } from "../utils/solverQuality";

function wrap(ui: React.ReactElement, initialEntry = "/") {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <AuthProvider>{ui}</AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("Part A: Exam validator polish, flat-sheet hint & local UTC timestamps", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    setToken("officer-token");
    vi.restoreAllMocks();
  });

  it("interprets naive ISO timestamps from SQLite as UTC", () => {
    const naive = parseUtcIso("2026-12-22T08:00:00");
    const explicit = parseUtcIso("2026-12-22T08:00:00Z");
    const offset = parseUtcIso("2026-12-22T08:00:00+00:00");
    expect(naive).not.toBeNull();
    expect(naive!.getTime()).toBe(explicit!.getTime());
    expect(naive!.getTime()).toBe(offset!.getTime());
    expect(parseUtcIso(null)).toBeNull();
  });

  it("shows a link to Exam Schedule > Validate BDU Sheet when a flat exam sheet is uploaded on Terms & Imports", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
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
      if (url.includes("/timetable/terms/1/import/batches")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/1/import/preview") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            batch_id: 99,
            term_id: 1,
            status: "preview",
            ok: false,
            counts: { errors: 1, warnings: 0, sections: 0, courses: 0, teachers: 0, rooms: 0, offerings: 0 },
            errors: [{ sheet: "Workbook", row: 0, column: "", message: "Missing class sheets." }],
            warnings: [],
            looks_like_exam_sheet: true,
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    const user = userEvent.setup();
    wrap(<TermsImportsPage />, "/staff/timetable/terms");
    const fileInput = await screen.findByLabelText(/Timetable Excel Workbook/i);
    await user.upload(
      fileInput,
      new File(["dummy"], "mid_exam.xlsx", {
        type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      })
    );
    await user.click(screen.getByRole("button", { name: /Upload & Preview/i }));

    const hint = await screen.findByTestId("exam-sheet-hint");
    const link = hint.querySelector("a");
    expect(link).not.toBeNull();
    expect(link!.getAttribute("href")).toBe("/staff/timetable/exams?tab=validate");
    expect(hint).toHaveTextContent(/Validate BDU Sheet/i);
  });

  it("opens Validate tab via ?tab=validate, sends duration_minutes=90 override, and displays validator polish details", async () => {
    const validateUrls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(JSON.stringify({ id: 1, username: "tt", role: "timetable_officer" }), {
          status: 200,
        });
      }
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([{ id: 2, name: "2019 Sem I", academic_year: "2019", semester: "I", working_days: [1, 2, 3, 4, 5] }]),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/2/exams/validate-sheet") && init?.method === "POST") {
        validateUrls.push(url);
        return new Response(
          JSON.stringify({
            term_id: 2,
            filename: "bdu_exam.xlsx",
            ok: false,
            rows_parsed: 10,
            schedule_year: 2019,
            exam_duration_minutes: 90,
            counts: {
              rows_parsed: 10,
              violations: 1,
              errors: 1,
              warnings: 2,
              unchecked_rows: 1,
              suggested_sections: 1,
              suggested_rooms: 1,
            },
            violations: [
              {
                kind: "room_clash",
                rule_label: "Room double-booked",
                message: "Room NDD-5 is double-booked on 7/3/2019 at 2:30: row 2, IT 2nd year A, IT201; row 3, CS 4th year A, CoSc4051.",
                rows: [2, 3],
              },
            ],
            issues: [
              {
                severity: "error",
                row: 7,
                column: "Date",
                kind: "wrong_schedule_year",
                rule_label: "Wrong schedule year",
                message: "Row 7: Date '12/3/2020' has year 2020, which does not match the schedule's year (2019). Not checked for clashes.",
              },
              {
                severity: "warning",
                row: 9,
                column: "Date",
                kind: "off_month_date",
                rule_label: "Off month date",
                message: "Row 9: Unusual month — date '10/7/2019' is in Megabit (month 7), while most of the sheet is in Hidar (month 3).",
              },
              {
                severity: "warning",
                row: 2,
                rows: [2, 3, 4, 5],
                count: 4,
                column: "Date",
                kind: "excel_swapped_date",
                rule_label: "Excel date format",
                message: "4 row(s) stored Date as an Excel datetime instead of text (month and day were unswapped for clash checks). Save dates as text.",
              },
            ],
            unchecked_rows: [
              {
                row: 7,
                section: "IT 2nd year A",
                course_code: "IT207",
                course_title: "Cloud",
                raw_date: "12/3/2020",
                reason: "Year 2020 does not match schedule year 2019",
              },
            ],
            excel_datetime_rows: [2, 3, 4, 5],
            room_capacity_checked: false,
            room_capacity_note: "Room capacity was not checked because one or more sections or rooms in this sheet are not registered in this term.",
            suggested_sections: [{ code: "IT-Y2-A", label: "IT 2nd year A", department: "IT", year: 2, section: "A", first_row: 2 }],
            suggested_rooms: [{ code: "EXT-1", normalized_code: "EXT-1", first_row: 4 }],
            draft_version_id: null,
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    const user = userEvent.setup();
    wrap(<ExamSchedulePage pollIntervalMs={30} />, "/staff/timetable/exams?tab=validate");

    // Validate tab auto-activated from query param
    const panel = await screen.findByTestId("exam-validate-sheet-panel");
    const fileInput = panel.querySelector("#bdu-sheet-file") as HTMLInputElement;
    await user.upload(
      fileInput,
      new File(["dummy"], "bdu_exam.xlsx", {
        type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      })
    );
    await user.selectOptions(screen.getByLabelText(/Exam Duration for Overlap Check/i), "90");
    await user.click(screen.getByRole("button", { name: /Validate BDU Sheet/i }));

    // 1. Duration note above clash list with link to Solver Settings + query param verified
    const durNote = await screen.findByTestId("bdu-duration-note");
    expect(validateUrls[0]).toContain("duration_minutes=90");
    expect(durNote).toHaveTextContent(/90 minutes/i);
    expect(durNote.querySelector("a")?.getAttribute("href")).toBe("/staff/timetable/settings");

    // 2. Unchecked rows listed clearly
    const unchecked = screen.getByTestId("bdu-unchecked-rows");
    expect(unchecked).toHaveTextContent(/Not checked for clashes/i);
    expect(unchecked).toHaveTextContent(/IT207/);

    // 3. Collapsed Excel datetime warning with expandable row numbers & errors first
    const formatSection = screen.getByTestId("bdu-format-issues");
    expect(formatSection).toHaveTextContent(/4 row\(s\) stored Date as an Excel datetime/i);
    expect(formatSection).toHaveTextContent(/Show affected rows \(4\)/i);
    const bodyRows = formatSection.querySelectorAll("tbody tr");
    expect(bodyRows[0]).toHaveTextContent(/error/i);
    expect(bodyRows[2]).toHaveTextContent(/4 rows/i);

    // 4. Capacity not checked notice with human section labels
    const unmatched = screen.getByTestId("bdu-unmatched-notice");
    expect(unmatched).toHaveTextContent(/Room capacity was not checked/i);
    expect(unmatched).toHaveTextContent(/IT 2nd year A/);
  });

  it("displays 'Optimal (spacing, then rooms)' with tooltip for STAGE_OPTIMAL and omits allow_shared_room setting", async () => {
    const qStage = formatSolverQuality("STAGE_OPTIMAL");
    expect(qStage.label).toBe("Optimal (spacing, then rooms)");
    expect(qStage.tooltip).toMatch(/two stages/i);
    const qOpt = formatSolverQuality("OPTIMAL");
    expect(qOpt.label).toBe("Optimal");
    expect(qOpt.tooltip).toMatch(/globally optimal/i);
    expect(formatSolverQuality("UNKNOWN").label).toBe("Timed out");

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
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
      if (url.endsWith("/timetable/terms/1/settings")) {
        const defaults = {
          solver_time_limit_seconds: 120,
          w_gap: 10,
          w_day_length: 1,
          w_home_room: 120,
          w_extra_room: 80,
          w_room_switch: 60,
          w_afternoon: 20,
          w_start: 8,
          band_mode: false,
          one_lab_per_half_day: true,
          random_seed: null,
          exam_duration_minutes: 180,
          w_exam_room_stability: 30,
          min_rest_days: 0,
          min_rest_days_hard: false,
          seating_ratio: 1.0,
          use_ethiopian_clock: true,
        };
        return new Response(
          JSON.stringify({ term_id: 1, settings: defaults, defaults }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    wrap(<TimetableSettingsPage />, "/staff/timetable/settings");
    expect(await screen.findByLabelText(/Default exam duration/i)).toBeInTheDocument();
    expect(screen.queryByText(/share one hall at once/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/allow_shared_room/i)).not.toBeInTheDocument();
  });
});
