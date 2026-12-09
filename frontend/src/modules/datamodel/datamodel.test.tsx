import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import fixture from "./__fixtures__/data-model.json";
import { fakeRaster } from "./__fixtures__/raster";
import { toErModel } from "./adapter";
import { ErExplorer } from "./ErExplorer";
import { exportLevel } from "./exportSvg";
import { layoutEr } from "./layout";

const model = toErModel(fixture);
const SLOW = { timeout: 10000 };
const canvasAt = async (level: string) => {
  await waitFor(() => expect(screen.getByTestId("erd-canvas")).toHaveAttribute("data-level", level), SLOW);
  return screen.getByTestId("erd-canvas");
};

describe("adapter (real /api/data-model payload)", () => {
  it("keeps every UC and Lakebase table, the declared domains, relationships and architecture", () => {
    expect(model.tables).toHaveLength(44);
    expect(model.tables.filter((t) => t.store === "lakebase")).toHaveLength(20);
    expect(model.derived).toEqual({ domains: false, relationships: false, architecture: false, primaryKeys: false });
    expect(model.domains.map((d) => d.id)).toContain("ltc");
    expect(model.relationships.length).toBe(41);
    expect(model.architecture.nodes.find((n) => n.id === "jde")?.zone).toBe("outside");
    expect(model.lanes.map((l) => l.id)).toEqual(["bronze", "silver", "gold", "lakebase"]);
    const fact = model.tables.find((t) => t.name === "gold_unused_billing_line")!;
    expect(fact.label).toBe("Unused billing line fact");
    expect(fact.columns.find((c) => c.name === "ageing_bucket")?.comment).toMatch(/0-30/);
  });
  it("derives what a minimal payload lacks and never throws", () => {
    const m = toErModel({ schemas: [{ name: "gold", layer: "gold", tables: [{ name: "gold_x", columns: [{ name: "line_id", type: "STRING" }] }] }] });
    expect(m.tables).toHaveLength(1);
    expect(m.derived.domains && m.derived.architecture && m.derived.primaryKeys).toBe(true);
    expect(() => toErModel(null)).not.toThrow();
  });
  it("lays out deterministically", () => {
    expect(JSON.stringify(layoutEr(model, "column"))).toBe(JSON.stringify(layoutEr(model, "column")));
  });
});

describe("ErExplorer", () => {
  it("walks Architecture -> Domains -> Entities -> Columns and zooms back out", async () => {
    render(<ErExplorer model={model} filePrefix="uc10-data-model" sourceSlot={<span data-testid="src">Lakebase</span>} />);
    await canvasAt("architecture");
    expect(screen.getByTestId("erd-arch-jde")).toHaveTextContent("JD Edwards ERP");
    fireEvent.click(screen.getByRole("radio", { name: "Columns" }));
    await canvasAt("column");
    expect(within(screen.getByTestId("erd-table-gold.gold_unused_billing_line")).getByText("ltc_flip_flag")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "Architecture" }));
    await canvasAt("architecture");
    fireEvent.click(screen.getByTestId("erd-arch-gold"));
    await canvasAt("domain");
    fireEvent.click(screen.getByTestId("erd-domain-unused_billing"));
    await canvasAt("entity");
    expect(screen.getByTestId("erd-breadcrumb")).toHaveTextContent("Unused billing lines");
    fireEvent.click(screen.getByTestId("erd-zoom-out"));
    await canvasAt("domain");
  });
  it("exports the current level as SVG and PNG", async () => {
    fakeRaster();
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("offline"); }));
    const urls: Blob[] = [];
    Object.assign(URL, { createObjectURL: vi.fn((b: Blob) => { urls.push(b); return "blob:x"; }), revokeObjectURL: vi.fn() });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const svg = await exportLevel("svg", layoutEr(model, "entity"), model, { prefix: "uc10-data-model" });
    expect(svg.filename).toBe("uc10-data-model-entities.svg");
    const text = await urls[0].text();
    for (const t of ["Unused billing line fact", "JDE F4211 SO detail", "Line workflow state"]) expect(text).toContain(t);
    const png = await exportLevel("png", layoutEr(model, "column"), model, { prefix: "uc10-data-model" });
    expect(png.filename).toBe("uc10-data-model-columns.png");
    expect(urls[1].type).toBe("image/png");
  });
});
