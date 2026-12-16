import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { setToken } from "../api/client";
import { VersionViewerPage } from "../pages/VersionViewerPage";

function renderViewer(versionId = "42") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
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

const RESOURCES = {
  version_id: 42,
  term_id: 1,
  sections: [
    { key: "SE-3A", code: "SE-3A", display_name: "SE Year 3 A", department: "Computing", program: "SE", year: 3 },
  ],
  teachers: [{ key: "Dr. Ada", name: "Dr. Ada", title: "Dr." }],
  rooms: [
    { key: "NDA-1", code: "NDA-1", display_name: "NDA-1", building: "B1", room_type: "lecture", capacity: 60 },
    { key: "NDA-2", code: "NDA-2", display_name: "NDA-2", building: "B1", room_type: "lecture", capacity: 60 },
    { key: "LAB-1", code: "LAB-1", display_name: "Lab 1", building: "B2", room_type: "lab", capacity: 35 },
  ],
};

function makeGrid(opts?: { manuallyEdited?: boolean; status?: "draft" | "published"; movedToTue?: boolean }) {
  const moved = opts?.movedToTue ?? false;
  const dbEntry = {
    session_code: "SE-3A-DB-LEC",
    occurrence: 0,
    day: moved ? 2 : 1,
    day_name: moved ? "Tuesday" : "Monday",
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
    pair_key: null,
    is_lab_pair: false,
    is_combined: false,
    teachers: ["Dr. Ada"],
    sections: ["SE Year 3 A"],
    section_codes: ["SE-3A"],
    room: "NDA-1",
    room_display: "NDA-1",
    lines: ["Database Systems", "Lec · Dr. Ada", "NDA-1"],
    manually_edited: opts?.manuallyEdited ?? false,
  };
  const osEntry = {
    session_code: "SE-3A-OS-LEC",
    occurrence: 0,
    day: 3,
    day_name: "Wednesday",
    start: 480,
    end: 600,
    start_block: "P1",
    end_block: "P2",
    start_label: "2:00-2:50",
    end_label: "2:55-3:45",
    rowspan: 2,
    course_code: "CS302",
    course_name: "Operating Systems",
    session_type: "Lec",
    group: null,
    pair_key: null,
    is_lab_pair: false,
    is_combined: false,
    teachers: ["Mr. Bekele"],
    sections: ["SE Year 3 A"],
    section_codes: ["SE-3A"],
    room: "NDA-2",
    room_display: "NDA-2",
    lines: ["Operating Systems", "Lec · Mr. Bekele", "NDA-2"],
    manually_edited: opts?.manuallyEdited ?? false,
  };
  const labEntry = {
    session_code: "SE-3A-DB-LAB-G1",
    occurrence: 0,
    day: 5,
    day_name: "Friday",
    start: 600,
    end: 780,
    start_block: "P3",
    end_block: "P5",
    start_label: "3:50-4:30",
    end_label: "5:30-6:20",
    rowspan: 3,
    course_code: "CS301",
    course_name: "Database Lab",
    session_type: "Lab",
    group: "G1",
    pair_key: "SE3A-DB",
    is_lab_pair: true,
    is_combined: false,
    teachers: ["Dr. Ada"],
    sections: ["SE Year 3 A"],
    section_codes: ["SE-3A"],
    room: "LAB-1",
    room_display: "Lab 1",
    lines: ["Database Lab (G1)", "Lab · Dr. Ada", "Lab 1"],
    manually_edited: opts?.manuallyEdited ?? false,
  };

  return {
    version_id: 42,
    term_id: 1,
    term_name: "2026 Semester 1",
    version_number: 1,
    status: opts?.status ?? "draft",
    manually_edited: opts?.manuallyEdited ?? false,
    last_modified: moved ? "rev-1" : "rev-0",
    can_undo: moved,
    can_redo: false,
    kind: "section" as const,
    key: "SE-3A",
    label: "SE Year 3 A",
    days: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
    day_numbers: [1, 2, 3, 4, 5],
    rows: [
      [
        { type: "time", code: "P1", label: "2:00-2:50" },
        moved
          ? { type: "empty", day: 1, start_block: "P1" }
          : { type: "session", day: 1, start_block: "P1", rowspan: 1, colspan: 1, entries: [dbEntry], lines: dbEntry.lines },
        moved
          ? { type: "session", day: 2, start_block: "P1", rowspan: 1, colspan: 1, entries: [dbEntry], lines: dbEntry.lines }
          : { type: "empty", day: 2, start_block: "P1" },
        { type: "session", day: 3, start_block: "P1", rowspan: 1, colspan: 1, entries: [osEntry], lines: osEntry.lines },
        { type: "empty", day: 4, start_block: "P1" },
        { type: "empty", day: 5, start_block: "P1" },
      ],
      [
        { type: "time", code: "P3", label: "3:50-4:30" },
        { type: "empty", day: 1, start_block: "P3" },
        { type: "empty", day: 2, start_block: "P3" },
        { type: "empty", day: 3, start_block: "P3" },
        { type: "empty", day: 4, start_block: "P3" },
        { type: "session", day: 5, start_block: "P3", rowspan: 1, colspan: 1, entries: [labEntry], lines: labEntry.lines },
      ],
    ],
    cells: [dbEntry, osEntry, labEntry],
  };
}

