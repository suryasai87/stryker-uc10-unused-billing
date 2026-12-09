import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { applyFilters, readFilters } from "@/lib/filters";
import type { Line } from "@/lib/types";
import AskGenie from "@/pages/AskGenie";
import Approvals from "@/pages/Approvals";
import Dashboard from "@/pages/Dashboard";
import HowItWorks from "@/pages/HowItWorks";
import LineDetail from "@/pages/LineDetail";
import PriorityReview from "@/pages/PriorityReview";
import Worklist from "@/pages/Worklist";
import { FIX, fakeApi, renderAt } from "./render";

const LINES = (FIX["/api/lines"] as { lines: Line[] }).lines;

describe("filters (the predicates insight links rely on)", () => {
  it("lines older than 90 days in Canada", () => {
    const f = readFilters(new URLSearchParams("country=CA&bucket=90%2B&open=1"));
    const out = applyFilters(LINES, f);
    expect(out.length).toBe(6);
    expect(out.every((l) => l.country_code === "CA" && l.ageing_days > 90 && l.is_open)).toBe(true);
  });
  it("flipped last month uses the previous calendar month", () => {
    const out = applyFilters(LINES, readFilters(new URLSearchParams("flipped=last_month")), new Date("2026-12-09T12:00:00Z"));
    expect(out.length).toBe(6);
  });
});

describe("pages", () => {
  it("How It Works shows the flow, the steps and the Where-it-runs links in a new tab", async () => {
    fakeApi();
    renderAt("/", "/", <HowItWorks />);
    expect(screen.getByText("JD Edwards ERP")).toBeInTheDocument();
    const link = await screen.findByRole("link", { name: /c\.s/ });
    expect(link).toHaveAttribute("target", "_blank");
  });

  it("Dashboard renders KPIs, the source pill and actionable insights that deep-link the worklist", async () => {
    fakeApi();
    renderAt("/dashboard", "/dashboard", <Dashboard />);
    expect((await screen.findAllByText("Open exposure")).length).toBeGreaterThan(0);
    expect(screen.getByTestId("source-pill")).toHaveAttribute("data-source", "lakebase");
    const aged = await screen.findByTestId("insight-aged_90");
    expect(aged).toHaveAttribute("href", "/lines?bucket=90%2B&open=1");
  });

  it("Worklist filters by URL params and bulk-assigns the selection", async () => {
    const calls = fakeApi({ "POST /api/lines/bulk-assign": { assigned: [{ line_id: "x" }], skipped: [] } });
    renderAt("/lines?country=CA&bucket=90%2B&open=1", "/lines", <Worklist />);
    expect(await screen.findByTestId("line-count")).toHaveTextContent("6 line(s)");
    fireEvent.click(screen.getByLabelText("Select all open lines"));
    fireEvent.click(screen.getByRole("button", { name: /Bulk assign \(6\)/ }));
    fireEvent.change(await screen.findByPlaceholderText(/Pick a person/), { target: { value: "Marie Tremblay" } });
    fireEvent.click(screen.getByRole("button", { name: "Assign" }));
    await waitFor(() => expect(calls.some((c) => c.url === "/api/lines/bulk-assign")).toBe(true));
    const post = calls.find((c) => c.url === "/api/lines/bulk-assign")!;
    expect((post.body as { line_ids: string[] }).line_ids).toHaveLength(6);
  });

  it("Line detail shows the JDE trace, merged comments and the allowed actions", async () => {
    fakeApi();
    renderAt("/lines/UB-26-0003", "/lines/:lineId", <LineDetail />);
    expect(await screen.findByText(/JDE F4211 sales-order lines/)).toBeInTheDocument();
    expect(screen.getAllByText("Power Apps (legacy)").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: /Request write-off/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Flip to LTC/ })).toBeInTheDocument();
  });

  it("Line detail posts a comment", async () => {
    const calls = fakeApi({ "POST /api/lines/UB-26-0003/comments": { id: "1", created_at: "2026-12-09T10:00:00Z" } });
    renderAt("/lines/UB-26-0003", "/lines/:lineId", <LineDetail />);
    fireEvent.change(await screen.findByLabelText("New comment"), { target: { value: "Customer confirmed by phone" } });
    fireEvent.click(screen.getByRole("button", { name: "Post comment" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/comments"))).toBe(true));
  });

  it("Priority review lists recommendations with their explanation", async () => {
    fakeApi();
    renderAt("/priority", "/priority", <PriorityReview />);
    const table = await screen.findByTestId("priority-table");
    expect(within(table).getAllByRole("row").length).toBeGreaterThan(1);
    expect(screen.getAllByText(/Billing value/).length).toBeGreaterThan(0);
  });

  it("Approvals shows the route and only lets an eligible approver decide", async () => {
    fakeApi();
    renderAt("/approvals", "/approvals", <Approvals />);
    const list = await screen.findByTestId("approvals-list");
    expect(within(list).getAllByText(/Finance Lead/).length).toBeGreaterThan(0);
    expect(within(list).getAllByRole("button", { name: /Approve step/ }).length).toBeGreaterThan(0);
  });

  it("Ask Genie shows persisted answers with rows, SQL and their source", async () => {
    fakeApi();
    renderAt("/genie", "/genie", <AskGenie />);
    expect(await screen.findByText("Which lines are older than 90 days in Canada?", { selector: "div" })).toBeInTheDocument();
    expect(screen.getAllByTestId("genie-rows").length).toBeGreaterThan(0);
    expect(screen.getAllByTestId("genie-sql")[0]).toHaveTextContent("gold_unused_billing_line");
  });

  it("Ask Genie submits a sample question", async () => {
    const calls = fakeApi({ "POST /api/genie/ask": (b: unknown) => ({ id: 999, question: (b as { question: string }).question, status: "SUBMITTED", conversation_id: "c1", created_at: "2026-12-09T10:00:00Z", scope_countries: [], rows: null, columns: null, sql: null, answer_text: null, row_count: null, source: null, error: null, executed_sql: null, completed_at: null, space_url: null }) });
    renderAt("/genie", "/genie", <AskGenie />);
    fireEvent.click(await screen.findByRole("button", { name: /How many lines were flipped to LTC last month\?/ }));
    await waitFor(() => expect(calls.some((c) => c.url === "/api/genie/ask")).toBe(true));
  });
});
