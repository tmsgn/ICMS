import React from "react";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { setToken } from "../api/client";
import { DormInventoryPage } from "../pages/dorm/DormInventoryPage";
import { DormProctorsPage } from "../pages/dorm/DormProctorsPage";
import { is, json, mockFetch, renderApp, renderPage } from "./dormTestUtils";

const BLOCKS = [
  {
    id: 1, code: "B12", name: "Block 12", sex: "M", is_active: true, beds_total: 6, beds_usable: 6, proctor_count: 1,
    rooms: [{ id: 11, code: "204", floor: "2", capacity: 6, is_available: true,
              beds: [1, 2, 3, 4, 5, 6].map((n) => ({ id: 100 + n, label: String(n), is_available: true })) }],
  },
  {
    id: 2, code: "G1", name: "G1", sex: "F", is_active: true, beds_total: 4, beds_usable: 4, proctor_count: 0,
    rooms: [{ id: 21, code: "101", floor: null, capacity: 4, is_available: true,
              beds: [1, 2, 3, 4].map((n) => ({ id: 200 + n, label: String(n), is_available: true })) }],
  },
];

const PROCTOR = {
  user_id: 9, username: "proctor.b12", full_name: "Abebe Kebede", phone: null, is_active: true,
  blocks: [{ id: 1, code: "B12" }], last_verified_at: null,
};

