import React from "react";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { setToken } from "../api/client";
import { DormCyclesPage } from "../pages/dorm/DormCyclesPage";
import { DormReviewPage } from "../pages/dorm/DormReviewPage";
import { is, json, mockFetch, renderPage } from "./dormTestUtils";

const SETTINGS = { batch_order: [], department_order: [], fresh_block_per_batch: true, allow_batch_overflow: true };

function cycle(over: Record<string, unknown> = {}) {
  return {
    id: 7, name: "2019 Sem 1", academic_year: "2019", semester: "1", status: "generated", settings: SETTINGS,
    student_count: 5, regular_count: 5, excluded_count: 0, placed_count: 3, last_run_at: "2027-01-01T10:00:00",
    settings_changed_since_run: false, approved_at: null, published_at: null, ...over,
  };
}

const student = (id: number, dept = "SE") => ({
  cycle_student_id: id, student_id: `BDU160000${id}`, full_name: `Student ${id}`, sex: "M", department: dept, batch: "2016",
});

function view(over: { violations?: number; warnings?: number; unplaced?: number; status?: string; changed?: boolean } = {}) {
  const violations = Array.from({ length: over.violations ?? 0 }, (_, i) => ({
    code: "unavailable_bed", message: `Bed problem ${i + 1}`, room_id: 11, bed_id: 101,
  }));
  const warnings = Array.from({ length: over.warnings ?? 0 }, (_, i) => ({
    code: "mixed_department", message: `Warning ${i + 1}`, room_id: 11, count: 2,
  }));
  return {
    cycle: cycle({ status: over.status ?? "generated", settings_changed_since_run: over.changed ?? false }),
    summary: { students: 5, placed: 3, unplaced: over.unplaced ?? 0, violations: violations.length, warnings: warnings.length },
    violations,
    warnings,
    blocks: [
      {
        id: 1, code: "M1", name: "M1", sex: "M", is_active: true,
        rooms: [
          {
            id: 11, code: "101", floor: null, capacity: 3, is_available: true, usable_beds: 3, assigned: 2,
            departments: ["CS", "SE"], batches: ["2016"], basis_set: ["department_mix"],
            beds: [
              { id: 101, label: "1", status: "assigned", basis: "grouped", student: student(1), verification: null },
              { id: 102, label: "2", status: "assigned", basis: "grouped", student: student(2, "CS"), verification: null },
              { id: 103, label: "3", status: "vacant", basis: null, student: null, verification: null },
            ],
          },
        ],
      },
      {
        id: 2, code: "M2", name: "M2", sex: "M", is_active: true,
        rooms: [
          {
            id: 21, code: "201", floor: null, capacity: 2, is_available: true, usable_beds: 2, assigned: 1,
            departments: ["SE"], batches: ["2016"], basis_set: ["grouped"],
            beds: [
              { id: 201, label: "1", status: "assigned", basis: "grouped", student: student(3), verification: null },
              { id: 202, label: "2", status: "vacant", basis: null, student: null, verification: null },
            ],
          },
        ],
      },
    ],
  };
}

function reviewHandler(v: ReturnType<typeof view>, extra?: (url: string, init: RequestInit | undefined) => Response | undefined) {
  return (url: string, init: RequestInit | undefined) => {
    const e = extra?.(url, init);
    if (e) return e;
    if (is(url, init, "GET", "/dorm/cycles/7/allocation")) return json(v);
    if (is(url, init, "GET", "/dorm/cycles/7/unplaced")) return json([]);
    if (is(url, init, "GET", "/dorm/cycles/7/verification-progress")) return json([]);
    return undefined;
  };
}

const renderReview = () => renderPage(<DormReviewPage />, "/staff/dorm/cycles/7", "/staff/dorm/cycles/:cycleId");