const FEASIBLE_FOR_DB_LEC = {
  version_id: 42,
  last_modified: "rev-0",
  locked: false,
  lock_reason: null,
  session_code: "SE-3A-DB-LEC",
  occurrence: 0,
  course_name: "Database Systems",
  session_type: "Lec",
  is_lab_pair: false,
  partner_session_code: null,
  is_combined: false,
  unit_description: null,
  has_any_valid_move: true,
  has_any_valid_swap: true,
  blocking_summary: [
    { kind: "teacher_clash", rule_label: "Instructor double-booked", count: 1 },
    { kind: "group_clash", rule_label: "Student group clash", count: 1 },
  ],
  slots: [
    {
      day: 1,
      day_name: "Monday",
      start_block: "P1",
      start_minute: 480,
      end_minute: 600,
      time_label: "2:00-3:45 EC",
      primary_start_block: "P1",
      partner_start_block: null,
      is_current: true,
      valid: true,
      valid_rooms: [
        {
          room_code: "NDA-1",
          room_display: "NDA-1",
          is_home_room: true,
          is_current_room: true,
          quality_delta: { idle_periods_delta: 0, long_days_delta: 0, room_changes_delta: 0, leaves_home_room: false, uses_home_room: true, summary: ["Home room"] },
        },
      ],
      blocking_reasons: [],
      swap_candidates: [],
    },
    {
      day: 2,
      day_name: "Tuesday",
      start_block: "P1",
      start_minute: 480,
      end_minute: 600,
      time_label: "2:00-3:45 EC",
      primary_start_block: "P1",
      partner_start_block: null,
      is_current: false,
      valid: true,
      valid_rooms: [
        {
          room_code: "NDA-1",
          room_display: "NDA-1",
          is_home_room: true,
          is_current_room: true,
          quality_delta: { idle_periods_delta: -1, long_days_delta: 0, room_changes_delta: 0, leaves_home_room: false, uses_home_room: true, summary: ["-1 idle period", "Home room"] },
        },
        {
          room_code: "NDA-2",
          room_display: "NDA-2",
          is_home_room: false,
          is_current_room: false,
          quality_delta: { idle_periods_delta: -1, long_days_delta: 0, room_changes_delta: 1, leaves_home_room: true, uses_home_room: false, summary: ["-1 idle period", "+1 room change", "Non-home room"] },
        },
      ],
      blocking_reasons: [],
      swap_candidates: [],
    },
    {
      day: 3,
      day_name: "Wednesday",
      start_block: "P1",
      start_minute: 480,
      end_minute: 600,
      time_label: "2:00-3:45 EC",
      primary_start_block: "P1",
      partner_start_block: null,
      is_current: false,
      valid: false,
      valid_rooms: [],
      blocking_reasons: [
        { kind: "group_clash", rule_label: "Student group clash", message: "SE-3A has Operating Systems then.", display_message: "SE-3A has Operating Systems then." },
      ],
      swap_candidates: [
        {
          session_code: "SE-3A-OS-LEC",
          occurrence: 0,
          day: 3,
          start: 480,
          end: 600,
          room_code: "NDA-2",
          course_name: "Operating Systems",
          session_type: "Lec",
          sections: ["SE Year 3 A"],
          day_name: "Wednesday",
          time_label: "2:00-3:45 EC",
          room_display: "NDA-2",
          quality_delta: { idle_periods_delta: 0, long_days_delta: 0, room_changes_delta: 0, leaves_home_room: false, uses_home_room: false, summary: ["No quality change"] },
        },
      ],
    },
    {
      day: 4,
      day_name: "Thursday",
      start_block: "P1",
      start_minute: 480,
      end_minute: 600,
      time_label: "2:00-3:45 EC",
      primary_start_block: "P1",
      partner_start_block: null,
      is_current: false,
      valid: false,
      valid_rooms: [],
      blocking_reasons: [
        { kind: "teacher_clash", rule_label: "Instructor double-booked", message: "Dr. Ada is teaching Algorithms (CS-2A) then.", display_message: "Dr. Ada is teaching Algorithms (CS-2A) then." },
      ],
      swap_candidates: [],
    },
  ],
  compute_ms: 14.2,
};

