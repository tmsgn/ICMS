import React from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  buildRoomDisplayMap,
  formatRoomDisplayName,
  formatRoomOptionLabel,
  getDuplicateRoomDisplayNames,
  resolveRoomDisplayLabel,
} from "../utils/roomDisplay";
import { ExamMoveModal } from "../components/ExamMoveModal";
import { ExamHallsPanel } from "../components/exam/ExamHallsPanel";
import { VersionViewerPage } from "../pages/VersionViewerPage";
import { PublicTimetablePage } from "../pages/PublicTimetablePage";
import { PublicExamPage } from "../pages/PublicExamPage";
import { setToken } from "../api/client";
import { AuthProvider } from "../auth/AuthContext";

function renderWithQuery(ui: React.ReactElement, initialEntry = "/") {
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

const DUPLICATE_TERM_ROOMS = [
  {
    id: 1,
    key: "DBL-1",
    code: "DBL-1",
    display_name: "Database Lab",
    building: "Block A",
    room_type: "lab",
    room_types: ["lab"],
    capacity: 40,
  },
  {
    id: 2,
    key: "DBL-2",
    code: "DBL-2",
    display_name: "Database Lab",
    building: "Block A",
    room_type: "lab",
    room_types: ["lab"],
    capacity: 40,
  },
  {
    id: 3,
    key: "KDU-1",
    code: "KDU-1",
    display_name: "Korea Dual-Use Lab",
    building: "Block K",
    room_type: "lab",
    room_types: ["lab"],
    capacity: 50,
  },
  {
    id: 4,
    key: "NDA-5",
    code: "NDA-5",
    display_name: "NDA-5",
    building: "Main",
    room_type: "lecture_hall",
    room_types: ["lecture_hall"],
    capacity: 80,
  },
];

describe("W14: Duplicate room display name disambiguation", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    setToken("officer-token");
    vi.restoreAllMocks();
  });

  it("formats duplicate display names with (${code}) and keeps unique/code-equal names clean", () => {
    const rooms = [
      { code: "DBL-1", display_name: "Database Lab" },
      { code: "DBL-2", display_name: "database lab" }, // case-insensitive duplicate
      { code: "KDU-1", display_name: "Korea Dual-Use Lab" },
      { code: "NDA-5", display_name: "NDA-5" },
      { code: "EMPTY-1", display_name: "" },
      { code: "NULL-1", display_name: null },
      { code: "CMP-1", display_name: "Computer Lab (CMP-1)" },
      { code: "CMP-2", display_name: "Computer Lab (CMP-1)" }, // already contains CMP-1
    ];

    const dupes = getDuplicateRoomDisplayNames(rooms);
    expect(dupes.has("database lab")).toBe(true);
    expect(dupes.has("korea dual-use lab")).toBe(false);
    expect(dupes.has("nda-5")).toBe(false);

    const map = buildRoomDisplayMap(rooms);
    expect(map.get("DBL-1")).toBe("Database Lab (DBL-1)");
    expect(map.get("DBL-2")).toBe("database lab (DBL-2)");
    expect(map.get("KDU-1")).toBe("Korea Dual-Use Lab");
    expect(map.get("NDA-5")).toBe("NDA-5");
    expect(map.get("EMPTY-1")).toBe("EMPTY-1");
    expect(map.get("NULL-1")).toBe("NULL-1");
    // Does not double-append code when display_name already contains code
    expect(map.get("CMP-1")).toBe("Computer Lab (CMP-1)");
    expect(map.get("CMP-2")).toBe("Computer Lab (CMP-1) (CMP-2)");

    expect(formatRoomDisplayName("DBL-1", "Database Lab", dupes)).toBe("Database Lab (DBL-1)");
    expect(formatRoomDisplayName("KDU-1", "Korea Dual-Use Lab", dupes)).toBe("Korea Dual-Use Lab");
    expect(formatRoomDisplayName("NDA-5", "NDA-5", dupes)).toBe("NDA-5");

    expect(formatRoomOptionLabel("DBL-1", "Database Lab (DBL-1)")).toBe("Database Lab (DBL-1)");
    expect(formatRoomOptionLabel("KDU-1", "Korea Dual-Use Lab")).toBe("KDU-1 — Korea Dual-Use Lab");
    expect(formatRoomOptionLabel("NDA-5", "NDA-5")).toBe("NDA-5");

    expect(resolveRoomDisplayLabel("DBL-1", "Database Lab", map)).toBe("Database Lab (DBL-1)");
    expect(resolveRoomDisplayLabel("DBL-2", "Database Lab (DBL-2)", map)).toBe("Database Lab (DBL-2)");
  });

  it("ExamMoveModal disambiguates duplicate rooms in Room dropdown, current room badge, and swap list", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/terms/7/rooms")) {
        return new Response(JSON.stringify(DUPLICATE_TERM_ROOMS), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderWithQuery(
      <ExamMoveModal
        versionId={10}
        termId={7}
        exam={{
          exam_code: "EX-1",
          course_code: "CS301",
          course_name: "Database Systems",
          section_codes: ["CS-3A"],
          day: "10/06/2018",
          slot_code: "AM",
          slot_label: "2:30 AM EC",
          room_code: "DBL-1",
        }}
        allPlacements={[
          {
            exam_code: "EX-1",
            course_code: "CS301",
            course_name: "Database Systems",
            section_codes: ["CS-3A"],
            day: "10/06/2018",
            slot_code: "AM",
            slot_label: "2:30 AM EC",
            room_code: "DBL-1",
          },
          {
            exam_code: "EX-2",
            course_code: "CS302",
            course_name: "Distributed DB",
            section_codes: ["CS-3B"],
            day: "11/06/2018",
            slot_code: "PM",
            slot_label: "8:00 PM EC",
            room_code: "DBL-2",
          },
        ]}
        examDays={["10/06/2018", "11/06/2018"]}
        examSlots={[
          { code: "AM", label: "2:30 AM EC", order: 0 },
          { code: "PM", label: "8:00 PM EC", order: 1 },
        ]}
        onClose={() => {}}
        onSuccess={() => {}}
      />
    );

    const roomSelect = await screen.findByLabelText(/^room$/i);
    expect(
      await within(roomSelect).findByRole("option", { name: "Database Lab (DBL-1) (cap 40)" })
    ).toBeInTheDocument();
    expect(
      within(roomSelect).getByRole("option", { name: "Database Lab (DBL-2) (cap 40)" })
    ).toBeInTheDocument();
    expect(
      within(roomSelect).getByRole("option", { name: "KDU-1 — Korea Dual-Use Lab (cap 50)" })
    ).toBeInTheDocument();
    expect(
      within(roomSelect).getByRole("option", { name: "NDA-5 (cap 80)" })
    ).toBeInTheDocument();

    expect(screen.getByTestId("exam-current-room")).toHaveTextContent("Database Lab (DBL-1)");

    await user.click(screen.getByRole("tab", { name: /swap with another exam/i }));
    expect(screen.getByText(/Database Lab \(DBL-2\)/)).toBeInTheDocument();
  });

  it("ExamHallsPanel shows disambiguated names for duplicate rooms and keeps unique/code-equal names clean", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/terms/7/rooms")) {
        return new Response(JSON.stringify(DUPLICATE_TERM_ROOMS), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    renderWithQuery(<ExamHallsPanel termId={7} />);

    expect(await screen.findByText("Database Lab (DBL-1)")).toBeInTheDocument();
    expect(screen.getByText("Database Lab (DBL-2)")).toBeInTheDocument();
    expect(screen.getByText("Korea Dual-Use Lab")).toBeInTheDocument();
    // NDA-5 should appear once (as its code), not duplicated underneath as a subtitle
    expect(screen.getAllByText("NDA-5")).toHaveLength(1);
  });

  it("VersionViewerPage disambiguates duplicate rooms in By Room selector, grid, Manual Adjust Target Room, and Move-to picker", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/timetable/versions/88/resources")) {
        return new Response(
          JSON.stringify({
            version_id: 88,
            term_id: 7,
            sections: [
              { key: "CS-3A", code: "CS-3A", display_name: "CS Year 3 A", department: "CS", program: "BSc CS", year: 3 },
            ],
            teachers: [{ key: "Inst 1", name: "Instructor 1", title: "Dr." }],
            rooms: DUPLICATE_TERM_ROOMS,
          }),
          { status: 200 }
        );
      }
      if (url.includes("/timetable/versions/88/grid")) {
        return new Response(
          JSON.stringify({
            version_id: 88,
            term_id: 7,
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
                  lines: ["Database Lab", "Lab", "Instructor 1", "DBL-1"],
                  entries: [
                    {
                      session_code: "CS-3A-DBLAB",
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
                      course_name: "Database Lab Course",
                      session_type: "Lab",
                      group: "G1",
                      teachers: ["Instructor 1"],
                      sections: ["CS Year 3 A"],
                      section_codes: ["CS-3A"],
                      room: "DBL-1",
                      room_display: "Database Lab",
                      lines: ["Database Lab Course", "Lab", "Instructor 1", "DBL-1"],
                      manually_edited: false,
                    },
                  ],
                },
                { type: "empty" },
                { type: "empty" },
                { type: "empty" },
                { type: "empty" },
              ],
            ],
            cells: [],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/feasible-moves")) {
        return new Response(
          JSON.stringify({
            version_id: 88,
            session_code: "CS-3A-DBLAB",
            occurrence: 0,
            last_modified: "2026-12-25T00:00:00Z",
            locked: false,
            lock_reason: null,
            unit_description: null,
            has_any_valid_move: true,
            has_any_valid_swap: false,
            blocking_summary: [],
            slots: [
              {
                day: 2,
                day_name: "Tuesday",
                start_block: "P1",
                primary_start_block: "P1",
                partner_start_block: null,
                time_label: "2:00-3:45 EC",
                is_current: false,
                valid: true,
                valid_rooms: [
                  {
                    room_code: "DBL-1",
                    room_display: "Database Lab",
                    is_home_room: true,
                    is_current_room: false,
                    quality_delta: { summary: ["Home room"] },
                  },
                  {
                    room_code: "DBL-2",
                    room_display: "Database Lab",
                    is_home_room: false,
                    is_current_room: false,
                    quality_delta: { summary: ["Non-home room"] },
                  },
                ],
                swap_candidates: [],
                blocking_reasons: [],
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/timetable/versions/88")) {
        return new Response(
          JSON.stringify({
            id: 88,
            term_id: 7,
            schedule_type: "class",
            version_number: 1,
            status: "draft",
            seed: 101,
            solver_status: "OPTIMAL",
            objective_value: 0,
            manually_edited: false,
            published_at: null,
            last_modified: "2026-12-25T00:00:00Z",
            metrics: {},
            violations: [],
            placements: [
              {
                session_code: "CS-3A-DBLAB",
                occurrence: 0,
                day: 1,
                start: 480,
                end: 600,
                room_code: "DBL-1",
                course_name: "Database Lab Course",
                session_type: "Lab",
                group: "G1",
                sections: ["CS Year 3 A"],
                day_name: "Monday",
                time_label: "2:00-3:45 EC",
                room_display: "Database Lab",
                display_label: "Database Lab Course (Lab G1 · CS Year 3 A · Monday, 2:00-3:45 EC · Database Lab)",
              },
            ],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const user = userEvent.setup();
    renderWithQuery(
      <Routes>
        <Route path="/staff/timetable/versions/:versionId" element={<VersionViewerPage />} />
      </Routes>,
      "/staff/timetable/versions/88"
    );

    // 1. Grid cell preserves/resolves disambiguated room label
    const entry = await screen.findByTestId("grid-entry-CS-3A-DBLAB-0");
    expect(entry).toHaveTextContent("Database Lab (DBL-1)");

    // 2. Manual Adjust Target Room dropdown shows disambiguated labels
    const targetRoomSelect = screen.getByLabelText(/target room/i);
    expect(
      within(targetRoomSelect).getByRole("option", { name: "Database Lab (DBL-1)" })
    ).toBeInTheDocument();
    expect(
      within(targetRoomSelect).getByRole("option", { name: "Database Lab (DBL-2)" })
    ).toBeInTheDocument();
    expect(
      within(targetRoomSelect).getByRole("option", { name: "KDU-1 — Korea Dual-Use Lab" })
    ).toBeInTheDocument();
    expect(
      within(targetRoomSelect).getByRole("option", { name: "NDA-5" })
    ).toBeInTheDocument();

    // 3. By Room selector dropdown disambiguates duplicate names
    await user.click(screen.getByRole("tab", { name: /by room/i }));
    const roomPicker = await screen.findByLabelText(/^room \(4\)$/i);
    expect(
      within(roomPicker).getByRole("option", { name: /Database Lab \(DBL-1\) \(Lab, cap 40\)/ })
    ).toBeInTheDocument();
    expect(
      within(roomPicker).getByRole("option", { name: /Database Lab \(DBL-2\) \(Lab, cap 40\)/ })
    ).toBeInTheDocument();
    expect(
      within(roomPicker).getByRole("option", { name: /KDU-1 — Korea Dual-Use Lab \(Lab, cap 50\)/ })
    ).toBeInTheDocument();
    expect(
      within(roomPicker).getByRole("option", { name: /NDA-5 \(Lecture Hall, cap 80\)/ })
    ).toBeInTheDocument();

    // 4. Move-to Picker modal disambiguates valid room options
    await user.click(screen.getByRole("tab", { name: /by section/i }));
    await user.click(await screen.findByTestId("move-to-btn-CS-3A-DBLAB-0"));
    const modal = await screen.findByTestId("move-picker-modal");
    expect(modal).toHaveTextContent("Database Lab (DBL-1)");
    const modalSelect = await within(modal).findByLabelText(/Room for Tuesday/i);
    expect(
      within(modalSelect).getByRole("option", { name: "Database Lab (DBL-1) (Home)" })
    ).toBeInTheDocument();
    expect(
      within(modalSelect).getByRole("option", { name: "Database Lab (DBL-2)" })
    ).toBeInTheDocument();
  });

  it("PublicTimetablePage and PublicExamPage display disambiguated room names verbatim without truncation", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/public/timetable/exams/departments/CS/sections/CS-3A")) {
        return new Response(
          JSON.stringify({
            faculty: { code: "COMP", name: "Faculty of Computing" },
            department: { code: "CS", name: "Computer Science" },
            section: { code: "CS-3A", display_name: "CS Year 3 A", year: 3, program: "BSc" },
            term_name: "2019 EC Semester I",
            published_at: "2026-12-01T10:00:00Z",
            exams: [
              {
                date: "2026-12-10",
                date_display: "1 Tahsas 2019",
                weekday: "Thursday",
                time: "2:30 EC",
                course_code: "CS301",
                course_title: "Database Systems",
                room: "Database Lab (DBL-2)",
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/public/timetable/exams/faculties")) {
        return new Response(JSON.stringify([{ code: "COMP", name: "Faculty of Computing" }]), { status: 200 });
      }
      if (url.includes("/public/timetable/exams/departments")) {
        return new Response(
          JSON.stringify([
            {
              code: "CS",
              name: "Computer Science",
              sections: [{ code: "CS-3A", display_name: "CS Year 3 A", year: 3, program: "BSc" }],
            },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/public/timetable/departments/CS/sections/CS-3A")) {
        return new Response(
          JSON.stringify({
            faculty: { code: "COMP", name: "Faculty of Computing" },
            department: { code: "CS", name: "Computer Science" },
            section: { code: "CS-3A", display_name: "CS Year 3 A", year: 3, program: "BSc" },
            term_name: "2019 EC Semester I",
            published_at: "2026-12-01T10:00:00Z",
            days: ["Monday"],
            rows: [
              [
                { type: "time", label: "2:00-2:50" },
                {
                  type: "session",
                  rowspan: 1,
                  colspan: 1,
                  lines: ["Database Lab Course", "Lab", "Instructor 1", "Database Lab (DBL-1)"],
                },
              ],
            ],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/public/timetable/faculties")) {
        return new Response(JSON.stringify([{ code: "COMP", name: "Faculty of Computing" }]), { status: 200 });
      }
      if (url.includes("/public/timetable/departments")) {
        return new Response(
          JSON.stringify([
            {
              code: "CS",
              name: "Computer Science",
              sections: [{ code: "CS-3A", display_name: "CS Year 3 A", year: 3, program: "BSc" }],
            },
          ]),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const first = renderWithQuery(<PublicTimetablePage />, "/timetable");
    const classCard = await screen.findByTestId("public-timetable-card");
    expect(classCard).toHaveTextContent("Database Lab (DBL-1)");
    first.unmount();

    renderWithQuery(<PublicExamPage />, "/exams");
    const examCard = await screen.findByTestId("public-exam-card");
    expect(examCard).toHaveTextContent("Database Lab (DBL-2)");
  });
});
