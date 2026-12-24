import React from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { GenerateVersionsPage } from "../pages/GenerateVersionsPage";
import { setToken } from "../api/client";

function renderPage() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <GenerateVersionsPage pollIntervalMs={30} />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("W3: Generate & Versions", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    setToken("officer-token");
    vi.restoreAllMocks();
  });

  it("polls job status from queued -> running -> done and refreshes versions", async () => {
    let pollCount = 0;
    const statuses = ["queued", "running", "done"] as const;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([{ id: 1, name: "2019 Sem I", academic_year: "2019", semester: "I", working_days: [1, 2, 3, 4, 5] }]),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/1/versions")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/1/generate") && init?.method === "POST") {
        return new Response(JSON.stringify({ job_id: 99, status: "queued", seed: 12345 }), { status: 202 });
      }
      if (url.endsWith("/timetable/jobs/99")) {
        const st = statuses[Math.min(pollCount, statuses.length - 1)];
        pollCount += 1;
        return new Response(
          JSON.stringify({
            job_id: 99,
            term_id: 1,
            schedule_type: "class",
            status: st,
            seed: 12345,
            version_id: st === "done" ? 10 : null,
            diagnostics: [],
            error_message: null,
            started_at: null,
            finished_at: null,
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderPage();

    const genBtn = await screen.findByRole("button", { name: /^generate$/i });
    await user.click(genBtn);

    expect(await screen.findByText("Job #99")).toBeInTheDocument();
    expect(await screen.findByText("done")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open Version #10/i })).toHaveAttribute(
      "href",
      "/staff/timetable/versions/10"
    );
  });

  it("guards against rapid double-click on Generate so only one job request is sent", async () => {
    let generateCalls = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([{ id: 1, name: "2019 Sem I", academic_year: "2019", semester: "I", working_days: [1, 2, 3, 4, 5] }]),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/1/versions")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/1/generate") && init?.method === "POST") {
        generateCalls += 1;
        return new Response(JSON.stringify({ job_id: 120, status: "running", seed: 42 }), { status: 202 });
      }
      if (url.endsWith("/timetable/jobs/120")) {
        return new Response(
          JSON.stringify({
            job_id: 120,
            term_id: 1,
            schedule_type: "class",
            status: "running",
            seed: 42,
            version_id: null,
            diagnostics: [],
            error_message: null,
            started_at: null,
            finished_at: null,
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    renderPage();
    const genBtn = await screen.findByRole("button", { name: /^generate$/i });
    await waitFor(() => {
      expect(genBtn).toBeEnabled();
    });
    // Two synchronous native clicks before React re-renders disabled state
    genBtn.click();
    genBtn.click();

    expect(await screen.findByText("Job #120")).toBeInTheDocument();
    expect(generateCalls).toBe(1);
  });

  it("cancels a running job and shows cancelled status", async () => {
    let cancelled = false;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([{ id: 1, name: "2019 Sem I", academic_year: "2019", semester: "I", working_days: [1, 2, 3, 4, 5] }]),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/1/versions")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/1/generate") && init?.method === "POST") {
        return new Response(JSON.stringify({ job_id: 101, status: "running", seed: 77 }), { status: 202 });
      }
      if (url.endsWith("/timetable/jobs/101/cancel") && init?.method === "POST") {
        cancelled = true;
        return new Response(JSON.stringify({ job_id: 101, status: "cancelled" }), { status: 200 });
      }
      if (url.endsWith("/timetable/jobs/101")) {
        return new Response(
          JSON.stringify({
            job_id: 101,
            term_id: 1,
            schedule_type: "class",
            status: cancelled ? "cancelled" : "running",
            seed: 77,
            version_id: null,
            diagnostics: [],
            error_message: null,
            started_at: null,
            finished_at: null,
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: /^generate$/i }));
    const cancelBtn = await screen.findByRole("button", { name: /cancel job/i });
    await user.click(cancelBtn);

    await waitFor(() => {
      expect(screen.getByText("cancelled")).toBeInTheDocument();
    });
  });

  it("renders version list with violations/metrics and compares two versions", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([{ id: 1, name: "2019 Sem I", academic_year: "2019", semester: "I", working_days: [1, 2, 3, 4, 5] }]),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/1/versions")) {
        return new Response(
          JSON.stringify([
            {
              id: 11,
              term_id: 1,
              schedule_type: "class",
              version_number: 2,
              status: "published",
              seed: 202,
              solver_status: "OPTIMAL",
              objective_value: 15,
              manually_edited: false,
              published_at: "2026-12-15T10:00:00Z",
              violations_count: 0,
              metrics: { total_gaps: 2, group_days_over_8_periods: 0, sections_using_more_than_one_room: 0 },
            },
            {
              id: 10,
              term_id: 1,
              schedule_type: "class",
              version_number: 1,
              status: "draft",
              seed: 101,
              solver_status: "FEASIBLE",
              objective_value: 40,
              manually_edited: false,
              published_at: null,
              violations_count: 1,
              metrics: { total_gaps: 5, group_days_over_8_periods: 2, sections_using_more_than_one_room: 1 },
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/versions/11")) {
        return new Response(
          JSON.stringify({
            id: 11,
            term_id: 1,
            schedule_type: "class",
            version_number: 2,
            status: "published",
            seed: 202,
            solver_status: "OPTIMAL",
            objective_value: 15,
            manually_edited: false,
            published_at: "2026-12-15T10:00:00Z",
            metrics: {
              total_gaps: 2,
              group_days_over_8_periods: 0,
              sections_using_more_than_one_room: 0,
              rooms_per_section: [
                { section: "CS-3A", display_name: "CS Year 3 A", rooms: ["R101"], distinct_rooms: 1, home_room: "R101", uses_home_room: true },
              ],
            },
            placements: [
              { session_code: "S1", occurrence: 0, day: 1, start: 0, end: 2, room_code: "R101" },
              { session_code: "S2", occurrence: 0, day: 2, start: 0, end: 2, room_code: "R101" },
            ],
            violations: [],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/versions/10")) {
        return new Response(
          JSON.stringify({
            id: 10,
            term_id: 1,
            schedule_type: "class",
            version_number: 1,
            status: "draft",
            seed: 101,
            solver_status: "FEASIBLE",
            objective_value: 40,
            manually_edited: false,
            published_at: null,
            metrics: {
              total_gaps: 5,
              group_days_over_8_periods: 2,
              sections_using_more_than_one_room: 1,
              rooms_per_section: [
                { section: "CS-3A", display_name: "CS Year 3 A", rooms: ["R101", "R102"], distinct_rooms: 2, home_room: "R101", uses_home_room: false },
              ],
            },
            placements: [
              { session_code: "S1", occurrence: 0, day: 1, start: 0, end: 2, room_code: "R101" },
              { session_code: "S2", occurrence: 0, day: 3, start: 2, end: 4, room_code: "R102" },
            ],
            violations: [{ kind: "teacher_clash", message: "Teacher overlap" }],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    renderPage();

    expect(await screen.findByText("v2")).toBeInTheDocument();
    expect(screen.getByText("v1")).toBeInTheDocument();
    expect(await screen.findByText("0 violations")).toBeInTheDocument();
    expect(await screen.findByText("1 violation")).toBeInTheDocument();

    // Comparison panel should render automatically for 2 versions (1 of 2 changed = 50%)
    const cmp = await screen.findByTestId("version-comparison-panel");
    expect(cmp).toHaveTextContent("1 / 2 (50%)");
    expect(cmp).toHaveTextContent("CS Year 3 A");
    expect(cmp).toHaveTextContent("R101, R102 (2)");
  });
});
