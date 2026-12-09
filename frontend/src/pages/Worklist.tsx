import { ChevronRight, Filter, MessageSquare, UserPlus, X } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { BucketBadge, PriorityBadge, StatusBadge, TypeBadge } from "@/components/badges";
import { SourcePill } from "@/components/SourcePill";
import { Badge, Button, Card, compactCls, Empty, ErrorNote, Field, inputCls, Modal, PageHeader, Skeleton, useToast } from "@/components/ui";
import { post, useApi } from "@/lib/api";
import { applyFilters, FILTER_KEYS, readFilters, type LineFilters } from "@/lib/filters";
import { COUNTRY, cx, STATUS_LABEL, usd } from "@/lib/format";
import { can, useMe } from "@/lib/me";
import type { LinesResp } from "@/lib/types";

const CHIP_LABEL: Partial<Record<keyof LineFilters, string>> = {
  sla: "SLA breached", flip_candidate: "LTC flip candidates", dq: "Data-quality flag", stale: "No comment 30+ days",
  disputed: "Disputed invoices", flipped: "Flipped last month", customer: "Customer", open: "Open only", review: "Pending review",
};

export function AssignModal({ open, onClose, lineIds, onDone }: { open: boolean; onClose: () => void; lineIds: string[]; onDone: () => void }) {
  const { data } = useApi<{ people: { name: string; role: string; countries: string[] }[] }>(open ? "/api/directory" : null);
  const [owner, setOwner] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const toast = useToast();
  const submit = async () => {
    setBusy(true); setErr(null);
    try {
      const r = await post<{ assigned: unknown[]; skipped: string[] }>("/api/lines/bulk-assign", { line_ids: lineIds, owner, note: note || null });
      toast(`Assigned ${r.assigned.length} line(s) to ${owner}${r.skipped.length ? ` (${r.skipped.length} already theirs)` : ""}`);
      onDone(); onClose();
    } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  };
  return (
    <Modal open={open} onClose={onClose} title={`Assign ${lineIds.length} line(s)`}>
      <div className="space-y-3">
        <Field label="New owner">
          <input list="uc10-people" className={inputCls} value={owner} onChange={(e) => setOwner(e.target.value)} placeholder="Pick a person or type a name / e-mail" name="owner" />
          <datalist id="uc10-people">{data?.people.map((p) => <option key={p.name + p.role} value={p.name}>{p.role} · {p.countries.join(", ")}</option>)}</datalist>
        </Field>
        <Field label="Note (optional)"><textarea className={inputCls} rows={2} value={note} onChange={(e) => setNote(e.target.value)} name="note" /></Field>
        <ErrorNote error={err} />
        <div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button variant="primary" busy={busy} disabled={!owner.trim()} onClick={submit}>Assign</Button></div>
      </div>
    </Modal>
  );
}

