import React from "react";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { setToken } from "../api/client";
import { DormProctorPage } from "../pages/dorm/DormProctorPage";
import { is, json, mockFetch, renderPage } from "./dormTestUtils";

const CYCLE = {
  id: 7, name: "2019 Sem 1", academic_year: "2019", semester: "1", status: "published",
  settings: { batch_order: [], department_order: [], fresh_block_per_batch: true, allow_batch_overflow: true },
  student_count: 2, regular_count: 2, excluded_count: 0, placed_count: 2, last_run_at: null,
  settings_changed_since_run: false, approved_at: null, published_at: null,
};

const SUMMARY = { id: 1, code: "M1", name: "Block M1", sex: "M", rooms_count: 1, beds_assigned: 1,
                  verified: 0, absent: 0, discrepancy: 0, unchecked: 1 };

function detail(status = "assigned", latest: unknown = null) {
  return {
    cycle: CYCLE,
    block: { id: 1, code: "M1", name: "Block M1", sex: "M" },
    rooms: [{
      id: 11, code: "101", floor: "1",
      beds: [
        { id: 101, label: "1", status, latest,
          student: { cycle_student_id: 5, student_id: "BDU1600005", full_name: "Abebe Kebede", sex: "M",
                     department: "SE", batch: "2016" } },
        { id: 102, label: "2", status: "vacant", latest: null, student: null },
      ],
    }],
  };
}

describe("D3: dorm proctor page", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    vi.restoreAllMocks();
    setToken("token");
  });

  it("shows only returned blocks", async () => {
    mockFetch((url, init) => {
      if (is(url, init, "GET", "/dorm/proctor/blocks")) return json({ cycle: CYCLE, blocks: [SUMMARY] });
      if (is(url, init, "GET", "/dorm/proctor/blocks/1")) return json(detail());
      return undefined;
    });
    renderPage(<DormProctorPage />);
    expect(await screen.findByRole("heading", { name: /block m1/i })).toBeInTheDocument();
    expect(screen.getAllByTestId(/^proctor-block-/)).toHaveLength(1);
    expect(await screen.findByText("Abebe Kebede")).toBeInTheDocument();
    expect(screen.getByText(/1 to check/i)).toBeInTheDocument();
  });

  it("present button posts result and updates status", async () => {
    let verified = false;
    const { calls } = mockFetch((url, init) => {
      if (is(url, init, "GET", "/dorm/proctor/blocks")) return json({ cycle: CYCLE, blocks: [SUMMARY] });
      if (is(url, init, "GET", "/dorm/proctor/blocks/1"))
        return json(verified ? detail("verified", { result: "present", note: null, verified_at: "2027-01-02T08:00:00" }) : detail());
      if (is(url, init, "POST", "/dorm/proctor/beds/101/verify")) {
        verified = true;
        return json({ id: 101, label: "1", status: "verified", student: null,
                      latest: { result: "present", note: null, verified_at: "2027-01-02T08:00:00" } });
      }
      return undefined;
    });
    const user = userEvent.setup();
    renderPage(<DormProctorPage />);
    const bed = await screen.findByTestId("bed-101");
    await user.click(within(bed).getByRole("button", { name: /present/i }));
    await waitFor(() => {
      const sent = calls.find((c) => c.url.endsWith("/beds/101/verify"));
      expect(sent?.body).toEqual({ result: "present", note: null });
    });
    expect(await within(screen.getByTestId("bed-101")).findByText("verified")).toBeInTheDocument();
  });

  it("absent sends the note", async () => {
    const { calls } = mockFetch((url, init) => {
      if (is(url, init, "GET", "/dorm/proctor/blocks")) return json({ cycle: CYCLE, blocks: [SUMMARY] });
      if (is(url, init, "GET", "/dorm/proctor/blocks/1")) return json(detail());
      if (is(url, init, "POST", "/dorm/proctor/beds/101/verify"))
        return json({ id: 101, label: "1", status: "assigned", student: null, latest: null });
      return undefined;
    });
    const user = userEvent.setup();
    renderPage(<DormProctorPage />);
    const bed = await screen.findByTestId("bed-101");
    await user.type(within(bed).getByLabelText(/note for bed 1/i), "Not seen this week");
    await user.click(within(bed).getByRole("button", { name: /absent/i }));
    await waitFor(() => {
      const sent = calls.find((c) => c.url.endsWith("/beds/101/verify"));
      expect(sent?.body).toEqual({ result: "absent", note: "Not seen this week" });
    });
  });

  it("present disabled on vacant bed", async () => {
    mockFetch((url, init) => {
      if (is(url, init, "GET", "/dorm/proctor/blocks")) return json({ cycle: CYCLE, blocks: [SUMMARY] });
      if (is(url, init, "GET", "/dorm/proctor/blocks/1")) return json(detail());
      return undefined;
    });
    renderPage(<DormProctorPage />);
    const vacant = await screen.findByTestId("bed-102");
    expect(within(vacant).getByRole("button", { name: /present/i })).toBeDisabled();
    expect(within(vacant).getByRole("button", { name: /absent/i })).toBeDisabled();
    expect(within(vacant).getByRole("button", { name: /discrepancy/i })).toBeEnabled();
  });

  it("refusal from the server is shown on the bed", async () => {
    mockFetch((url, init) => {
      if (is(url, init, "GET", "/dorm/proctor/blocks")) return json({ cycle: CYCLE, blocks: [SUMMARY] });
      if (is(url, init, "GET", "/dorm/proctor/blocks/1")) return json(detail());
      if (is(url, init, "POST", "/dorm/proctor/beds/101/verify")) return json({ detail: "No published allocation yet." }, 409);
      return undefined;
    });
    const user = userEvent.setup();
    renderPage(<DormProctorPage />);
    const bed = await screen.findByTestId("bed-101");
    await user.click(within(bed).getByRole("button", { name: /present/i }));
    expect(await within(bed).findByText("No published allocation yet.")).toBeInTheDocument();
  });

  it("empty state without published cycle", async () => {
    mockFetch((url, init) => (is(url, init, "GET", "/dorm/proctor/blocks") ? json({ cycle: null, blocks: [] }) : undefined));
    renderPage(<DormProctorPage />);
    expect(await screen.findByText("No published allocation yet.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /notice board/i })).toBeNull();
  });

  it("no blocks assigned is explained", async () => {
    mockFetch((url, init) => (is(url, init, "GET", "/dorm/proctor/blocks") ? json({ cycle: CYCLE, blocks: [] }) : undefined));
    renderPage(<DormProctorPage />);
    expect(await screen.findByText(/no blocks are assigned to you/i)).toBeInTheDocument();
  });
});
