import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi } from "vitest";
import App from "../App";

export type Handler = (url: string, init: RequestInit | undefined) => Response | undefined;

export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

/** Route fetch calls through ``handler``; unmatched calls answer 404 and are recorded. */
export function mockFetch(handler: Handler) {
  const calls: { url: string; method: string; body: unknown }[] = [];
  const spy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    let body: unknown = init?.body;
    if (typeof body === "string") {
      try {
        body = JSON.parse(body);
      } catch {
        /* keep raw */
      }
    }
    calls.push({ url, method, body });
    return handler(url, init) ?? json({ detail: `Not mocked: ${method} ${url}` }, 404);
  });
  return { spy, calls };
}

export function is(url: string, init: RequestInit | undefined, method: string, path: string | RegExp): boolean {
  const m = (init?.method ?? "GET").toUpperCase();
  const p = url.replace(/^https?:\/\/[^/]+/, "").replace(/^\/api/, "");
  const pathOnly = p.split("?")[0];
  return m === method && (typeof path === "string" ? pathOnly.endsWith(path) : path.test(pathOnly));
}

function client() {
  return new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
}

export function renderPage(element: React.ReactElement, path = "/", pattern = "/") {
  return render(
    <QueryClientProvider client={client()}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={pattern} element={element} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

export function renderApp(path: string) {
  return render(
    <QueryClientProvider client={client()}>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>
  );
}
