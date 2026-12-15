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
    rooms_per_section: [
      {
        section: "CS-3A",
        display_name: "CS Year 3 A",
        rooms: ["R101"],
        distinct_rooms: 1,
        home_room: "R101",
        uses_home_room: true,
      },
    ],
  },
  placements: [
    { session_code: "CS-3A-LEC1", occurrence: 0, day: 1, start: 480, end: 600, room_code: "R101" },
    { session_code: "CS-3A-LEC2", occurrence: 0, day: 2, start: 600, end: 720, room_code: "R101" },
  ],
  violations: [],
};

describe("W4: Timetable Viewer, Violation Panel, and Manual Adjust", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    setToken("officer-token");
    vi.restoreAllMocks();
  });

  it("renders violation panel and disables Publish and Export with explicit reason when violations exist", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          ...CLEAN_VERSION,
          violations: [
            { kind: "teacher_clash", message: "Dr. Abebe double-booked on Monday P1." },
            { kind: "lunch_overlap", message: "CS-3A-LEC1 overlaps lunch break." },
          ],
        }),
        { status: 200 }
      )
    );

    renderViewer("42");

    const panel = await screen.findByTestId("violation-panel");
    expect(panel).toHaveTextContent("teacher_clash");
    expect(panel).toHaveTextContent("Dr. Abebe double-booked on Monday P1.");
    expect(panel).toHaveTextContent("lunch_overlap");

    expect(screen.getByRole("button", { name: /^publish$/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /export pdf/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /export excel/i })).toBeDisabled();
    expect(screen.getByTestId("disabled-actions-reason")).toHaveTextContent(
      /Publish and Export are disabled while 2 violation\(s\) exist/i
    );
  });

  it("renders BDU grid with exact 3:50-4:30 label and enables Publish/Export when 0 violations", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(CLEAN_VERSION), { status: 200 })
    );

    renderViewer("42");

    expect(await screen.findByText("3:50-4:30")).toBeInTheDocument();
    expect(screen.getByText("Lunch Break")).toBeInTheDocument();
    expect(screen.getByText("CS-3A-LEC1")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^publish$/i })).toBeEnabled();
    expect(screen.getByRole("button", { name: /export pdf/i })).toBeEnabled();
    expect(screen.getByRole("button", { name: /export excel/i })).toBeEnabled();
  });

  it("shows violated rule kind on rejected manual move and keeps stored grid unchanged", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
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

    await screen.findByText("CS-3A-LEC1");
    await user.selectOptions(screen.getByLabelText(/target day/i), "2");
    await user.selectOptions(screen.getByLabelText(/target start period/i), "P3");
    await user.click(screen.getByRole("button", { name: /apply move/i }));

    const errBanner = await screen.findByTestId("adjust-error-banner");
    expect(errBanner).toHaveTextContent("room_clash");
    expect(errBanner).toHaveTextContent("stored timetable unchanged");
    // Original session remains in grid
    expect(screen.getByText("CS-3A-LEC1")).toBeInTheDocument();
  });

  it("applies a valid manual move and refreshes the grid", async () => {
    let moved = false;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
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
          JSON.stringify({ ok: true, version_id: 42, violation_kinds: [], violations: [] }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderViewer("42");

    await screen.findByText("CS-3A-LEC1");
    await user.selectOptions(screen.getByLabelText(/target day/i), "3");
    await user.selectOptions(screen.getByLabelText(/target start period/i), "P6");
    await user.click(screen.getByRole("button", { name: /apply move/i }));

    expect(await screen.findByText(/Moved CS-3A-LEC1 to Day 3 P6 in R101/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText("Manually edited")).toBeInTheDocument();
    });
  });
});
