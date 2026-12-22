import React from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TermsImportsPage } from "../pages/TermsImportsPage";
import { setToken } from "../api/client";

function renderTermsPage() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <TermsImportsPage />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("W2: Terms & Workbook Imports", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    setToken("officer-token");
    vi.restoreAllMocks();
  });

  it("lists terms and creates a new term", async () => {
    let terms = [
      { id: 1, name: "2018 Sem II", academic_year: "2018 EC", semester: "II", working_days: [1, 2, 3, 4, 5] },
    ];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/terms") && (!init?.method || init.method === "GET")) {
        return new Response(JSON.stringify(terms), { status: 200 });
      }
      if (url.endsWith("/timetable/terms") && init?.method === "POST") {
        const created = {
          id: 2,
          name: "2019 Sem I",
          academic_year: "2019 EC",
          semester: "Semester I",
          working_days: [1, 2, 3, 4, 5],
        };
        terms = [created, ...terms];
        return new Response(JSON.stringify(created), { status: 201 });
      }
      if (url.includes("/import/batches")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderTermsPage();

    expect(await screen.findByText("2018 Sem II")).toBeInTheDocument();

    await user.type(screen.getByLabelText(/term name/i), "2019 Sem I");
    await user.type(screen.getByLabelText(/academic year/i), "2019 EC");
    await user.click(screen.getByRole("button", { name: /create term/i }));

    expect(await screen.findByText("2019 Sem I")).toBeInTheDocument();
  });

  it("renders preview errors and disables Confirm Import when workbook is invalid", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([
            { id: 7, name: "2019 Sem I", academic_year: "2019 EC", semester: "I", working_days: [1, 2, 3, 4, 5] },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/import/batches")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/7/import/42/cancel") && init?.method === "POST") {
        return new Response(JSON.stringify({ batch_id: 42, term_id: 7, status: "cancelled" }), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/7/import/preview") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            batch_id: 42,
            term_id: 7,
            status: "preview",
            ok: false,
            counts: {
              errors: 2,
              warnings: 1,
              sections: 30,
              courses: 90,
              teachers: 120,
              rooms: 39,
              offerings: 380,
            },
            errors: [
              { sheet: "Sessions", row: 14, column: "teachers", message: "Unknown teacher 'Dr. X'" },
              { sheet: "Rooms", row: 3, column: "capacity", message: "Capacity must be positive" },
            ],
            warnings: [
              { sheet: "Settings", row: 8, column: "key", message: "Deprecated key ignored" },
            ],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderTermsPage();

    expect(await screen.findByText("2019 Sem I")).toBeInTheDocument();

    const file = new File(["xlsx-bytes"], "bad.xlsx", {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    });
    const input = screen.getByLabelText(/timetable excel workbook/i);
    await user.upload(input, file);
    await user.click(screen.getByRole("button", { name: /upload & preview/i }));

    expect(await screen.findByText(/Preview Report — Batch #42/i)).toBeInTheDocument();
    expect(screen.getByText(/Unknown teacher 'Dr. X'/i)).toBeInTheDocument();
    expect(screen.getByText(/Capacity must be positive/i)).toBeInTheDocument();
    expect(screen.getByText(/Deprecated key ignored/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /confirm import/i })).toBeDisabled();

    // Cancel clears the preview
    await user.click(screen.getByRole("button", { name: /^cancel$/i }));
    await waitFor(() => {
      expect(screen.queryByTestId("import-preview-panel")).not.toBeInTheDocument();
    });
  });

  it("confirms a valid workbook preview", async () => {
    let confirmCalled = false;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([
            { id: 7, name: "2019 Sem I", academic_year: "2019 EC", semester: "I", working_days: [1, 2, 3, 4, 5] },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/import/batches")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/7/import/42/cancel") && init?.method === "POST") {
        return new Response(JSON.stringify({ batch_id: 42, term_id: 7, status: "cancelled" }), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/7/import/preview") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            batch_id: 55,
            term_id: 7,
            status: "preview",
            ok: true,
            counts: {
              errors: 0,
              warnings: 0,
              sections: 30,
              courses: 95,
              teachers: 136,
              rooms: 39,
              offerings: 386,
            },
            errors: [],
            warnings: [],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/terms/7/import/55/confirm") && init?.method === "POST") {
        confirmCalled = true;
        return new Response(
          JSON.stringify({
            batch_id: 55,
            term_id: 7,
            status: "committed",
            counts: { sections: 30, offerings: 386 },
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderTermsPage();

    expect(await screen.findByText("2019 Sem I")).toBeInTheDocument();

    const file = new File(["xlsx-bytes"], "good.xlsx", {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    });
    await user.upload(screen.getByLabelText(/timetable excel workbook/i), file);
    await user.click(screen.getByRole("button", { name: /upload & preview/i }));

    const confirmBtn = await screen.findByRole("button", { name: /confirm import/i });
    expect(confirmBtn).toBeEnabled();
    await user.click(confirmBtn);

    expect(await screen.findByText(/Import batch #55 committed/i)).toBeInTheDocument();
    expect(confirmCalled).toBe(true);
  });

  it("shows settings this import will change and hides the section when empty", async () => {
    let previewCall = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([
            { id: 7, name: "2019 Sem I", academic_year: "2019 EC", semester: "I", working_days: [1, 2, 3, 4, 5] },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/import/batches")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/7/import/preview") && init?.method === "POST") {
        previewCall += 1;
        return new Response(
          JSON.stringify({
            batch_id: 60 + previewCall,
            term_id: 7,
            status: "preview",
            ok: true,
            counts: {
              errors: 0,
              warnings: 0,
              sections: 2,
              courses: 2,
              teachers: 3,
              rooms: 3,
              offerings: 3,
            },
            errors: [],
            warnings: [],
            settings_changes:
              previewCall === 1
                ? [
                    {
                      key: "w_home_room",
                      label: "Keep classes in home room",
                      current_value: 310,
                      new_value: 180,
                    },
                    {
                      key: "band_mode",
                      label: "BDU time-band alignment",
                      current_value: true,
                      new_value: false,
                    },
                  ]
                : [],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderTermsPage();
    expect(await screen.findByText("2019 Sem I")).toBeInTheDocument();

    const file = new File(["xlsx-bytes"], "reimport.xlsx", {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    });
    await user.upload(screen.getByLabelText(/timetable excel workbook/i), file);
    await user.click(screen.getByRole("button", { name: /upload & preview/i }));

    const section = await screen.findByTestId("import-settings-changes");
    expect(section).toHaveTextContent("Settings this import will change (2)");
    expect(section).toHaveTextContent("Keep classes in home room");
    expect(section).toHaveTextContent("w_home_room");
    expect(section).toHaveTextContent("310");
    expect(section).toHaveTextContent("180");
    expect(section).toHaveTextContent("BDU time-band alignment");
    expect(section).toHaveTextContent("Yes");
    expect(section).toHaveTextContent("No");

    // Second preview with empty settings_changes hides the section
    await user.click(screen.getByRole("button", { name: /upload & preview/i }));
    expect(await screen.findByText(/Preview Report — Batch #62/i)).toBeInTheDocument();
    expect(screen.queryByTestId("import-settings-changes")).not.toBeInTheDocument();
  });
});
