import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi } from "vitest";
import { ToastProvider } from "@/components/ui";
import { MeProvider } from "@/lib/me";
import approvals from "./fixtures/approvals.json";
import countries from "./fixtures/countries.json";
import dashboard from "./fixtures/dashboard.json";
import genieSpace from "./fixtures/genie_space.json";
import genieTurns from "./fixtures/genie_turns.json";
import lines from "./fixtures/lines.json";
import detail from "./fixtures/lines_UB-26-0003.json";
import me from "./fixtures/me.json";
import notifications from "./fixtures/notifications.json";
import review from "./fixtures/priority_review.json";

export const FIX: Record<string, unknown> = {
  "/api/me": me, "/api/lines": lines, "/api/dashboard": dashboard, "/api/approvals": approvals,
  "/api/priority/review": review, "/api/countries": countries, "/api/notifications": notifications,
  "/api/genie/turns": genieTurns, "/api/genie/space": genieSpace, "/api/lines/UB-26-0003": detail,
  "/api/platform/resources": { source: "lakebase", groups: [{ title: "Unity Catalog", items: [{ label: "Schema", value: "c.s", url: "https://workspace.example.com/explore/data/c/s" }] }], note: "n" },
  "/api/directory": { people: [{ name: "Marie Tremblay", role: "Customer Service", countries: ["CA"] }] },
};

export interface Call { url: string; method: string; body: unknown; headers: Record<string, string> }

export function fakeApi(overrides: Record<string, unknown | ((body: unknown) => unknown)> = {}) {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input).split("?")[0];
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, method, body, headers: (init?.headers ?? {}) as Record<string, string> });
    const key = `${method} ${url}`;
    let payload: unknown = key in overrides ? overrides[key] : url in overrides ? overrides[url] : FIX[url];
    if (typeof payload === "function") payload = (payload as (b: unknown) => unknown)(body);
    if (payload === undefined) return new Response(JSON.stringify({ detail: `no fixture for ${key}` }), { status: 404 });
    if (payload instanceof Response) return payload;
    return new Response(JSON.stringify(payload), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
  return calls;
}

export function renderAt(path: string, routePath: string, el: ReactNode) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <ToastProvider><MeProvider><Routes><Route path={routePath} element={el} /></Routes></MeProvider></ToastProvider>
    </MemoryRouter>,
  );
}
