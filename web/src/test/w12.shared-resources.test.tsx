import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { setToken } from "../api/client";
import { AuthProvider } from "../auth/AuthContext";
import { TermsImportsPage } from "../pages/TermsImportsPage";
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

describe("W12: Stage 2 shared resources, lecturer match confirmation, and cross-faculty clashes", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    setToken("officer-jwt");
    vi.restoreAllMocks();
  });

  it("TermsImportsPage disables Confirm Import until every similar lecturer match has an explicit choice and sends exact lecturer_resolutions JSON", async () => {
    let capturedConfirmBody: Record<string, unknown> | null = null;
    let capturedConfirmUrl = "";

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({
            id: 1,
            username: "tt_engineering",
            role: "timetable_officer",
            faculty_id: 2,
            faculty_code: "ENGINEERING",
            faculty_name: "Faculty of Engineering",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/faculties")) {
        return new Response(
          JSON.stringify([
            {
              id: 2,
              code: "ENGINEERING",
              name: "Faculty of Engineering",
              short_name: "Engineering",
              is_active: true,
            },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms") && !url.includes("/import")) {
        return new Response(
          JSON.stringify([
            {
              id: 10,
              name: "2019 EC Sem I",
              academic_year: "2019 EC",
              semester: "Semester I",
              working_days: [1, 2, 3, 4, 5],
              faculty_id: 2,
              faculty_code: "ENGINEERING",
              faculty_name: "Faculty of Engineering",
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms/10/import/batches")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/10/import/preview") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            batch_id: 77,
            term_id: 10,
            status: "previewed",
            ok: true,
            counts: {
              errors: 0,
              warnings: 0,
              sections: 2,
              courses: 4,
              teachers: 2,
              rooms: 2,
              offerings: 4,
            },
            errors: [],
            warnings: [],
            lecturer_match_candidates: [
              {
                incoming_name: "Dr. Sample Alpha",
                staff_id: "EMP-101",
                candidates: [
                  {
                    campus_lecturer_id: 41,
                    canonical_name: "Sample Alfa",
                    title: "Dr.",
                    staff_id: "EMP-041",
                    faculties: ["Faculty of Computing"],
                    score: 0.91,
                    reason: "similar_name",
                  },
                ],
              },
              {
                incoming_name: "Prof. Synthetic Beta",
                staff_id: null,
                candidates: [
                  {
                    campus_lecturer_id: 52,
                    canonical_name: "Synthetic Bete",
                    title: "Prof.",
                    staff_id: null,
                    faculties: ["Faculty of Computing", "Faculty of Science"],
                    score: 0.84,
                    reason: "similar_name",
                  },
                ],
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/10/import/77/confirm") && init?.method === "POST") {
        capturedConfirmUrl = url;
        capturedConfirmBody = init.body ? JSON.parse(String(init.body)) : null;
        return new Response(
          JSON.stringify({
            batch_id: 77,
            term_id: 10,
            status: "committed",
            counts: { teachers: 2, rooms: 2, offerings: 4 },
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    wrap(
      <AuthProvider>
        <TermsImportsPage />
      </AuthProvider>
    );

    const fileInput = await screen.findByLabelText(/Timetable Excel Workbook/i);
    const file = new File(["xlsx"], "engineering.xlsx", {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    });
    await user.upload(fileInput, file);
    await user.click(screen.getByRole("button", { name: /Upload & Preview/i }));

    const panel = await screen.findByTestId("lecturer-match-panel");
    expect(within(panel).getByText("Confirm similar lecturer matches (required)")).toBeInTheDocument();
    expect(screen.getByTestId("lecturer-match-progress")).toHaveTextContent("0 of 2 resolved");
    expect(within(panel).getByText(/EMP-101/)).toBeInTheDocument();
    expect(within(panel).getByText(/Faculty of Computing, Faculty of Science/)).toBeInTheDocument();
    expect(within(panel).getByText(/91% match/)).toBeInTheDocument();

    // No radio selected by default — Confirm Import MUST be disabled
    const confirmBtn = screen.getByRole("button", { name: /Confirm Import/i });
    expect(confirmBtn).toBeDisabled();
    expect(screen.getByTestId("lecturer-match-helper")).toHaveTextContent(/2 remaining/i);

    const group0 = screen.getByTestId("lecturer-match-group-0");
    const group1 = screen.getByTestId("lecturer-match-group-1");
    expect(within(group0).getAllByRole("radio").every((r) => !(r as HTMLInputElement).checked)).toBe(true);
    expect(within(group1).getAllByRole("radio").every((r) => !(r as HTMLInputElement).checked)).toBe(true);

    // Resolve first lecturer only — still disabled
    await user.click(within(group0).getByRole("radio", { name: /Link to existing campus lecturer.*Dr\. Sample Alfa/i }));
    expect(screen.getByTestId("lecturer-match-progress")).toHaveTextContent("1 of 2 resolved");
    expect(confirmBtn).toBeDisabled();
    expect(screen.getByTestId("lecturer-match-helper")).toHaveTextContent(/1 remaining/i);

    // Resolve second lecturer as create_new — now enabled!
    await user.click(within(group1).getByRole("radio", { name: /Create as separate lecturer/i }));
    expect(screen.getByTestId("lecturer-match-progress")).toHaveTextContent("2 of 2 resolved");
    expect(confirmBtn).toBeEnabled();
    expect(screen.queryByTestId("lecturer-match-helper")).not.toBeInTheDocument();

    await user.click(confirmBtn);
    await waitFor(() => {
      expect(capturedConfirmBody).not.toBeNull();
    });
    expect(capturedConfirmUrl).toContain("/timetable/terms/10/import/77/confirm");
    expect(capturedConfirmBody).toEqual({
      allow_delete: false,
      lecturer_resolutions: {
        "Dr. Sample Alpha": { action: "link", campus_lecturer_id: 41 },
        "Prof. Synthetic Beta": { action: "create_new" },
      },
    });
    expect(await screen.findByText(/Import batch #77 committed/i)).toBeInTheDocument();
  });

  it("VersionViewerPage displays holding faculty name and plain-language badge when publish returns 409", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/12") && (!init?.method || init.method === "GET")) {
        return new Response(
          JSON.stringify({
            id: 12,
            term_id: 10,
            schedule_type: "class",
            version_number: 2,
            status: "draft",
            seed: 9,
            solver_status: "OPTIMAL",
            objective_value: 0,
            manually_edited: false,
            published_at: null,
            metrics: {},
            placements: [],
            violations: [],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/versions/12/resources")) {
        return new Response(
          JSON.stringify({ version_id: 12, term_id: 10, sections: [], teachers: [], rooms: [] }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/versions/12/publish") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            detail: {
              message: "Cannot publish: cross-faculty resource conflict detected.",
              violation_kinds: ["external_room_clash"],
              rule_labels: ["Room booked by another faculty"],
              violations: [
                {
                  kind: "external_room_clash",
                  rule_label: "Room booked by another faculty",
                  message: "Room B101 is already booked by Faculty of Computing on Mon P1-P2.",
                  display_message: "Room B101 is already booked by Faculty of Computing on Mon P1-P2.",
                },
              ],
            },
          }),
          { status: 409 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    wrap(
      <Routes>
        <Route path="/staff/timetable/versions/:versionId" element={<VersionViewerPage />} />
      </Routes>,
      ["/staff/timetable/versions/12"]
    );

    const publishBtn = await screen.findByRole("button", { name: /^Publish$/i });
    await user.click(publishBtn);

    const alert = await screen.findByTestId("action-error-banner");
    expect(alert).toHaveTextContent("Cannot publish: cross-faculty resource conflict detected.");
    expect(alert).toHaveTextContent("Room booked by another faculty");
    expect(alert).toHaveTextContent("Faculty of Computing");
    expect(alert).not.toHaveTextContent("Request failed (409)");
  });

  it("VersionViewerPage renders external_room_clash, external_teacher_clash, and external_invigilator_clash plain-language badges", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/15")) {
        return new Response(
          JSON.stringify({
            id: 15,
            term_id: 10,
            schedule_type: "class",
            version_number: 3,
            status: "draft",
            seed: 42,
            solver_status: "FEASIBLE",
            objective_value: 10,
            manually_edited: false,
            published_at: null,
            metrics: {},
            placements: [],
            violations: [
              {
                kind: "external_room_clash",
                message: "Room B101 is booked by Faculty of Computing on Mon P1.",
              },
              {
                kind: "external_teacher_clash",
                message: "Dr. Sample Alpha is booked by Faculty of Computing on Tue P2.",
              },
              {
                kind: "external_invigilator_clash",
                message: "Invigilator Gamma is booked by Faculty of Science on Day 1 AM.",
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/versions/15/resources")) {
        return new Response(
          JSON.stringify({ version_id: 15, term_id: 10, sections: [], teachers: [], rooms: [] }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    wrap(
      <Routes>
        <Route path="/staff/timetable/versions/:versionId" element={<VersionViewerPage />} />
      </Routes>,
      ["/staff/timetable/versions/15"]
    );

    const panel = await screen.findByTestId("violation-panel");
    expect(panel).toHaveTextContent("Room booked by another faculty");
    expect(panel).toHaveTextContent("Instructor booked by another faculty");
    expect(panel).toHaveTextContent("Invigilator booked by another faculty");
    expect(panel).toHaveTextContent("Faculty of Computing");
    expect(panel).toHaveTextContent("Faculty of Science");
  });
});
