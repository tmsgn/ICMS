import React from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { VersionViewerPage } from "../pages/VersionViewerPage";
import { setToken } from "../api/client";

function renderViewer(versionId = "42") {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/staff/timetable/versions/${versionId}`]}>
        <Routes>
          <Route path="/staff/timetable/versions/:versionId" element={<VersionViewerPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

const CLEAN_VERSION = {
  id: 42,
  term_id: 1,
  schedule_type: "class",
  version_number: 1,
  status: "draft",
  seed: 101,
  solver_status: "OPTIMAL",
  objective_value: 10,
  manually_edited: false,
  published_at: null,
  metrics: {
    total_gaps: 0,
    group_days_over_8_periods: 0,
    sections_using_more_than_one_room: 0,
  },
  placements: [
    {
      session_code: "CS-3A-LEC1",
      occurrence: 0,
      day: 1,
      start: 480,
      end: 600,
      room_code: "R101",
      course_name: "Database Systems",
      session_type: "Lec",
      group: null,
      sections: ["CS Year 3 A"],
      day_name: "Monday",
      time_label: "2:00-3:45 EC",
      room_display: "Hall 101",
      display_label: "Database Systems (Lec · CS Year 3 A · Monday, 2:00-3:45 EC · Hall 101)",
    },
    {
      session_code: "CS-3A-LEC2",
      occurrence: 0,
      day: 2,
      start: 600,
      end: 720,
      room_code: "R101",
      course_name: "Operating Systems",
      session_type: "Lec",
      group: null,
      sections: ["CS Year 3 A"],
      day_name: "Tuesday",
      time_label: "3:50-5:25 EC",
      room_display: "Hall 101",
      display_label: "Operating Systems (Lec · CS Year 3 A · Tuesday, 3:50-5:25 EC · Hall 101)",
    },
  ],
  violations: [],
};

const SAMPLE_RESOURCES = {
  version_id: 42,
  term_id: 1,
  sections: [
    { key: "CS-3A", code: "CS-3A", display_name: "CS Year 3 A", department: "CS", program: "BSc CS", year: 3 },
  ],
  teachers: [{ key: "Dr. Abebe", name: "Dr. Abebe", title: "Dr." }],
  rooms: [{ key: "R101", code: "R101", display_name: "Hall 101", building: "Main", room_type: "lecture_hall", capacity: 80 }],
};

const SAMPLE_GRID = {
  version_id: 42,
  term_id: 1,
  term_name: "2019 EC Semester I",
  version_number: 1,
  status: "draft",
  manually_edited: false,
  kind: "section",
  key: "CS-3A",
  label: "CS Year 3 A",
  days: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
  rows: [
    [
      { type: "time", code: "P1", label: "2:00-2:50" },
      {
        type: "session",
        rowspan: 2,
        colspan: 1,
        lines: ["Database Systems", "Lec", "Dr. Abebe", "R101"],
        entries: [
          {
            session_code: "CS-3A-LEC1",
            occurrence: 0,
            day: 1,
            day_name: "Monday",
            start: 480,
            end: 600,
            start_block: "P1",
            end_block: "P2",
            start_label: "2:00-2:50",
            end_label: "2:55-3:45",
            rowspan: 2,
            course_code: "CS301",
            course_name: "Database Systems",
            session_type: "Lec",
            group: null,
            teachers: ["Dr. Abebe"],
            sections: ["CS Year 3 A"],
            section_codes: ["CS-3A"],
            room: "R101",
            room_display: "Hall 101",
            lines: ["Database Systems", "Lec", "Dr. Abebe", "R101"],
            manually_edited: false,
          },
        ],
      },
      { type: "empty" },
      { type: "empty" },
      { type: "empty" },
      { type: "empty" },
    ],
    [
      { type: "time", code: "P3", label: "3:50-4:30" },
      { type: "empty" },
      { type: "empty" },
      { type: "empty" },
      { type: "empty" },
      { type: "empty" },
    ],
    [{ type: "lunch", colspan: 6, label: "Lunch break", time: "6:30-7:30" }],
    [
      { type: "time", code: "P6", label: "7:35-8:25" },
      { type: "empty" },
      { type: "empty" },
      { type: "empty" },
      { type: "empty" },
      { type: "empty" },
    ],
  ],
  cells: [],
};

describe("W4: Timetable Viewer, Violation Panel, and Manual Adjust", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    setToken("officer-token");
    vi.restoreAllMocks();
  });

  it("renders violation panel and disables Publish and Export with explicit reason when violations exist", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/42/resources")) {
        return new Response(JSON.stringify(SAMPLE_RESOURCES), { status: 200 });
      }
      if (url.includes("/timetable/versions/42/grid")) {
        return new Response(JSON.stringify(SAMPLE_GRID), { status: 200 });
      }
      return new Response(
        JSON.stringify({
          ...CLEAN_VERSION,
          violations: [
            { kind: "teacher_clash", message: "Dr. Abebe double-booked on Monday P1." },
            { kind: "lunch_overlap", message: "CS-3A-LEC1 overlaps lunch break." },
          ],
        }),
        { status: 200 }
      );
    });

    renderViewer("42");

    const panel = await screen.findByTestId("violation-panel");
    expect(panel).toHaveTextContent("Instructor double-booked");
    expect(panel).toHaveTextContent("teacher_clash");
    expect(panel).toHaveTextContent("Dr. Abebe double-booked on Monday P1.");
    expect(panel).toHaveTextContent("Overlaps lunch break");

    expect(screen.getByRole("button", { name: /^publish$/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /export pdf/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /export excel/i })).toBeDisabled();
    expect(screen.getByTestId("disabled-actions-reason")).toHaveTextContent(
      /Publish and Export are disabled while 2 violation\(s\) exist/i
    );
  });

  it("renders officer BDU grid with course names, teacher names, 3:50-4:30 label, and enables Publish/Export", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/42/resources")) {
        return new Response(JSON.stringify(SAMPLE_RESOURCES), { status: 200 });
      }
      if (url.includes("/timetable/versions/42/grid")) {
        return new Response(JSON.stringify(SAMPLE_GRID), { status: 200 });
      }
      return new Response(JSON.stringify(CLEAN_VERSION), { status: 200 });
    });

    renderViewer("42");

    expect(await screen.findByText("Database Systems")).toBeInTheDocument();
    expect(screen.getByText("Dr. Abebe")).toBeInTheDocument();
    expect(screen.getByText("3:50-4:30")).toBeInTheDocument();
    expect(screen.getByText(/6:30-7:30 — Lunch break/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^publish$/i })).toBeEnabled();
    expect(screen.getByRole("button", { name: /export pdf/i })).toBeEnabled();
    expect(screen.getByRole("button", { name: /export excel/i })).toBeEnabled();
  });

  it("shows violated rule kind on rejected manual move and keeps stored grid unchanged", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/42/resources")) {
        return new Response(JSON.stringify(SAMPLE_RESOURCES), { status: 200 });
      }
      if (url.includes("/timetable/versions/42/grid")) {
        return new Response(JSON.stringify(SAMPLE_GRID), { status: 200 });
      }
      if (url.endsWith("/timetable/versions/42")) {
        return new Response(JSON.stringify(CLEAN_VERSION), { status: 200 });
      }
      if (url.endsWith("/timetable/versions/42/move") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            detail: {
              message: "Manual move rejected due to constraint violations; stored timetable unchanged.",
              violation_kinds: ["room_clash"],
              violations: [{ kind: "room_clash", message: "Room R101 is occupied on Tuesday P3." }],
            },
          }),
          { status: 422 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderViewer("42");

    await screen.findByText("Database Systems");
    await user.selectOptions(screen.getByLabelText(/target day/i), "2");
    await user.selectOptions(screen.getByLabelText(/target start period/i), "P3");
    await user.click(screen.getByRole("button", { name: /apply move/i }));

    const errBanner = await screen.findByTestId("adjust-error-banner");
    expect(errBanner).toHaveTextContent("Room double-booked");
    expect(errBanner).toHaveTextContent("room_clash");
    expect(errBanner).toHaveTextContent("stored timetable unchanged");
    // Session Placement dropdown shows human-readable course name, not raw session_code
    expect(screen.getByLabelText(/session placement/i)).not.toHaveTextContent("CS-3A-LEC1");
    expect(screen.getByLabelText(/session placement/i)).toHaveTextContent("Database Systems");
  });

  it("applies a valid manual move and refreshes the grid", async () => {
    let moved = false;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/42/resources")) {
        return new Response(JSON.stringify(SAMPLE_RESOURCES), { status: 200 });
      }
      if (url.includes("/timetable/versions/42/grid")) {
        return new Response(JSON.stringify({ ...SAMPLE_GRID, manually_edited: moved }), {
          status: 200,
        });
      }
      if (url.endsWith("/timetable/versions/42")) {
        const placements = moved
          ? [
              { session_code: "CS-3A-LEC1", occurrence: 0, day: 3, start: 840, end: 960, room_code: "R101" },
              { session_code: "CS-3A-LEC2", occurrence: 0, day: 2, start: 600, end: 720, room_code: "R101" },
            ]
          : CLEAN_VERSION.placements;
        return new Response(
          JSON.stringify({ ...CLEAN_VERSION, manually_edited: moved, placements }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/versions/42/move") && init?.method === "POST") {
        moved = true;
        return new Response(
          JSON.stringify({
            ok: true,
            version_id: 42,
            display_message:
              "Moved Database Systems (Lec, CS Year 3 A) to Wednesday, 7:35-9:20 EC in Hall 101 (0 violations).",
            violation_kinds: [],
            violations: [],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderViewer("42");

    await screen.findByText("Database Systems");
    await user.selectOptions(screen.getByLabelText(/target day/i), "3");
    await user.selectOptions(screen.getByLabelText(/target start period/i), "P6");
    await user.click(screen.getByRole("button", { name: /apply move/i }));

    expect(
      await screen.findByText(/Moved Database Systems \(Lec, CS Year 3 A\) to Wednesday, 7:35-9:20 EC/i)
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText("Manually edited")).toBeInTheDocument();
    });
  });

  it("opens Export PDF scope picker dialog, defaults to full, and downloads selected scope", async () => {
    const requestedUrls: string[] = [];
    const origCreateObjectURL = URL.createObjectURL;
    const origRevokeObjectURL = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => "blob:mock-pdf");
    URL.revokeObjectURL = vi.fn();
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    try {
      vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
        const url = String(input);
        requestedUrls.push(url);
        if (url.endsWith("/timetable/versions/42/resources")) {
          return new Response(JSON.stringify(SAMPLE_RESOURCES), { status: 200 });
        }
        if (url.includes("/timetable/versions/42/grid")) {
          return new Response(JSON.stringify(SAMPLE_GRID), { status: 200 });
        }
        if (url.includes("/timetable/versions/42/export/pdf")) {
          return new Response("%PDF-1.4", {
            status: 200,
            headers: { "Content-Type": "application/pdf" },
          });
        }
        return new Response(JSON.stringify(CLEAN_VERSION), { status: 200 });
      });

      const user = userEvent.setup();
      renderViewer("42");

      await screen.findByText("Database Systems");
      await user.click(screen.getByRole("button", { name: /export pdf/i }));

      const modal = await screen.findByTestId("export-pdf-modal");
      expect(modal).toHaveTextContent(/DRAFT stamp on every page/i);
      expect(screen.getByRole("radio", { name: /full timetable/i })).toBeChecked();

      await user.click(screen.getByRole("radio", { name: /sections only/i }));
      await user.click(screen.getByRole("button", { name: /download pdf/i }));

      await waitFor(() => {
        expect(screen.getByText(/PDF export downloaded/i)).toBeInTheDocument();
      });
      expect(
        requestedUrls.some((u) => u.endsWith("/timetable/versions/42/export/pdf?scope=sections"))
      ).toBe(true);
      expect(screen.queryByTestId("export-pdf-modal")).not.toBeInTheDocument();
    } finally {
      URL.createObjectURL = origCreateObjectURL;
      URL.revokeObjectURL = origRevokeObjectURL;
      clickSpy.mockRestore();
    }
  });
});