describe("D2: dorm cycles and allocation review", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    vi.restoreAllMocks();
    setToken("token");
  });

  it("summary line shows counts", async () => {
    mockFetch(reviewHandler(view({ violations: 1, warnings: 2, unplaced: 3 })));
    renderReview();
    expect(await screen.findByText("1 hard-rule violations · 2 warnings · 3 unplaced")).toBeInTheDocument();
    expect(screen.getByText("Bed problem 1")).toBeInTheDocument();
    const row = screen.getByTestId("room-row-11");
    expect(within(row).getByText("CS, SE")).toBeInTheDocument();
    expect(within(row).getByText("2 / 3")).toBeInTheDocument();
  });

  it("settings changed since the last run is flagged", async () => {
    mockFetch(reviewHandler(view({ changed: true })));
    renderReview();
    expect(await screen.findByText(/settings changed since the last run/i)).toBeInTheDocument();
  });

  it("block filter narrows the table", async () => {
    mockFetch(reviewHandler(view()));
    const user = userEvent.setup();
    renderReview();
    await screen.findByTestId("room-row-11");
    await user.selectOptions(screen.getByLabelText(/block/i), "2");
    expect(screen.queryByTestId("room-row-11")).toBeNull();
    expect(screen.getByTestId("room-row-21")).toBeInTheDocument();
  });

  it("approve disabled while violations exist", async () => {
    mockFetch(reviewHandler(view({ violations: 2 })));
    renderReview();
    const approve = await screen.findByRole("button", { name: /^approve$/i });
    expect(approve).toBeDisabled();
    expect(approve).toHaveAttribute("title", "Fix the 2 hard-rule violations first.");
  });

  it("approve works on a clean cycle", async () => {
    const { calls } = mockFetch(reviewHandler(view(), (url, init) =>
      is(url, init, "POST", "/dorm/cycles/7/approve") ? json(cycle({ status: "approved" })) : undefined));
    const user = userEvent.setup();
    renderReview();
    await user.click(await screen.findByRole("button", { name: /^approve$/i }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/dorm/cycles/7/approve"))).toBe(true));
  });

  it("publish conflict asks to close previous and retries", async () => {
    const { calls } = mockFetch(reviewHandler(view({ status: "approved" }), (url, init) => {
      if (is(url, init, "POST", "/dorm/cycles/7/publish")) {
        return url.includes("close_previous=true")
          ? json(cycle({ status: "published" }))
          : json({ detail: "Cycle 'Old cycle' is published; confirm closing it first." }, 409);
      }
      return undefined;
    }));
    const user = userEvent.setup();
    renderReview();
    await user.click(await screen.findByRole("button", { name: /^publish$/i }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Cycle 'Old cycle' is published; confirm closing it first.");
    await user.click(within(dialog).getByRole("button", { name: /close it and publish/i }));
    await waitFor(() => expect(calls.some((c) => c.url.includes("/publish?close_previous=true"))).toBe(true));
  });

  it("move refusal message is shown", async () => {
    mockFetch(reviewHandler(view(), (url, init) =>
      is(url, init, "POST", "/dorm/cycles/7/move") ? json({ detail: "Bed is already taken." }, 409) : undefined));
    const user = userEvent.setup();
    renderReview();
    await user.click(await screen.findByRole("button", { name: /open room 101/i }));
    const panel = screen.getByTestId("room-panel");
    await user.click(within(panel).getByRole("button", { name: /move student 1/i }));
    await user.selectOptions(within(panel).getByLabelText(/move to bed/i), "202");
    await user.click(within(panel).getByRole("button", { name: /^move$/i }));
    expect(await within(panel).findByText("Bed is already taken.")).toBeInTheDocument();
  });

  it("unassign and assign from the unplaced list", async () => {
    const unplaced = [{ cycle_student_id: 9, student_id: "BDU1600009", full_name: "Left Out", sex: "M",
                        batch: "2016", department: "SE", reason: "No free bed in male blocks (batch 2016)" }];
    const { calls } = mockFetch((url, init) => {
      if (is(url, init, "GET", "/dorm/cycles/7/unplaced")) return json(unplaced);
      if (is(url, init, "POST", "/dorm/cycles/7/assign")) return json(view());
      if (is(url, init, "POST", "/dorm/cycles/7/unassign")) return json(view());
      return reviewHandler(view({ unplaced: 1 }))(url, init);
    });
    const user = userEvent.setup();
    renderReview();
    expect(await screen.findByText("No free bed in male blocks (batch 2016)")).toBeInTheDocument();
    const row = screen.getByTestId("unplaced-9");
    await user.selectOptions(within(row).getByLabelText(/bed for left out/i), "103");
    await user.click(within(row).getByRole("button", { name: /assign/i }));
    await waitFor(() => {
      const sent = calls.find((c) => c.url.endsWith("/assign"));
      expect(sent?.body).toEqual({ cycle_student_id: 9, bed_id: 103 });
    });
    await user.click(screen.getByRole("button", { name: /open room 101/i }));
    await user.click(within(screen.getByTestId("room-panel")).getByRole("button", { name: /unassign student 1/i }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/unassign"))).toBe(true));
  });

  it("manual actions are hidden once approved", async () => {
    mockFetch(reviewHandler(view({ status: "approved" })));
    const user = userEvent.setup();
    renderReview();
    await user.click(await screen.findByRole("button", { name: /open room 101/i }));
    expect(within(screen.getByTestId("room-panel")).queryByRole("button", { name: /move student 1/i })).toBeNull();
    expect(screen.getByRole("button", { name: /reopen/i })).toBeInTheDocument();
  });

  it("student re-upload warns about clearing allocation", async () => {
    const { calls } = mockFetch((url, init) => {
      if (is(url, init, "GET", "/dorm/cycles")) return json([cycle()]);
      if (is(url, init, "GET", "/dorm/cycles/7/students")) return json([]);
      if (is(url, init, "POST", "/dorm/cycles/7/students/import/preview")) {
        return json({ batch_id: 4, filename: "s.xlsx", status: "preview", counts: { total_rows: 2, valid_rows: 2 },
                      errors: [], duplicates: [], changed_values: [], resets_allocation: true });
      }
      if (is(url, init, "POST", "/dorm/cycles/7/students/import/4/confirm")) {
        return json({ batch_id: 4, status: "committed", counts: { students: 2, regular: 2, excluded: 0, allocation_cleared: true } });
      }
      return undefined;
    });
    const user = userEvent.setup();
    renderPage(<DormCyclesPage />);
    await user.click(await screen.findByRole("button", { name: /manage 2019 sem 1/i }));
    await user.upload(screen.getByLabelText(/student list workbook/i), new File(["x"], "s.xlsx"));
    await user.click(screen.getByRole("button", { name: /preview students/i }));
    expect(await screen.findByText(/confirming clears the current allocation/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /confirm student list/i }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/students/import/4/confirm"))).toBe(true));
  });

  it("create cycle and save settings", async () => {
    let cycles = [cycle({ status: "draft" })];
    const { calls } = mockFetch((url, init) => {
      if (is(url, init, "GET", "/dorm/cycles")) return json(cycles);
      if (is(url, init, "POST", "/dorm/cycles")) {
        const c = cycle({ id: 8, name: "2019 Sem 2", status: "draft" });
        cycles = [c, ...cycles];
        return json(c, 201);
      }
      if (is(url, init, "GET", /\/dorm\/cycles\/\d+\/students$/)) return json([]);
      if (is(url, init, "PATCH", "/dorm/cycles/7/settings")) return json(cycle({ status: "draft" }));
      return undefined;
    });
    const user = userEvent.setup();
    renderPage(<DormCyclesPage />);
    await user.type(await screen.findByLabelText(/cycle name/i), "2019 Sem 2");
    await user.type(screen.getByLabelText(/academic year/i), "2019");
    await user.type(screen.getByLabelText(/semester/i), "2");
    await user.click(screen.getByRole("button", { name: /create cycle/i }));
    expect(await screen.findByText("2019 Sem 2")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /manage 2019 sem 1/i }));
    await user.type(screen.getByLabelText(/batch order/i), "2017, 2016");
    await user.click(screen.getByLabelText(/fresh block for each batch/i));
    await user.click(screen.getByRole("button", { name: /save settings/i }));
    await waitFor(() => {
      const sent = calls.find((c) => c.method === "PATCH");
      expect(sent?.body).toEqual({ batch_order: ["2017", "2016"], department_order: [],
                                   fresh_block_per_batch: false, allow_batch_overflow: true });
    });
  });

  it("a failing close-and-publish is shown in the dialog, and cancel clears it", async () => {
    mockFetch(reviewHandler(view({ status: "approved" }), (url, init) => {
      if (is(url, init, "POST", "/dorm/cycles/7/publish")) {
        return url.includes("close_previous=true")
          ? json({ detail: "This cycle is generated; this needs it to be approved." }, 409)
          : json({ detail: "Cycle 'Old cycle' is published; confirm closing it first." }, 409);
      }
      return undefined;
    }));
    const user = userEvent.setup();
    renderReview();
    await user.click(await screen.findByRole("button", { name: /^publish$/i }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: /close it and publish/i }));
    expect(await within(dialog).findByText("This cycle is generated; this needs it to be approved.")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: /^cancel$/i }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByText(/confirm closing it first/)).toBeNull();
    expect(screen.queryByText(/needs it to be approved/)).toBeNull();
  });

  it("opening another room closes the open move form", async () => {
    mockFetch(reviewHandler(view()));
    const user = userEvent.setup();
    renderReview();
    await user.click(await screen.findByRole("button", { name: /open room 101/i }));
    await user.click(within(screen.getByTestId("room-panel")).getByRole("button", { name: /move student 1/i }));
    expect(screen.getByLabelText(/move to bed/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /open room 201/i }));
    expect(screen.queryByLabelText(/move to bed/i)).toBeNull();
    expect(within(screen.getByTestId("room-panel")).getByText(/room m2 · 201/i)).toBeInTheDocument();
  });
});