const FEASIBLE_FOR_LAB_PAIR = {
  version_id: 42,
  last_modified: "rev-0",
  locked: false,
  lock_reason: null,
  session_code: "SE-3A-DB-LAB-G1",
  occurrence: 0,
  course_name: "Database Lab",
  session_type: "Lab",
  is_lab_pair: true,
  partner_session_code: "SE-3A-DB-LAB-G2",
  is_combined: false,
  unit_description: "Moves G1 and G2 labs together (back-to-back in the same lab room)",
  has_any_valid_move: false,
  has_any_valid_swap: false,
  blocking_summary: [
    { kind: "lab_mix", rule_label: "Only one lab allowed per half-day", count: 4 },
    { kind: "room_clash", rule_label: "Room double-booked", count: 3 },
  ],
  slots: [],
  compute_ms: 11.4,
};

function makeVersion(opts?: {
  status?: "draft" | "published";
  manuallyEdited?: boolean;
  canUndo?: boolean;
  canRedo?: boolean;
  lastModified?: string;
  history?: Array<{ seq: number; op: string; summary: string; actor_id: number; timestamp: string; active: boolean }>;
}) {
  return {
    id: 42,
    term_id: 1,
    schedule_type: "class",
    version_number: 1,
    status: opts?.status ?? "draft",
    seed: 101,
    solver_status: "OPTIMAL",
    objective_value: 10,
    manually_edited: opts?.manuallyEdited ?? false,
    last_modified: opts?.lastModified ?? "rev-0",
    can_undo: opts?.canUndo ?? false,
    can_redo: opts?.canRedo ?? false,
    edit_history: opts?.history ?? [],
    published_at: null,
    metrics: { total_gaps: 0 },
    placements: [
      {
        session_code: "SE-3A-DB-LEC",
        occurrence: 0,
        day: 1,
        start: 480,
        end: 600,
        room_code: "NDA-1",
        course_name: "Database Systems",
        session_type: "Lec",
        sections: ["SE Year 3 A"],
        day_name: "Monday",
        time_label: "2:00-3:45 EC",
        room_display: "NDA-1",
      },
      {
        session_code: "SE-3A-OS-LEC",
        occurrence: 0,
        day: 3,
        start: 480,
        end: 600,
        room_code: "NDA-2",
        course_name: "Operating Systems",
        session_type: "Lec",
        sections: ["SE Year 3 A"],
        day_name: "Wednesday",
        time_label: "2:00-3:45 EC",
        room_display: "NDA-2",
      },
    ],
    violations: [],
  };
}

function makeRect(left: number, top: number, width: number, height: number): DOMRect {
  return {
    left,
    top,
    width,
    height,
    right: left + width,
    bottom: top + height,
    x: left,
    y: top,
    toJSON() {
      return {};
    },
  } as DOMRect;
}

