import React from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthProvider } from "../auth/AuthContext";
import { ProtectedRoute } from "../components/ProtectedRoute";
import { ForbiddenPage } from "../pages/ErrorPages";
import { GenerateVersionsPage } from "../pages/GenerateVersionsPage";
import { TimetableSettingsPage } from "../pages/TimetableSettingsPage";
import { setToken } from "../api/client";

const DEFAULT_SETTINGS = {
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
  random_seed: null as number | null,
};

function renderWithAuth(path: string, element: React.ReactElement) {
  setToken("tok-test");
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider>
          <Routes>
            <Route path="/403" element={<ForbiddenPage />} />
            <Route path={path} element={element} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("W7: Solver Settings & Generation Completeness", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  it("loads settings, validates ranges inline, resets to defaults, and saves via PATCH", async () => {
    let savedSettings = { ...DEFAULT_SETTINGS, w_home_room: 140, band_mode: true };
    const patchCalls: Array<Record<string, unknown>> = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({ id: 1, username: "officer", role: "timetable_officer" }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([
            { id: 1, name: "2019 Sem I", academic_year: "2019 EC", semester: "1", working_days: [1, 2, 3, 4, 5] },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms/1/settings") && init?.method === "PATCH") {
        const body = JSON.parse(String(init.body));
        patchCalls.push(body);
        savedSettings = body;
        return new Response(
          JSON.stringify({ term_id: 1, settings: savedSettings, defaults: DEFAULT_SETTINGS }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms/1/settings")) {
        return new Response(
          JSON.stringify({ term_id: 1, settings: savedSettings, defaults: DEFAULT_SETTINGS }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderWithAuth("/staff/timetable/settings", <TimetableSettingsPage />);

    // Verify plain-language labels for all 11 settings appear
    const homeInput = await screen.findByLabelText(/keep classes in home room/i);
    expect(homeInput).toHaveValue(140);
    expect(screen.getByLabelText(/solver time limit \(seconds\)/i)).toHaveValue(120);
    expect(screen.getByLabelText(/avoid extra rooms per week/i)).toHaveValue(80);
    expect(screen.getByLabelText(/avoid mid-half-day room switches/i)).toHaveValue(60);
    expect(screen.getByLabelText(/avoid student idle gaps/i)).toHaveValue(10);
    expect(screen.getByLabelText(/prefer morning lectures/i)).toHaveValue(20);
    expect(screen.getByLabelText(/start student days early/i)).toHaveValue(8);
    expect(screen.getByLabelText(/keep student days compact/i)).toHaveValue(1);
    expect(screen.getByLabelText(/bdu time-band alignment/i)).toBeChecked();
    expect(screen.getByLabelText(/at most one lab block per half-day/i)).toBeChecked();
    expect(screen.getByLabelText(/default random seed/i)).toHaveValue(null);

    // Out-of-range validation disables Save and does NOT call PATCH
    await user.clear(homeInput);
    await user.type(homeInput, "1500");
    expect(await screen.findByText(/Must be between 0 and 1000/i)).toBeInTheDocument();
    const saveBtn = screen.getByRole("button", { name: /save settings/i });
    expect(saveBtn).toBeDisabled();
    expect(patchCalls).toHaveLength(0);

    // Reset to defaults restores w_home_room=120 and band_mode=false
    await user.click(screen.getByRole("button", { name: /reset to defaults/i }));
    expect(homeInput).toHaveValue(120);
    expect(screen.getByLabelText(/bdu time-band alignment/i)).not.toBeChecked();
    expect(saveBtn).toBeEnabled();

    await user.click(saveBtn);
    await waitFor(() => {
      expect(screen.getByText(/Solver settings saved/i)).toBeInTheDocument();
    });
    expect(patchCalls).toHaveLength(1);
    expect(patchCalls[0]).toMatchObject({
      w_home_room: 120,
      w_extra_room: 80,
      w_room_switch: 60,
      band_mode: false,
      random_seed: null,
    });
  });

  it("blocks non-timetable roles from /staff/timetable/settings", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      if (String(input).endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({ id: 2, username: "cafe", role: "cafeteria_officer" }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });

    renderWithAuth(
      "/staff/timetable/settings",
      <ProtectedRoute allowedRoles={["admin", "timetable_officer"]}>
        <TimetableSettingsPage />
      </ProtectedRoute>
    );

    expect(await screen.findByRole("heading", { name: /access denied/i })).toBeInTheDocument();
  });

  it("shows generation completeness counts on finished job and versions table", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({ id: 1, username: "officer", role: "timetable_officer" }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([
            { id: 1, name: "2019 Sem I", academic_year: "2019 EC", semester: "1", working_days: [1, 2, 3, 4, 5] },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms/1/settings")) {
        return new Response(
          JSON.stringify({ term_id: 1, settings: DEFAULT_SETTINGS, defaults: DEFAULT_SETTINGS }),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/1/generate") && init?.method === "POST") {
        return new Response(JSON.stringify({ job_id: 99, status: "queued", seed: 7 }), { status: 202 });
      }
      if (url.endsWith("/timetable/jobs/99")) {
        return new Response(
          JSON.stringify({
            job_id: 99,
            term_id: 1,
            schedule_type: "class",
            status: "done",
            seed: 7,
            version_id: 5,
            diagnostics: [],
            error_message: null,
            started_at: null,
            finished_at: null,
            completeness: {
              required_sessions: 386,
              scheduled_sessions: 386,
              unplaced_sessions: 0,
              required_periods: 950,
              scheduled_periods: 950,
            },
          }),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/1/versions")) {
        return new Response(
          JSON.stringify([
            {
              id: 5,
              term_id: 1,
              schedule_type: "class",
              version_number: 1,
              status: "draft",
              seed: 7,
              solver_status: "FEASIBLE",
              objective_value: 7340,
              manually_edited: false,
              published_at: null,
              violations_count: 0,
              metrics: {
                required_sessions: 386,
                scheduled_sessions: 386,
                unplaced_sessions: 0,
                total_gaps: 152,
                group_days_over_8_periods: 32,
                sections_using_more_than_one_room: 7,
              },
            },
          ]),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderWithAuth("/staff/timetable/generate", <GenerateVersionsPage pollIntervalMs={50} />);

    await screen.findByText("v1");
    expect(screen.getByText("386/386")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^generate$/i }));
    const comp = await screen.findByTestId("generation-completeness");
    expect(comp).toHaveTextContent("386 / 386");
    expect(comp).toHaveTextContent("950 / 950");
    expect(comp).toHaveTextContent("0 unplaced");
  });
});
