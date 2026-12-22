import React from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { VersionViewerPage } from "../pages/VersionViewerPage";
import { setToken } from "../api/client";

function renderViewer(versionId = "77") {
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

const SAMPLE_ROOMS = [
  {
    id: 1,
    code: "HALL-1A",
    building: "Main",
    capacity: 120,
    room_type: "lecture_hall",
    display_name: "Hall 1A",
  },
  {
    id: 2,
    code: "HALL-2B",
    building: "Science",
    capacity: 90,
    room_type: "lecture_hall",
    display_name: "Hall 2B",
  },
];

const EXAM_VERSION_DRAFT = {
  id: 77,
  term_id: 5,
  schedule_type: "exam",
  version_number: 2,
  status: "draft",
  seed: 202,
  solver_status: "OPTIMAL",
  objective_value: 4,
  manually_edited: false,
  published_at: null,
  metrics: {},
  violations: [],
  exam_days: ["10/06/2018", "11/06/2018"],
  exam_slots: [
    { code: "AM", label: "2:30 AM EC", order: 0 },
    { code: "PM", label: "8:00 PM EC", order: 1 },
  ],
  placements: [
    {
      exam_code: "EX-ECON-A",
      course_code: "Econ2011",
      course_name: "Economics",
      section_codes: ["CS-2A"],
      common_group: "CMN-TITLE-ECON",
      invigilators: ["Instructor 001"],
      day: "10/06/2018",
      slot_code: "AM",
      slot_label: "2:30 AM EC",
      room_code: "HALL-1A",
    },
    {
      exam_code: "EX-ECON-B",
      course_code: "Econ2021",
      course_name: "Economics",
      section_codes: ["SE-2A"],
      common_group: "CMN-TITLE-ECON",
      invigilators: ["Instructor 002"],
      day: "10/06/2018",
      slot_code: "AM",
      slot_label: "2:30 AM EC",
      room_code: "HALL-2B",
    },
    {
      exam_code: "EX-CS301",
      course_code: "CS301",
      course_name: "Database Systems",
      section_codes: ["CS-3A"],
      common_group: "",
      invigilators: ["Instructor 003"],
      day: "11/06/2018",
      slot_code: "PM",
      slot_label: "8:00 PM EC",
      room_code: "HALL-1A",
    },
  ],
};

describe("W9: Exam Version Viewer Manual Move / Swap and Search", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    setToken("officer-token");
    vi.restoreAllMocks();
  });

  it("shows Move / Swap buttons on draft exam versions and hides them on published versions", async () => {
    let status: "draft" | "published" = "draft";
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/77")) {
        return new Response(
          JSON.stringify({
            ...EXAM_VERSION_DRAFT,
            status,
            published_at: status === "published" ? "2026-06-01T10:00:00Z" : null,
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const first = renderViewer("77");
    expect(await screen.findByText("Exam Schedule Grid (3 exams placed)")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /move \/ swap/i })).toHaveLength(3);
    first.unmount();

    status = "published";
    renderViewer("77");
    expect(await screen.findByText("Exam Schedule Grid (3 exams placed)")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /move \/ swap/i })).not.toBeInTheDocument();
    expect(screen.getByTestId("exam-published-lock-banner")).toBeInTheDocument();
  });

  it("submits valid move with move_common_group=true, shows success banner, and refreshes grid", async () => {
    let versionFetchCount = 0;
    let movePayload: unknown = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/77")) {
        versionFetchCount += 1;
        return new Response(JSON.stringify(EXAM_VERSION_DRAFT), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/5/rooms")) {
        return new Response(JSON.stringify(SAMPLE_ROOMS), { status: 200 });
      }
      if (url.endsWith("/timetable/versions/77/exams/move") && init?.method === "POST") {
        movePayload = JSON.parse(String(init.body));
        return new Response(
          JSON.stringify({
            ok: true,
            version_id: 77,
            display_message: "Moved Econ2011 (and common group) to 11/06/2018 PM (0 violations).",
            violation_kinds: [],
            violations: [],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderViewer("77");

    await screen.findByText("Exam Schedule Grid (3 exams placed)");
    const initialFetches = versionFetchCount;

    await user.click(screen.getByRole("button", { name: /move \/ swap econ2011/i }));
    const modal = await screen.findByTestId("exam-move-modal");

    expect(within(modal).getByTestId("exam-common-group-badge")).toHaveTextContent(
      "CMN-TITLE-ECON"
    );
    const groupCheckbox = within(modal).getByRole("checkbox", {
      name: /move entire common group together/i,
    });
    expect(groupCheckbox).toBeChecked();

    await user.selectOptions(within(modal).getByLabelText(/^day$/i), "11/06/2018");
    await user.selectOptions(within(modal).getByLabelText(/shift \/ slot/i), "PM");
    await waitFor(() => {
      expect(
        within(modal).getByRole("option", { name: /HALL-2B/i })
      ).toBeInTheDocument();
    });
    await user.selectOptions(within(modal).getByLabelText(/^room$/i), "HALL-2B");
    await user.click(within(modal).getByRole("button", { name: /apply move/i }));

    await waitFor(() => {
      expect(screen.queryByTestId("exam-move-modal")).not.toBeInTheDocument();
    });
    expect(movePayload).toEqual({
      exam_code: "EX-ECON-A",
      target_day: "11/06/2018",
      target_slot_code: "PM",
      target_room_code: "HALL-2B",
      move_common_group: true,
    });
    expect(screen.getByRole("status")).toHaveTextContent(
      "Moved Econ2011 (and common group) to 11/06/2018 PM (0 violations)."
    );
    await waitFor(() => {
      expect(versionFetchCount).toBeGreaterThan(initialFetches);
    });
  });

  it("keeps modal open and renders plain-language rule_label and display_message on rejected move", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/77")) {
        return new Response(JSON.stringify(EXAM_VERSION_DRAFT), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/5/rooms")) {
        return new Response(JSON.stringify(SAMPLE_ROOMS), { status: 200 });
      }
      if (url.endsWith("/timetable/versions/77/exams/move") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            ok: false,
            version_id: 77,
            display_message: "Move rejected due to exam rule violations; schedule unchanged.",
            violation_kinds: ["room_clash", "room_time_overlap"],
            violations: [
              {
                kind: "room_clash",
                rule_label: "Room double-booked",
                message: "raw clash message",
                display_message: "HALL-1A is already occupied during 11/06/2018 PM.",
              },
              {
                kind: "room_time_overlap",
                rule_label: "Room time overlap",
                message: "raw overlap message",
                display_message: "Overlaps CS301 by 180 minutes in HALL-1A.",
              },
            ],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderViewer("77");

    await screen.findByText("Exam Schedule Grid (3 exams placed)");
    await user.click(screen.getByRole("button", { name: /move \/ swap econ2011/i }));
    const modal = await screen.findByTestId("exam-move-modal");

    await user.selectOptions(within(modal).getByLabelText(/^day$/i), "11/06/2018");
    await user.selectOptions(within(modal).getByLabelText(/shift \/ slot/i), "PM");
    await user.click(within(modal).getByRole("button", { name: /apply move/i }));

    const alertBox = await within(modal).findByRole("alert");
    expect(screen.getByTestId("exam-move-modal")).toBeInTheDocument();
    expect(alertBox).toHaveTextContent(
      "Move rejected due to exam rule violations; schedule unchanged."
    );
    expect(alertBox).toHaveTextContent("Room double-booked");
    expect(alertBox).toHaveTextContent("HALL-1A is already occupied during 11/06/2018 PM.");
    expect(alertBox).toHaveTextContent("Room time overlap");
    expect(alertBox).toHaveTextContent("Overlaps CS301 by 180 minutes in HALL-1A.");
    // Raw violation codes are kept as tooltips, not duplicated in prose
    expect(alertBox).not.toHaveTextContent("(room_clash)");
    expect(alertBox).not.toHaveTextContent("(room_time_overlap)");
    expect(within(alertBox).getByText("Room double-booked")).toHaveAttribute("title", "room_clash");
  });

  it("hides redundant slot codes in Shift / Slot dropdown and supports Grid/Table toggle plus Department/Section filters", async () => {
    const versionWithMidSlots = {
      ...EXAM_VERSION_DRAFT,
      exam_slots: [
        { code: "S1", label: "Morning 1 (2:30-4:00 EC)", order: 0 },
        { code: "S3", label: "Afternoon (8:00-9:30 EC)", order: 1 },
      ],
      placements: EXAM_VERSION_DRAFT.placements.map((p, idx) => ({
        ...p,
        slot_code: idx < 2 ? "S1" : "S3",
        slot_label: idx < 2 ? "Morning 1 (2:30-4:00 EC)" : "Afternoon (8:00-9:30 EC)",
      })),
    };

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/77")) {
        return new Response(JSON.stringify(versionWithMidSlots), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/5/rooms")) {
        return new Response(JSON.stringify(SAMPLE_ROOMS), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderViewer("77");

    await screen.findByText("Exam Schedule Grid (3 exams placed)");

    // Default is Grid View with table.bdu-grid.exam-grid
    const gridTab = screen.getByRole("tab", { name: /grid view/i });
    const tableTab = screen.getByRole("tab", { name: /table view/i });
    expect(gridTab).toHaveAttribute("aria-selected", "true");
    expect(document.querySelector("table.bdu-grid.exam-grid")).toBeInTheDocument();

    // Open Move modal and verify Shift / Slot dropdown has no redundant (S1)/(S3) suffix
    await user.click(screen.getByRole("button", { name: /move \/ swap econ2011/i }));
    const modal = await screen.findByTestId("exam-move-modal");
    const slotSelect = within(modal).getByLabelText(/shift \/ slot/i);
    expect(within(slotSelect).getByRole("option", { name: "Morning 1 (2:30-4:00 EC)" })).toBeInTheDocument();
    expect(within(slotSelect).getByRole("option", { name: "Afternoon (8:00-9:30 EC)" })).toBeInTheDocument();
    expect(slotSelect).not.toHaveTextContent("(S1)");
    expect(slotSelect).not.toHaveTextContent("(S3)");
    await user.click(within(modal).getByRole("button", { name: /close move or swap dialog/i }));

    // Filter by Department -> SE shows only Econ2021
    const deptSelect = screen.getByLabelText(/filter by department/i);
    await user.selectOptions(deptSelect, "SE");
    expect(screen.getByTestId("exam-filter-count")).toHaveTextContent("1 of 3");
    expect(screen.getByText(/Econ2021 — Economics/)).toBeInTheDocument();
    expect(screen.queryByText(/CS301 — Database Systems/)).not.toBeInTheDocument();

    // Reset, then filter by Section -> CS-3A shows only CS301
    await user.selectOptions(deptSelect, "");
    const secSelect = screen.getByLabelText(/filter by section/i);
    await user.selectOptions(secSelect, "CS-3A");
    expect(screen.getByTestId("exam-filter-count")).toHaveTextContent("1 of 3");
    expect(screen.getByText(/CS301 — Database Systems/)).toBeInTheDocument();

    // Switch to Table View -> renders dense scannable table with expected headers
    await user.click(tableTab);
    expect(tableTab).toHaveAttribute("aria-selected", "true");
    const table = await screen.findByTestId("exam-schedule-table");
    expect(table).toBeInTheDocument();
    for (const h of ["Date", "Shift", "Section", "Course", "Common Group", "Room", "Invigilator", "Action"]) {
      expect(within(table).getByRole("columnheader", { name: h })).toBeInTheDocument();
    }
    expect(within(table).getByText(/CS301 — Database Systems/)).toBeInTheDocument();
  });

  it("swaps with a selected partner exam and refreshes grid", async () => {
    let versionFetchCount = 0;
    let swapPayload: unknown = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/77")) {
        versionFetchCount += 1;
        return new Response(JSON.stringify(EXAM_VERSION_DRAFT), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/5/rooms")) {
        return new Response(JSON.stringify(SAMPLE_ROOMS), { status: 200 });
      }
      if (url.endsWith("/timetable/versions/77/exams/swap") && init?.method === "POST") {
        swapPayload = JSON.parse(String(init.body));
        return new Response(
          JSON.stringify({
            ok: true,
            version_id: 77,
            display_message: "Swapped Econ2011 and CS301 (0 violations).",
            violation_kinds: [],
            violations: [],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderViewer("77");

    await screen.findByText("Exam Schedule Grid (3 exams placed)");
    const initialFetches = versionFetchCount;

    await user.click(screen.getByRole("button", { name: /move \/ swap econ2011/i }));
    const modal = await screen.findByTestId("exam-move-modal");

    await user.click(within(modal).getByRole("tab", { name: /swap with another exam/i }));
    await user.type(within(modal).getByLabelText(/search partner exam/i), "Database");
    await user.click(within(modal).getByRole("radio", { name: /CS301 — Database Systems/i }));
    await user.click(within(modal).getByRole("button", { name: /swap exams/i }));

    await waitFor(() => {
      expect(screen.queryByTestId("exam-move-modal")).not.toBeInTheDocument();
    });
    expect(swapPayload).toEqual({
      exam_code_a: "EX-ECON-A",
      exam_code_b: "EX-CS301",
    });
    expect(screen.getByRole("status")).toHaveTextContent(
      "Swapped Econ2011 and CS301 (0 violations)."
    );
    await waitFor(() => {
      expect(versionFetchCount).toBeGreaterThan(initialFetches);
    });
  });

  it("filters displayed exam cards by course, section, room, or common group", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/77")) {
        return new Response(JSON.stringify(EXAM_VERSION_DRAFT), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderViewer("77");

    await screen.findByText("Exam Schedule Grid (3 exams placed)");
    const search = screen.getByTestId("exam-grid-search");

    // Filter by section
    await user.type(search, "SE-2A");
    expect(screen.getByText(/Econ2021 — Economics/)).toBeInTheDocument();
    expect(screen.queryByText(/Econ2011 — Economics/)).not.toBeInTheDocument();
    expect(screen.queryByText(/CS301 — Database Systems/)).not.toBeInTheDocument();
    expect(screen.getByTestId("exam-filter-count")).toHaveTextContent("1 of 3");

    // Clear and filter by common group
    await user.click(screen.getByRole("button", { name: /clear exam filter/i }));
    expect(screen.getAllByRole("button", { name: /move \/ swap/i })).toHaveLength(3);

    await user.type(search, "CMN-TITLE-ECON");
    expect(screen.getAllByRole("button", { name: /move \/ swap/i })).toHaveLength(2);
    expect(screen.queryByText(/CS301 — Database Systems/)).not.toBeInTheDocument();

    // No match state + clear button
    await user.clear(search);
    await user.type(search, "NONEXISTENT-XYZ");
    expect(screen.getByText(/No exams match/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^clear filter$/i }));
    expect(screen.getAllByRole("button", { name: /move \/ swap/i })).toHaveLength(3);
  });

  it("falls back to placement rooms when /rooms fails and allows unchecking common group", async () => {
    let movePayload: unknown = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/77")) {
        return new Response(JSON.stringify(EXAM_VERSION_DRAFT), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/5/rooms")) {
        return new Response(JSON.stringify({ detail: "Unavailable" }), { status: 500 });
      }
      if (url.endsWith("/timetable/versions/77/exams/move") && init?.method === "POST") {
        movePayload = JSON.parse(String(init.body));
        return new Response(
          JSON.stringify({
            ok: true,
            version_id: 77,
            display_message: "Moved Econ2011 only.",
            violation_kinds: [],
            violations: [],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderViewer("77");

    await screen.findByText("Exam Schedule Grid (3 exams placed)");
    await user.click(screen.getByRole("button", { name: /move \/ swap econ2011/i }));
    const modal = await screen.findByTestId("exam-move-modal");

    // Fallback room options from placements are still available
    expect(within(modal).getByRole("option", { name: "HALL-1A" })).toBeInTheDocument();
    expect(within(modal).getByRole("option", { name: "HALL-2B" })).toBeInTheDocument();

    await user.click(
      within(modal).getByRole("checkbox", { name: /move entire common group together/i })
    );
    await user.selectOptions(within(modal).getByLabelText(/^room$/i), "HALL-2B");
    await user.click(within(modal).getByRole("button", { name: /apply move/i }));

    await waitFor(() => {
      expect(screen.queryByTestId("exam-move-modal")).not.toBeInTheDocument();
    });
    expect(movePayload).toEqual({
      exam_code: "EX-ECON-A",
      target_day: "10/06/2018",
      target_slot_code: "AM",
      target_room_code: "HALL-2B",
      move_common_group: false,
    });
  });

  it("closes the modal when Escape is pressed", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/77")) {
        return new Response(JSON.stringify(EXAM_VERSION_DRAFT), { status: 200 });
      }
      if (url.endsWith("/timetable/terms/5/rooms")) {
        return new Response(JSON.stringify(SAMPLE_ROOMS), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderViewer("77");

    await screen.findByText("Exam Schedule Grid (3 exams placed)");
    await user.click(screen.getByRole("button", { name: /move \/ swap cs301/i }));
    expect(await screen.findByTestId("exam-move-modal")).toBeInTheDocument();

    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByTestId("exam-move-modal")).not.toBeInTheDocument();
    });
  });
});