function stubGridRects() {
  const rectMap: Record<string, DOMRect> = {
    "1:P1": makeRect(100, 100, 100, 60),
    "2:P1": makeRect(200, 100, 100, 60),
    "3:P1": makeRect(300, 100, 100, 60),
    "4:P1": makeRect(400, 100, 100, 60),
    "5:P1": makeRect(500, 100, 100, 60),
  };
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (
    this: HTMLElement
  ) {
    const slot = this.getAttribute("data-slot");
    if (slot && rectMap[slot]) return rectMap[slot];
    if (
      this.getAttribute("data-testid") === "grid-entry-SE-3A-DB-LEC-0" ||
      this.classList.contains("cell-course")
    ) {
      return rectMap["1:P1"];
    }
    return makeRect(0, 0, 100, 40);
  });
}

function fireDragStart(handle: HTMLElement, startX: number, startY: number, targetX: number, targetY: number) {
  fireEvent.mouseDown(handle, { clientX: startX, clientY: startY, button: 0 });
  fireEvent.mouseMove(document, { clientX: startX + 12, clientY: startY, button: 0 });
  fireEvent.mouseMove(document, { clientX: targetX, clientY: targetY, button: 0 });
}

function fireDragDrop(targetX: number, targetY: number) {
  fireEvent.mouseMove(document, { clientX: targetX, clientY: targetY, button: 0 });
  fireEvent.mouseUp(document, { clientX: targetX, clientY: targetY, button: 0 });
}

