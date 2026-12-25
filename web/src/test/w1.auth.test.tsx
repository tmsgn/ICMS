import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { setToken } from "../api/client";

function renderApp(initialEntries: string[]) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={initialEntries}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("W1: Auth, shell, and role protection", () => {
  beforeEach(() => {
    setToken(null);
    vi.restoreAllMocks();
  });

  afterEach(() => {
    setToken(null);
  });

  it("logs in successfully as timetable_officer and shows role-aware sidebar with placeholders", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/login")) {
        return new Response(
          JSON.stringify({
            access_token: "jwt-abc",
            token_type: "bearer",
            user: { id: 1, username: "tt_officer", role: "timetable_officer" },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      return new Response(JSON.stringify([]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    renderApp(["/login"]);
    await userEvent.type(screen.getByLabelText("Username"), "tt_officer");
    await userEvent.type(screen.getByLabelText("Password"), "Secret123");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));

    await waitFor(() => {
      expect(screen.getByText("tt_officer")).toBeInTheDocument();
    });
    expect(screen.getByText("Dormitory")).toBeInTheDocument();
    expect(screen.getByText("Cafeteria")).toBeInTheDocument();
    expect(screen.getAllByText(/coming soon/i)).toHaveLength(2);
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/auth\/login$/),
      expect.objectContaining({ method: "POST" })
    );
  });

  it("shows clear error banner on login failure", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Invalid username or password." }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      })
    );

    renderApp(["/login"]);
    await userEvent.type(screen.getByLabelText("Username"), "bad");
    await userEvent.type(screen.getByLabelText("Password"), "wrong");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Invalid username or password."
    );
  });

  it("redirects anonymous users away from staff routes to /login", async () => {
    renderApp(["/staff/timetable/terms"]);
    expect(await screen.findByText(/ICMS Staff Sign In/i)).toBeInTheDocument();
  });

  it("renders 403 Forbidden when dorm_officer opens a timetable route", async () => {
    setToken("jwt-dorm");
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({ id: 2, username: "dorm1", role: "dorm_officer" }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      )
    );

    renderApp(["/staff/timetable/terms"]);
    expect(await screen.findByText(/403 — Access denied/i)).toBeInTheDocument();
    expect(screen.getByText(/Your role \(dorm_officer\)/i)).toBeInTheDocument();
  });

  it("returns to /login?expired=1 and clears saved term when /auth/me returns 401", async () => {
    window.sessionStorage.setItem("icms_selected_term_id", "42");
    setToken("expired-jwt");
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Invalid or expired authentication token." }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      })
    );

    renderApp(["/staff/timetable/terms"]);
    expect(await screen.findByText(/Your session expired/i)).toBeInTheDocument();
    expect(window.sessionStorage.getItem("icms_selected_term_id")).toBeNull();
  });
});