export default function Worklist() {
  const { data, error, loading, reload } = useApi<LinesResp>("/api/lines");
  const [sp, setSp] = useSearchParams();
  const f = readFilters(sp);
  const { me } = useMe();
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [assignOpen, setAssignOpen] = useState(false);
  const lines = useMemo(() => (data ? applyFilters(data.lines, f) : []), [data, sp]); // eslint-disable-line react-hooks/exhaustive-deps
  const owners = useMemo(() => [...new Set((data?.lines ?? []).map((l) => l.owner))].sort(), [data]);
  const set = (k: keyof LineFilters, v: string) => {
    const n = new URLSearchParams(sp);
    if (v) n.set(k, v); else n.delete(k);
    setSp(n, { replace: true });
  };
  const toggle = (id: string) => setSel((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const openIds = lines.filter((l) => l.is_open).map((l) => l.line_id);
  const allSel = openIds.length > 0 && openIds.every((id) => sel.has(id));
  const exposure = lines.reduce((a, l) => a + l.open_exposure_usd, 0);
  const chips = FILTER_KEYS.filter((k) => CHIP_LABEL[k] && f[k]);
  const canAssign = can(me, "line.assign");
  return (
    <div className="space-y-4">
      <PageHeader title="Unused billing lines" subtitle="Every flagged line with billed vs used quantity, ageing, explainable priority, SLA and owner. Filter, open a line to work it, or select lines to bulk-assign."
        right={<SourcePill env={data} />} />
      <ErrorNote error={error} onRetry={reload} />
      <Card className="!p-3">
        <div className="flex flex-wrap items-end gap-2">
          <Filter size={16} className="mb-2 text-muted-foreground" />
          <input aria-label="Search" name="q" placeholder="Search line, customer, SKU, SO, invoice, owner" className={cx(compactCls, "w-72")} value={f.q} onChange={(e) => set("q", e.target.value)} />
          <select aria-label="Country" name="country" className={cx(compactCls, "w-40")} value={f.country} onChange={(e) => set("country", e.target.value)}>
            <option value="">All countries</option>{Object.entries(COUNTRY).map(([c, n]) => <option key={c} value={c}>{n}</option>)}
          </select>
          <select aria-label="Status" name="status" className={cx(compactCls, "w-44")} value={f.status} onChange={(e) => set("status", e.target.value)}>
            <option value="">All statuses</option><option value="open">Open (unresolved)</option><option value="closed">Closed</option>
            {Object.entries(STATUS_LABEL).map(([s, n]) => <option key={s} value={s}>{n}</option>)}
          </select>
          <select aria-label="Ageing bucket" name="bucket" className={cx(compactCls, "w-36")} value={f.bucket} onChange={(e) => set("bucket", e.target.value)}>
            <option value="">All ages</option>{["0-30", "31-60", "61-90", "90+"].map((b) => <option key={b} value={b}>{b} days</option>)}
          </select>
          <select aria-label="Priority" name="priority" className={cx(compactCls, "w-32")} value={f.priority} onChange={(e) => set("priority", e.target.value)}>
            <option value="">Any priority</option>{["P1", "P2", "P3", "P4"].map((p) => <option key={p} value={p}>{p}</option>)}
          </select>
          <select aria-label="Customer type" name="ctype" className={cx(compactCls, "w-48")} value={f.ctype} onChange={(e) => set("ctype", e.target.value)}>
            <option value="">All customer types</option>{["Strategic Key Account", "Key Account", "Standard"].map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
          <select aria-label="Owner" name="owner" className={cx(compactCls, "w-44")} value={f.owner} onChange={(e) => set("owner", e.target.value)}>
            <option value="">All owners</option>{owners.map((o) => <option key={o} value={o}>{o}</option>)}
          </select>
          <select aria-label="SLA" name="sla" className={cx(compactCls, "w-36")} value={f.sla} onChange={(e) => set("sla", e.target.value)}>
            <option value="">Any SLA</option><option value="breached">SLA breached</option>
          </select>
          {(chips.length > 0 || f.q || f.country || f.status || f.bucket || f.priority || f.ctype || f.owner) && (
            <Button variant="ghost" onClick={() => setSp(new URLSearchParams(), { replace: true })}><X size={14} />Clear</Button>
          )}
        </div>
        {chips.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-1.5">
            {chips.map((k) => (
              <button key={k} onClick={() => set(k, "")} className="inline-flex items-center gap-1 rounded-full border border-primary/40 bg-primary/10 px-2 py-0.5 text-ui-xs text-primary">
                {CHIP_LABEL[k]}{f[k] !== "1" ? `: ${f[k]}` : ""}<X size={11} />
              </button>
            ))}
          </div>
        )}
      </Card>
      <div className="flex flex-wrap items-center justify-between gap-2 text-ui-sm text-muted-foreground">
        <span data-testid="line-count">{lines.length} line(s) · open exposure <b className="text-foreground">{usd(exposure)}</b></span>
        {canAssign && (
          <Button variant="primary" disabled={sel.size === 0} onClick={() => setAssignOpen(true)}><UserPlus size={14} />Bulk assign {sel.size > 0 ? `(${sel.size})` : ""}</Button>
        )}
      </div>
      {loading && !data ? <Skeleton rows={10} /> : lines.length === 0 ? <Empty title="No lines match these filters" /> : (
        <div className="overflow-x-auto rounded-xl border border-border bg-card">
          <table className="w-full min-w-[1180px] text-ui-sm [&_td]:px-2 [&_th]:px-2" data-testid="lines-table">
            <thead className="sticky top-0 bg-card text-left text-ui-xs uppercase tracking-wide text-muted-foreground">
              <tr className="border-b border-border">
                {canAssign && <th className="w-8 p-2"><input type="checkbox" aria-label="Select all open lines" checked={allSel} onChange={() => setSel(allSel ? new Set() : new Set(openIds))} /></th>}
                <th className="p-2">Line</th><th>Customer</th><th>Item</th><th className="text-right">Billed / used</th>
                <th className="text-right">Unused (USD)</th><th>Age</th><th>Priority</th><th>SLA</th><th>Status</th><th>Owner</th><th></th>
              </tr>
            </thead>
            <tbody>
              {lines.map((l) => (
                <tr key={l.line_id} className={cx("border-b border-border/60 hover:bg-muted/40", !l.is_open && "opacity-70")}>
                  {canAssign && <td className="p-2"><input type="checkbox" aria-label={`Select ${l.line_id}`} disabled={!l.is_open} checked={sel.has(l.line_id)} onChange={() => toggle(l.line_id)} /></td>}
                  <td className="p-2">
                    <Link to={`/lines/${l.line_id}`} className="font-mono font-semibold text-primary hover:underline">{l.line_id}</Link>
                    <div className="font-mono text-ui-xs text-muted-foreground">SO {l.so_number} {l.so_type} · inv {l.invoice_number}</div>
                  </td>
                  <td><div className="flex items-center gap-1.5"><TypeBadge t={l.customer_type} /><span className="max-w-52 truncate">{l.customer_name}</span></div>
                    <div className="text-ui-xs text-muted-foreground">{l.country_code} · {l.franchise}</div></td>
                  <td><div className="font-mono text-ui-xs">{l.sku}</div><div className="max-w-56 truncate text-ui-xs text-muted-foreground">{l.item_description}</div></td>
                  <td className="text-right tabular">{l.billed_qty} / {l.used_qty}{l.used_qty_overridden && <span title="manual update" className="text-primary">*</span>}</td>
                  <td className="text-right font-semibold tabular">{usd(l.unused_value_usd)}</td>
                  <td><div className="flex items-center gap-1"><BucketBadge b={l.ageing_bucket} /><span className="tabular text-ui-xs">{l.ageing_days}d</span></div></td>
                  <td>{l.priority ? (
                    <div className="flex items-center gap-1"><PriorityBadge p={l.priority.effective} title={l.priority.explanation} />
                      <span className="text-ui-xs text-muted-foreground">{l.priority.review === "PENDING_REVIEW" ? "rec." : l.priority.review === "OVERRIDDEN" ? "overr." : "conf."}</span></div>
                  ) : <span className="text-muted-foreground">-</span>}</td>
                  <td>{l.sla ? (l.sla.breached ? <Badge tone="danger">{l.sla.days_past_due}d late</Badge> : <Badge tone="success">{l.sla.days_to_due}d left</Badge>) : <span className="text-muted-foreground">-</span>}</td>
                  <td><StatusBadge status={l.status} />{l.ltc_flip_flag && l.status !== "FLIPPED_TO_LTC" && <Badge tone="success" className="ml-1">LTC</Badge>}</td>
                  <td className="max-w-40 truncate">{l.owner}</td>
                  <td className="pr-2"><Link to={`/lines/${l.line_id}`} aria-label={`Open ${l.line_id}`} className="flex items-center gap-1 text-muted-foreground hover:text-primary">
                    {l.comment_count > 0 && <span className="flex items-center gap-0.5 text-ui-xs"><MessageSquare size={12} />{l.comment_count}</span>}<ChevronRight size={15} /></Link></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <AssignModal open={assignOpen} onClose={() => setAssignOpen(false)} lineIds={[...sel]} onDone={() => { setSel(new Set()); reload(); }} />
    </div>
  );
}