describe("D1: dorm navigation, inventory and proctors", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    vi.restoreAllMocks();
    setToken("token");
  });

  it("dorm_officer sees Dormitory links; timetable_officer sees placeholder", async () => {
    mockFetch((url, init) => {
      if (is(url, init, "GET", "/auth/me")) return json({ id: 2, username: "dorm1", role: "dorm_officer" });
      return json([]);
    });
    const { unmount } = renderApp("/staff/home");
    expect(await screen.findByRole("link", { name: /inventory/i })).toHaveAttribute("href", "/staff/dorm/inventory");
    expect(screen.getByRole("link", { name: /proctors/i })).toHaveAttribute("href", "/staff/dorm/proctors");
    expect(screen.getByRole("link", { name: /allocation cycles/i })).toHaveAttribute("href", "/staff/dorm/cycles");
    expect(screen.getAllByText(/coming soon/i)).toHaveLength(1); // only Cafeteria
    unmount();

    vi.restoreAllMocks();
    mockFetch((url, init) => {
      if (is(url, init, "GET", "/auth/me")) return json({ id: 3, username: "tt_office_user", role: "timetable_officer" });
      return json([]);
    });
    renderApp("/staff/home");
    expect((await screen.findAllByText("tt_office_user")).length).toBeGreaterThan(0);
    expect(screen.queryByRole("link", { name: /allocation cycles/i })).toBeNull();
    expect(screen.getAllByText(/coming soon/i)).toHaveLength(2);
  });

  it("dorm_proctor sees only My blocks", async () => {
    mockFetch((url, init) => {
      if (is(url, init, "GET", "/auth/me")) return json({ id: 4, username: "p1", role: "dorm_proctor" });
      if (is(url, init, "GET", "/dorm/proctor/blocks")) return json({ cycle: null, blocks: [] });
      return json([]);
    });
    renderApp("/staff/home");
    expect(await screen.findByRole("link", { name: /my blocks/i })).toHaveAttribute("href", "/staff/dorm/proctor");
    expect(screen.queryByRole("link", { name: /inventory/i })).toBeNull();
  });

  it("inventory upload shows preview errors and confirms", async () => {
    const { calls } = mockFetch((url, init) => {
      if (is(url, init, "GET", "/dorm/blocks")) return json(BLOCKS);
      if (is(url, init, "POST", "/dorm/inventory/import/preview")) {
        return json({
          batch_id: 5, filename: "inv.xlsx", status: "preview",
          counts: { total_rows: 3, valid_rows: 2, error_rows: 1, new: 1, updated: 1, unchanged: 0 },
          errors: [{ row: 3, column: "sex", message: "Block B12 is male; sex blocks never change." }],
          duplicates: [], changed_values: [],
        });
      }
      if (is(url, init, "POST", "/dorm/inventory/import/5/confirm")) {
        return json({ batch_id: 5, status: "committed", counts: { rooms_created: 1 } });
      }
      return undefined;
    });
    const user = userEvent.setup();
    renderPage(<DormInventoryPage />);
    expect(await screen.findByText("Block 12")).toBeInTheDocument();
    const file = new File(["x"], "inv.xlsx", { type: "application/octet-stream" });
    await user.upload(screen.getByLabelText(/inventory workbook/i), file);
    await user.click(screen.getByRole("button", { name: /preview/i }));
    expect(await screen.findByText("Block B12 is male; sex blocks never change.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /confirm import/i }));
    await waitFor(() => expect(calls.some((c) => c.url.includes("/dorm/inventory/import/5/confirm?allow_delete=false"))).toBe(true));
    expect(await screen.findByText(/import saved/i)).toBeInTheDocument();
  });

  it("allow delete needs its own tick and is sent", async () => {
    const { calls } = mockFetch((url, init) => {
      if (is(url, init, "GET", "/dorm/blocks")) return json(BLOCKS);
      if (is(url, init, "POST", "/dorm/inventory/import/preview")) {
        return json({ batch_id: 6, filename: "i.xlsx", status: "preview", counts: { valid_rows: 1 },
                      errors: [], duplicates: [], changed_values: [] });
      }
      if (is(url, init, "POST", "/dorm/inventory/import/6/confirm")) return json({ batch_id: 6, status: "committed", counts: {} });
      return undefined;
    });
    const user = userEvent.setup();
    renderPage(<DormInventoryPage />);
    await screen.findByText("Block 12");
    await user.upload(screen.getByLabelText(/inventory workbook/i), new File(["x"], "i.xlsx"));
    await user.click(screen.getByRole("button", { name: /preview/i }));
    await user.click(await screen.findByLabelText(/delete rooms missing from the file/i));
    await user.click(screen.getByRole("button", { name: /confirm import/i }));
    await waitFor(() => expect(calls.some((c) => c.url.includes("/import/6/confirm?allow_delete=true"))).toBe(true));
  });

  it("blocks without a proctor are flagged", async () => {
    mockFetch((url, init) => (is(url, init, "GET", "/dorm/blocks") ? json(BLOCKS) : undefined));
    renderPage(<DormInventoryPage />);
    const g1 = await screen.findByTestId("block-row-G1");
    expect(within(g1).getByText(/no proctor/i)).toBeInTheDocument();
    expect(within(screen.getByTestId("block-row-B12")).queryByText(/no proctor/i)).toBeNull();
  });

  it("create proctor shows temporary password once", async () => {
    const { calls } = mockFetch((url, init) => {
      if (is(url, init, "GET", "/dorm/proctors")) return json([]);
      if (is(url, init, "GET", "/dorm/blocks")) return json(BLOCKS);
      if (is(url, init, "POST", "/dorm/proctors")) return json({ proctor: PROCTOR, temporary_password: "Tmp-Pass_123" }, 201);
      return undefined;
    });
    const user = userEvent.setup();
    renderPage(<DormProctorsPage />);
    await user.click(await screen.findByRole("button", { name: /new proctor/i }));
    await user.type(screen.getByLabelText(/^username/i), "proctor.b12");
    await user.type(screen.getByLabelText(/full name/i), "Abebe Kebede");
    await user.click(screen.getByRole("checkbox", { name: /B12/ }));
    await user.click(screen.getByRole("button", { name: /create proctor/i }));
    expect(await screen.findByText("Tmp-Pass_123")).toBeInTheDocument();
    const sent = calls.find((c) => c.method === "POST" && c.url.endsWith("/dorm/proctors"));
    expect(sent?.body).toEqual({ username: "proctor.b12", full_name: "Abebe Kebede", phone: null, block_ids: [1] });
    await user.click(screen.getByRole("button", { name: /i have noted it/i }));
    expect(screen.queryByText("Tmp-Pass_123")).toBeNull();
  });

  it("create proctor shows the server refusal", async () => {
    mockFetch((url, init) => {
      if (is(url, init, "GET", "/dorm/proctors")) return json([]);
      if (is(url, init, "GET", "/dorm/blocks")) return json(BLOCKS);
      if (is(url, init, "POST", "/dorm/proctors")) return json({ detail: "Username 'x.y' is already taken." }, 409);
      return undefined;
    });
    const user = userEvent.setup();
    renderPage(<DormProctorsPage />);
    await user.click(await screen.findByRole("button", { name: /new proctor/i }));
    await user.type(screen.getByLabelText(/^username/i), "x.y");
    await user.type(screen.getByLabelText(/full name/i), "X Y");
    await user.click(screen.getByRole("button", { name: /create proctor/i }));
    expect(await screen.findByText("Username 'x.y' is already taken.")).toBeInTheDocument();
  });

  it("edit proctor blocks sends block_ids", async () => {
    const { calls } = mockFetch((url, init) => {
      if (is(url, init, "GET", "/dorm/proctors")) return json([PROCTOR]);
      if (is(url, init, "GET", "/dorm/blocks")) return json(BLOCKS);
      if (is(url, init, "PATCH", "/dorm/proctors/9")) return json({ ...PROCTOR, blocks: [{ id: 2, code: "G1" }] });
      return undefined;
    });
    const user = userEvent.setup();
    renderPage(<DormProctorsPage />);
    await user.click(await screen.findByRole("button", { name: /edit abebe kebede/i }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("checkbox", { name: /B12/ }));
    await user.click(within(dialog).getByRole("checkbox", { name: /G1/ }));
    await user.click(within(dialog).getByRole("button", { name: /save/i }));
    await waitFor(() => {
      const sent = calls.find((c) => c.method === "PATCH");
      expect(sent?.body).toEqual({ full_name: "Abebe Kebede", phone: null, block_ids: [2] });
    });
  });

  it("deactivate asks for confirmation", async () => {
    const { calls } = mockFetch((url, init) => {
      if (is(url, init, "GET", "/dorm/proctors")) return json([PROCTOR]);
      if (is(url, init, "GET", "/dorm/blocks")) return json(BLOCKS);
      if (is(url, init, "POST", "/dorm/proctors/9/deactivate")) return json({ ...PROCTOR, is_active: false });
      return undefined;
    });
    const user = userEvent.setup();
    renderPage(<DormProctorsPage />);
    await user.click(await screen.findByRole("button", { name: /deactivate abebe kebede/i }));
    expect(screen.getByRole("dialog")).toHaveTextContent(/signed out at once/i);
    expect(calls.some((c) => c.url.endsWith("/deactivate"))).toBe(false);
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: /^deactivate$/i }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/dorm/proctors/9/deactivate"))).toBe(true));
  });

  it("reset password shows the new temporary password", async () => {
    mockFetch((url, init) => {
      if (is(url, init, "GET", "/dorm/proctors")) return json([PROCTOR]);
      if (is(url, init, "GET", "/dorm/blocks")) return json(BLOCKS);
      if (is(url, init, "POST", "/dorm/proctors/9/reset-password")) return json({ temporary_password: "New-Pass_456" });
      return undefined;
    });
    const user = userEvent.setup();
    renderPage(<DormProctorsPage />);
    await user.click(await screen.findByRole("button", { name: /reset password for abebe kebede/i }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: /reset password/i }));
    expect(await screen.findByText("New-Pass_456")).toBeInTheDocument();
  });

  it("dialogs take focus, close on Escape and give focus back", async () => {
    mockFetch((url, init) => {
      if (is(url, init, "GET", "/dorm/proctors")) return json([PROCTOR]);
      if (is(url, init, "GET", "/dorm/blocks")) return json(BLOCKS);
      return undefined;
    });
    const user = userEvent.setup();
    renderPage(<DormProctorsPage />);
    const trigger = await screen.findByRole("button", { name: /edit abebe kebede/i });
    await user.click(trigger);
    const dialog = screen.getByRole("dialog");
    expect(dialog.contains(document.activeElement)).toBe(true);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });
});