describe("W6: Drag-and-Drop Feasibility, Swaps, Keyboard Picker, Undo/Redo", () => {
  beforeEach(() => {
    setToken("test-token");
  });

  afterEach(() => {
    fireEvent.mouseUp(document);
    vi.restoreAllMocks();
    setToken(null);
  });

  it("highlights green, amber (swap), and red cells on drag start, drops on green, and allows undo", async () => {
    stubGridRects();
    let state = {
      moved: false,
      undone: false,
      rev: "rev-0",
      movePayload: null as Record<string, unknown> | null,
      undoCalls: 0,
      redoCalls: 0,
    };

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/42/resources")) {
        return new Response(JSON.stringify(RESOURCES), { status: 200 });
      }
      if (url.includes("/timetable/versions/42/grid")) {
        return new Response(
          JSON.stringify(
            makeGrid({ manuallyEdited: state.moved && !state.undone, movedToTue: state.moved && !state.undone })
          ),
          { status: 200 }
        );
      }
      if (url.includes("/feasible-moves")) {
        return new Response(JSON.stringify(FEASIBLE_FOR_DB_LEC), { status: 200 });
      }
      if (url.endsWith("/timetable/versions/42/move") && init?.method === "POST") {
        state.movePayload = JSON.parse(String(init.body));
        state.moved = true;
        state.undone = false;
        state.rev = "rev-1";
        return new Response(
          JSON.stringify({
            ok: true,
            version_id: 42,
            moved_pair: false,
            display_message: "Moved Database Systems (Lec, SE Year 3 A) to Tuesday, 2:00-3:45 EC in NDA-1 (0 violations).",
            last_modified: "rev-1",
            can_undo: true,
            can_redo: false,
            edit_history: [
              { seq: 1, op: "move", summary: "Moved Database Systems to Tuesday", actor_id: 1, timestamp: "2026-12-16T10:00:00Z", active: true },
            ],
            violation_kinds: [],
            violations: [],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/versions/42/undo") && init?.method === "POST") {
        state.undoCalls += 1;
        state.undone = true;
        state.rev = "rev-2";
        return new Response(
          JSON.stringify({
            ok: true,
            version_id: 42,
            display_message: "Undid: Moved Database Systems to Tuesday",
            last_modified: "rev-2",
            can_undo: false,
            can_redo: true,
            edit_history: [
              { seq: 1, op: "move", summary: "Moved Database Systems to Tuesday", actor_id: 1, timestamp: "2026-12-16T10:00:00Z", active: false },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/versions/42/redo") && init?.method === "POST") {
        state.redoCalls += 1;
        state.undone = false;
        state.rev = "rev-3";
        return new Response(
          JSON.stringify({
            ok: true,
            version_id: 42,
            display_message: "Redid: Moved Database Systems to Tuesday",
            last_modified: "rev-3",
            can_undo: true,
            can_redo: false,
            edit_history: [
              { seq: 1, op: "move", summary: "Moved Database Systems to Tuesday", actor_id: 1, timestamp: "2026-12-16T10:00:00Z", active: true },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/versions/42")) {
        const hist = state.moved
          ? [
              {
                seq: 1,
                op: "move",
                summary: "Moved Database Systems to Tuesday",
                actor_id: 1,
                timestamp: "2026-12-16T10:00:00Z",
                active: !state.undone,
              },
            ]
          : [];
        return new Response(
          JSON.stringify(
            makeVersion({
              manuallyEdited: state.moved && !state.undone,
              canUndo: state.moved && !state.undone,
              canRedo: state.moved && state.undone,
              lastModified: state.rev,
              history: hist,
            })
          ),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderViewer("42");

    const entryCard = await screen.findByTestId("grid-entry-SE-3A-DB-LEC-0");
    const dragHandle = within(entryCard).getByText("Database Systems");

    // Start drag (distance > 6px) and hover over Tuesday P1 (green)
    fireDragStart(dragHandle, 120, 120, 250, 120);

    // Verify all 3 highlight states render from server feasibility!
    await screen.findByTestId("drop-valid-2-P1");
    expect(screen.getByTestId("drop-valid-2-P1")).toHaveTextContent(/Home · NDA-1 · 1 more room/i);
    expect(screen.getByTestId("drop-valid-2-P1")).toHaveTextContent(/-1 idle period/i);
    expect(screen.getByTestId("drop-swap-3-P1")).toHaveTextContent(/Swap with Operating Systems/i);
    // Blocked cell stays visually quiet (non-color icon + sr-only/title reason, no red text wall)
    expect(screen.getByTestId("drop-blocked-4-P1")).toHaveAttribute(
      "data-block-reason",
      expect.stringMatching(/Instructor double-booked.*Dr\. Ada/i)
    );

    // Drop on green cell (Tuesday P1)
    fireDragDrop(250, 120);

    const toast = await screen.findByTestId("move-toast");
    expect(toast).toHaveTextContent(/Tuesday, 2:00-3:45 EC in NDA-1/i);
    expect(state.movePayload).toMatchObject({
      session_code: "SE-3A-DB-LEC",
      day: 2,
      start_block: "P1",
      room_code: "NDA-1",
      expected_last_modified: "rev-0",
    });

    // Toast offers inline room switcher & Undo button
    expect(within(toast).getByLabelText(/switch room for moved session/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByTestId("manually-edited-badge")).toBeInTheDocument();
    });

    // Click Undo inside toast -> calls POST /undo
    await user.click(within(toast).getByTestId("toast-undo-btn"));
    await waitFor(() => {
      expect(state.undoCalls).toBe(1);
    });

    // Click Redo in header -> calls POST /redo
    await waitFor(() => {
      expect(screen.getByTestId("redo-btn")).not.toBeDisabled();
    });
    await user.click(screen.getByTestId("redo-btn"));
    await waitFor(() => {
      expect(state.redoCalls).toBe(1);
    });
  });

  it("cancels blocked drop on a red cell with the plain-language reason without calling /move", async () => {
    stubGridRects();
    let moveCalls = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/42/resources")) {
        return new Response(JSON.stringify(RESOURCES), { status: 200 });
      }
      if (url.includes("/timetable/versions/42/grid")) {
        return new Response(JSON.stringify(makeGrid()), { status: 200 });
      }
      if (url.includes("/feasible-moves")) {
        return new Response(JSON.stringify(FEASIBLE_FOR_DB_LEC), { status: 200 });
      }
      if (url.endsWith("/timetable/versions/42/move") && init?.method === "POST") {
        moveCalls += 1;
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      if (url.endsWith("/timetable/versions/42")) {
        return new Response(JSON.stringify(makeVersion()), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    renderViewer("42");
    const entryCard = await screen.findByTestId("grid-entry-SE-3A-DB-LEC-0");
    const dragHandle = within(entryCard).getByText("Database Systems");

    fireDragStart(dragHandle, 120, 120, 450, 120);
    await screen.findByTestId("drop-blocked-4-P1");
    // Drop on Thursday P1 (red blocked cell)
    fireDragDrop(450, 120);

    const notice = await screen.findByTestId("drop-cancelled-notice");
    expect(notice).toHaveTextContent(/Instructor double-booked/i);
    expect(notice).toHaveTextContent(/Dr\. Ada is teaching Algorithms/i);
    expect(moveCalls).toBe(0);
  });

  it("drops onto an amber swap cell and calls POST /swap", async () => {
    stubGridRects();
    let swapPayload: Record<string, unknown> | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/42/resources")) {
        return new Response(JSON.stringify(RESOURCES), { status: 200 });
      }
      if (url.includes("/timetable/versions/42/grid")) {
        return new Response(JSON.stringify(makeGrid()), { status: 200 });
      }
      if (url.includes("/feasible-moves")) {
        return new Response(JSON.stringify(FEASIBLE_FOR_DB_LEC), { status: 200 });
      }
      if (url.endsWith("/timetable/versions/42/swap") && init?.method === "POST") {
        swapPayload = JSON.parse(String(init.body));
        return new Response(
          JSON.stringify({
            ok: true,
            version_id: 42,
            display_message: "Swapped Database Systems and Operating Systems (0 violations).",
            last_modified: "rev-1",
            can_undo: true,
            can_redo: false,
            violation_kinds: [],
            violations: [],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/versions/42")) {
        return new Response(JSON.stringify(makeVersion()), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    renderViewer("42");
    const entryCard = await screen.findByTestId("grid-entry-SE-3A-DB-LEC-0");
    const dragHandle = within(entryCard).getByText("Database Systems");

    fireDragStart(dragHandle, 120, 120, 350, 120);
    await screen.findByTestId("drop-swap-3-P1");
    // Drop on Wednesday P1 (amber swap cell)
    fireDragDrop(350, 120);

    await waitFor(() => {
      expect(swapPayload).toMatchObject({
        first_session_code: "SE-3A-DB-LEC",
        second_session_code: "SE-3A-OS-LEC",
        expected_last_modified: "rev-0",
      });
    });
    expect(await screen.findByTestId("move-toast")).toHaveTextContent(
      /Swapped Database Systems and Operating Systems/i
    );
  });

  it("supports keyboard Move to... picker with room choice, swaps, and lab-pair empty-destination summary", async () => {
    let movePayload: Record<string, unknown> | null = null;
    let swapPayload: Record<string, unknown> | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/42/resources")) {
        return new Response(JSON.stringify(RESOURCES), { status: 200 });
      }
      if (url.includes("/timetable/versions/42/grid")) {
        return new Response(JSON.stringify(makeGrid()), { status: 200 });
      }
      if (url.includes("SE-3A-DB-LAB-G1") && url.includes("/feasible-moves")) {
        return new Response(JSON.stringify(FEASIBLE_FOR_LAB_PAIR), { status: 200 });
      }
      if (url.includes("/feasible-moves")) {
        return new Response(JSON.stringify(FEASIBLE_FOR_DB_LEC), { status: 200 });
      }
      if (url.endsWith("/timetable/versions/42/move") && init?.method === "POST") {
        movePayload = JSON.parse(String(init.body));
        return new Response(
          JSON.stringify({
            ok: true,
            version_id: 42,
            display_message: "Moved Database Systems to Tuesday, 2:00-3:45 EC in NDA-2 (0 violations).",
            last_modified: "rev-1",
            can_undo: true,
            can_redo: false,
            violation_kinds: [],
            violations: [],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/versions/42/swap") && init?.method === "POST") {
        swapPayload = JSON.parse(String(init.body));
        return new Response(
          JSON.stringify({
            ok: true,
            version_id: 42,
            display_message: "Swapped Database Systems and Operating Systems (0 violations).",
            last_modified: "rev-2",
            can_undo: true,
            can_redo: false,
            violation_kinds: [],
            violations: [],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/versions/42")) {
        return new Response(JSON.stringify(makeVersion()), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderViewer("42");

    // 1. Open Move to... picker for lecture, pick second valid room NDA-2, click Move here
    const moveBtn = await screen.findByTestId("move-to-btn-SE-3A-DB-LEC-0");
    await user.click(moveBtn);

    const modal = await screen.findByTestId("move-picker-modal");
    const tueRow = await within(modal).findByTestId("picker-slot-2-P1");
    const roomSelect = within(tueRow).getByRole("combobox");
    await user.selectOptions(roomSelect, "NDA-2");
    await user.click(within(tueRow).getByRole("button", { name: /move here/i }));

    await waitFor(() => {
      expect(movePayload).toMatchObject({
        session_code: "SE-3A-DB-LEC",
        day: 2,
        start_block: "P1",
        room_code: "NDA-2",
      });
    });

    // 2. Open Move to... picker again and click Swap with Operating Systems
    await user.click(screen.getByTestId("move-to-btn-SE-3A-DB-LEC-0"));
    const modal2 = await screen.findByTestId("move-picker-modal");
    const swapRow = await within(modal2).findByTestId("picker-swap-SE-3A-OS-LEC");
    await user.click(within(swapRow).getByRole("button", { name: /swap/i }));

    await waitFor(() => {
      expect(swapPayload).toMatchObject({
        first_session_code: "SE-3A-DB-LEC",
        second_session_code: "SE-3A-OS-LEC",
      });
    });

    // 3. Open Move to... picker on Lab Pair with 0 valid moves -> shows lab-pair banner & blocking summary
    await user.click(screen.getByTestId("move-to-btn-SE-3A-DB-LAB-G1-0"));
    const modal3 = await screen.findByTestId("move-picker-modal");
    expect(await within(modal3).findByText(/Moves G1 and G2 labs together/i)).toBeInTheDocument();
    expect(within(modal3).getByText(/No valid direct destination available/i)).toBeInTheDocument();
    expect(within(modal3).getByText(/Only one lab allowed per half-day \(4\)/i)).toBeInTheDocument();

    // 4. Verify Manual Adjust uses a <select> for Target Room (no free-typed input)
    await user.click(within(modal3).getByRole("button", { name: /cancel/i }));
    const moveRoomEl = screen.getByLabelText(/target room/i);
    expect(moveRoomEl.tagName).toBe("SELECT");
  });

  it("locks drag-and-drop and manual edits when a version is published", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/42/resources")) {
        return new Response(JSON.stringify(RESOURCES), { status: 200 });
      }
      if (url.includes("/timetable/versions/42/grid")) {
        return new Response(JSON.stringify(makeGrid({ status: "published" })), { status: 200 });
      }
      if (url.endsWith("/timetable/versions/42")) {
        return new Response(JSON.stringify(makeVersion({ status: "published", canUndo: true })), {
          status: 200,
        });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    renderViewer("42");

    expect(await screen.findByTestId("published-lock-banner")).toHaveTextContent(
      /Published timetable is locked.*Unpublish/i
    );
    expect(screen.getByTestId("undo-btn")).toBeDisabled();
    expect(screen.queryByTestId("move-to-btn-SE-3A-DB-LEC-0")).not.toBeInTheDocument();
  });

  it("shows a visible note when manual edit history has been trimmed to 100 entries", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/42/resources")) {
        return new Response(JSON.stringify(RESOURCES), { status: 200 });
      }
      if (url.includes("/timetable/versions/42/grid")) {
        return new Response(JSON.stringify(makeGrid({ manuallyEdited: true })), { status: 200 });
      }
      if (url.endsWith("/timetable/versions/42")) {
        return new Response(
          JSON.stringify({
            ...makeVersion({
              manuallyEdited: true,
              canUndo: true,
              history: [
                {
                  seq: 6,
                  op: "move",
                  summary: "Moved Database Systems to Tuesday",
                  actor_id: 1,
                  timestamp: "2026-12-16T10:00:00Z",
                  active: true,
                },
              ],
            }),
            history_limit: 100,
            history_trimmed: true,
            trimmed_count: 5,
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    renderViewer("42");

    const note = await screen.findByTestId("history-trimmed-note");
    expect(note).toHaveTextContent(/most recent 100 manual edits/i);
    expect(note).toHaveTextContent(/5 older edits trimmed/i);
  });
});
