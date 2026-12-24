import React from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "../App";
import { setToken } from "../api/client";
import { AuthProvider } from "../auth/AuthContext";
import { PublicExamPage } from "../pages/PublicExamPage";
import { PublicTimetablePage } from "../pages/PublicTimetablePage";
import { TermsImportsPage } from "../pages/TermsImportsPage";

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

describe("W11: Multi-faculty shell, admin management, and public picker", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    setToken(null);
    vi.restoreAllMocks();
  });

  it("Layout shows officer's faculty name badge and All Faculties for admin", async () => {
    setToken("officer-jwt");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({
            id: 1,
            username: "tt_computing",
            role: "timetable_officer",
            faculty_id: 1,
            faculty_code: "COMPUTING",
            faculty_name: "Faculty of Computing",
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    const { unmount } = wrap(<App />, ["/staff/timetable/terms"]);
    expect(await screen.findByTestId("topbar-faculty-badge")).toHaveTextContent(
      "Faculty of Computing"
    );
    unmount();

    vi.restoreAllMocks();
    setToken("admin-jwt");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({
            id: 2,
            username: "admin_user",
            role: "admin",
            faculty_id: null,
            faculty_code: null,
            faculty_name: null,
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    wrap(<App />, ["/staff/timetable/terms"]);
    expect(await screen.findByTestId("topbar-faculty-badge")).toHaveTextContent("All Faculties");
  });

  it("TermsImportsPage: admin sees + Add Faculty, creates a faculty, and filters/creates terms by faculty", async () => {
    setToken("admin-jwt");
    let faculties = [
      { id: 1, code: "COMPUTING", name: "Faculty of Computing", short_name: "Computing", is_active: true },
    ];
    let createdFacultyBody: Record<string, unknown> | null = null;
    let createdTermBody: Record<string, unknown> | null = null;
    const fetchedTermUrls: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({
            id: 2,
            username: "admin_user",
            role: "admin",
            faculty_id: null,
            faculty_code: null,
            faculty_name: null,
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/faculties") && (!init?.method || init.method === "GET")) {
        return new Response(JSON.stringify(faculties), { status: 200 });
      }
      if (url.endsWith("/timetable/faculties") && init?.method === "POST") {
        createdFacultyBody = JSON.parse(String(init.body));
        const created = {
          id: 2,
          code: "ENGINEERING",
          name: "Faculty of Engineering",
          short_name: "Engineering",
          is_active: true,
        };
        faculties = [...faculties, created];
        return new Response(JSON.stringify(created), { status: 201 });
      }
      if (url.includes("/timetable/terms") && (!init?.method || init.method === "GET")) {
        fetchedTermUrls.push(url);
        return new Response(
          JSON.stringify([
            {
              id: 1,
              name: "2019 Sem I",
              academic_year: "2019 EC",
              semester: "Semester I",
              working_days: [1, 2, 3, 4, 5],
              faculty_id: 1,
              faculty_code: "COMPUTING",
              faculty_name: "Faculty of Computing",
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms") && init?.method === "POST") {
        createdTermBody = JSON.parse(String(init.body));
        return new Response(
          JSON.stringify({
            id: 2,
            name: "2019 Sem I",
            academic_year: "2019 EC",
            semester: "Semester I",
            working_days: [1, 2, 3, 4, 5],
            faculty_id: 2,
            faculty_code: "ENGINEERING",
            faculty_name: "Faculty of Engineering",
          }),
          { status: 201 }
        );
      }
      if (url.includes("/import/batches")) {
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

    const addBtn = await screen.findByRole("button", { name: /add faculty/i });
    await user.click(addBtn);
    expect(await screen.findByTestId("add-faculty-modal")).toBeInTheDocument();

    await user.type(screen.getByLabelText(/faculty code/i), "engineering");
    await user.type(screen.getByLabelText(/faculty name/i), "Faculty of Engineering");
    await user.type(screen.getByLabelText(/short name/i), "Engineering");
    await user.click(screen.getByRole("button", { name: /create faculty/i }));

    expect(await screen.findByText(/Added faculty Faculty of Engineering/i)).toBeInTheDocument();
    expect(createdFacultyBody).toEqual({
      code: "ENGINEERING",
      name: "Faculty of Engineering",
      short_name: "Engineering",
    });

    // Newly created faculty is selected on Create Term form
    await user.type(screen.getByLabelText(/term name/i), "2019 Sem I");
    await user.click(screen.getByRole("button", { name: /create term/i }));
    await waitFor(() => {
      expect(createdTermBody).toMatchObject({ faculty_id: 2, name: "2019 Sem I" });
    });

    // Admin can filter terms by faculty
    await user.selectOptions(await screen.findByLabelText(/filter by faculty/i), "2");
    await waitFor(() => {
      expect(fetchedTermUrls.some((u) => u.includes("faculty_id=2"))).toBe(true);
    });
  });

  it("TermsImportsPage: officer does not see + Add Faculty and sees read-only faculty badge; unscoped 403 shows alert", async () => {
    setToken("officer-jwt");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({
            id: 1,
            username: "tt_computing",
            role: "timetable_officer",
            faculty_id: 1,
            faculty_code: "COMPUTING",
            faculty_name: "Faculty of Computing",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/faculties")) {
        return new Response(
          JSON.stringify([
            { id: 1, code: "COMPUTING", name: "Faculty of Computing", short_name: "Computing", is_active: true },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/terms")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              name: "Term 1",
              academic_year: "2019 EC",
              semester: "I",
              working_days: [1, 2, 3, 4, 5],
              faculty_id: 1,
              faculty_code: "COMPUTING",
              faculty_name: "Faculty of Computing",
            },
          ]),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    const { unmount } = wrap(
      <AuthProvider>
        <TermsImportsPage />
      </AuthProvider>
    );

    expect(await screen.findByTestId("officer-term-faculty-badge")).toHaveTextContent(
      "Faculty of Computing"
    );
    expect(screen.queryByRole("button", { name: /add faculty/i })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/filter by faculty/i)).not.toBeInTheDocument();
    unmount();

    vi.restoreAllMocks();
    setToken("unscoped-jwt");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({
            id: 3,
            username: "tt_unscoped",
            role: "timetable_officer",
            faculty_id: null,
            faculty_code: null,
            faculty_name: null,
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "No faculty assigned." }), { status: 403 });
    });

    wrap(
      <AuthProvider>
        <TermsImportsPage />
      </AuthProvider>
    );
    expect(await screen.findByTestId("faculty-access-error")).toHaveTextContent(
      /No faculty is assigned/i
    );
  });

  it("PublicTimetablePage switches faculty, re-fetches departments with faculty_code, and shows faculty name in header", async () => {
    const requestedUrls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      requestedUrls.push(url);
      if (url.endsWith("/public/timetable/faculties")) {
        return new Response(
          JSON.stringify([
            { code: "COMPUTING", name: "Faculty of Computing", short_name: "Computing", departments_count: 1 },
            { code: "ENGINEERING", name: "Faculty of Engineering", short_name: "Engineering", departments_count: 1 },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/public/timetable/departments?faculty_code=COMPUTING")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              code: "CS",
              name: "Computer Science",
              faculty: { code: "COMPUTING", name: "Faculty of Computing", short_name: "Computing" },
              sections: [{ code: "CS-2A", display_name: "CS 2nd A", program: "BSc CS", year: 2 }],
            },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/public/timetable/departments?faculty_code=ENGINEERING")) {
        return new Response(
          JSON.stringify([
            {
              id: 2,
              code: "CE",
              name: "Civil Engineering",
              faculty: { code: "ENGINEERING", name: "Faculty of Engineering", short_name: "Engineering" },
              sections: [{ code: "CE-2A", display_name: "CE 2nd A", program: "BSc CE", year: 2 }],
            },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/public/timetable/departments/CS/sections/CS-2A?faculty_code=COMPUTING")) {
        return new Response(
          JSON.stringify({
            term_name: "2019 Sem I",
            faculty: { code: "COMPUTING", name: "Faculty of Computing", short_name: "Computing" },
            department: { code: "CS", name: "Computer Science" },
            section: { code: "CS-2A", display_name: "CS 2nd A", program: "BSc CS", year: 2 },
            days: ["Monday"],
            rows: [[{ type: "time", label: "3:50-4:30" }, { type: "empty" }]],
            published_at: "2026-12-20T10:00:00Z",
          }),
          { status: 200 }
        );
      }
      if (url.includes("/public/timetable/departments/CE/sections/CE-2A?faculty_code=ENGINEERING")) {
        return new Response(
          JSON.stringify({
            term_name: "2019 Sem I",
            faculty: { code: "ENGINEERING", name: "Faculty of Engineering", short_name: "Engineering" },
            department: { code: "CE", name: "Civil Engineering" },
            section: { code: "CE-2A", display_name: "CE 2nd A", program: "BSc CE", year: 2 },
            days: ["Monday"],
            rows: [[{ type: "time", label: "3:50-4:30" }, { type: "empty" }]],
            published_at: "2026-12-20T10:00:00Z",
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    wrap(
      <AuthProvider>
        <PublicTimetablePage />
      </AuthProvider>
    );

    const card = await screen.findByTestId("public-timetable-card");
    expect(card).toHaveTextContent(/Faculty of Computing · Computer Science — CS 2nd A/i);

    await user.selectOptions(screen.getByLabelText(/^Faculty$/i), "ENGINEERING");
    await waitFor(() => {
      expect(screen.getByTestId("public-timetable-card")).toHaveTextContent(
        /Faculty of Engineering · Civil Engineering — CE 2nd A/i
      );
    });
    expect(
      requestedUrls.some((u) => u.includes("/public/timetable/departments?faculty_code=ENGINEERING"))
    ).toBe(true);
  });

  it("PublicExamPage switches faculty, re-fetches exam departments with faculty_code, and shows faculty name in header", async () => {
    const requestedUrls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      requestedUrls.push(url);
      if (url.endsWith("/public/timetable/exams/faculties")) {
        return new Response(
          JSON.stringify([
            { code: "COMPUTING", name: "Faculty of Computing", short_name: "Computing", departments_count: 1 },
            { code: "ENGINEERING", name: "Faculty of Engineering", short_name: "Engineering", departments_count: 1 },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/public/timetable/exams/departments?faculty_code=COMPUTING")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              code: "CS",
              name: "Computer Science",
              faculty: { code: "COMPUTING", name: "Faculty of Computing", short_name: "Computing" },
              sections: [{ code: "CS-2A", display_name: "CS 2nd A", program: "BSc CS", year: 2 }],
            },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/public/timetable/exams/departments?faculty_code=ENGINEERING")) {
        return new Response(
          JSON.stringify([
            {
              id: 2,
              code: "CE",
              name: "Civil Engineering",
              faculty: { code: "ENGINEERING", name: "Faculty of Engineering", short_name: "Engineering" },
              sections: [{ code: "CE-2A", display_name: "CE 2nd A", program: "BSc CE", year: 2 }],
            },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/public/timetable/exams/departments/CS/sections/CS-2A?faculty_code=COMPUTING")) {
        return new Response(
          JSON.stringify({
            term_name: "2019 Sem I",
            academic_year: "2019",
            semester: "I",
            faculty: { code: "COMPUTING", name: "Faculty of Computing", short_name: "Computing" },
            department: { code: "CS", name: "Computer Science" },
            section: { code: "CS-2A", display_name: "CS 2nd A", program: "BSc CS", year: 2 },
            exams: [],
            published_at: "2026-12-20T10:00:00Z",
          }),
          { status: 200 }
        );
      }
      if (url.includes("/public/timetable/exams/departments/CE/sections/CE-2A?faculty_code=ENGINEERING")) {
        return new Response(
          JSON.stringify({
            term_name: "2019 Sem I",
            academic_year: "2019",
            semester: "I",
            faculty: { code: "ENGINEERING", name: "Faculty of Engineering", short_name: "Engineering" },
            department: { code: "CE", name: "Civil Engineering" },
            section: { code: "CE-2A", display_name: "CE 2nd A", program: "BSc CE", year: 2 },
            exams: [],
            published_at: "2026-12-20T10:00:00Z",
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    wrap(
      <AuthProvider>
        <PublicExamPage />
      </AuthProvider>
    );

    const card = await screen.findByTestId("public-exam-card");
    expect(card).toHaveTextContent(/Faculty of Computing · Computer Science — CS 2nd A/i);

    await user.selectOptions(screen.getByLabelText(/^Faculty$/i), "ENGINEERING");
    await waitFor(() => {
      expect(screen.getByTestId("public-exam-card")).toHaveTextContent(
        /Faculty of Engineering · Civil Engineering — CE 2nd A/i
      );
    });
    expect(
      requestedUrls.some((u) =>
        u.includes("/public/timetable/exams/departments?faculty_code=ENGINEERING")
      )
    ).toBe(true);
  });
});
