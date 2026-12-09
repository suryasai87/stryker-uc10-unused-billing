import { Check, Pencil } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { BucketBadge, PriorityBadge, TypeBadge } from "@/components/badges";
import { SourcePill } from "@/components/SourcePill";
import { Badge, Button, Card, ErrorNote, Field, inputCls, Modal, PageHeader, Skeleton, Stat, Tabs, useToast } from "@/components/ui";
import { bumpData, post, useApi, type Envelope } from "@/lib/api";
import { cx, dateTime, usd } from "@/lib/format";
import type { Line } from "@/lib/types";

export function FactorBars({ line }: { line: Line }) {
  const p = line.priority!;
  return (
    <div className="space-y-1.5">
      {p.factors.map((f) => (
        <div key={f.factor} className="text-ui-xs">
          <div className="flex justify-between"><span className="text-muted-foreground">{f.factor} · {f.value}</span><b className="tabular">{f.points}/{f.max}</b></div>
          <div className="h-1.5 rounded bg-muted"><div className="h-1.5 rounded bg-primary" style={{ width: `${(f.points / Math.max(1, f.max)) * 100}%` }} /></div>
        </div>
      ))}
      <div className="pt-1 text-ui-xs text-muted-foreground">{p.explanation}</div>
    </div>
  );
}

export function PriorityDecision({ line, canDecide, onDone }: { line: Line; canDecide: boolean; onDone: () => void }) {
  const p = line.priority!;
  const [open, setOpen] = useState(false);
  const [pr, setPr] = useState(p.recommended === "P1" ? "P2" : "P1");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const toast = useToast();
  const send = async (decision: "CONFIRM" | "OVERRIDE") => {
    setBusy(true); setErr(null);
    try {
      await post(`/api/priority/${line.line_id}/decision`, decision === "CONFIRM" ? { decision } : { decision, priority: pr, reason });
      toast(decision === "CONFIRM" ? `${line.line_id}: ${p.recommended} confirmed` : `${line.line_id}: overridden to ${pr}`);
      setOpen(false); bumpData(); onDone();
    } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  };
  return (
    <Card title={<span className="flex items-center gap-2">Priority <PriorityBadge p={p.effective} /> <span className="text-ui-xs font-normal text-muted-foreground">score {p.score}/100</span></span>}>
      <FactorBars line={line} />
      <div className="mt-3 rounded-lg bg-muted p-2 text-ui-xs">
        Recommended <b>{p.recommended}</b> · {p.review === "PENDING_REVIEW" ? <Badge tone="warning">awaiting Finance Lead</Badge>
          : <>{p.review === "CONFIRMED" ? "confirmed" : `overridden to ${p.confirmed}`} by {p.decided_by} · {dateTime(p.decided_at)}{p.reason ? ` - "${p.reason}"` : ""}</>}
        {p.drift && <div className="mt-1 text-warning">The recommendation changed since the last review - please re-confirm.</div>}
      </div>
      {canDecide && (
        <div className="mt-3 flex gap-2">
          <Button variant="primary" busy={busy && !open} onClick={() => send("CONFIRM")}><Check size={14} />Confirm {p.recommended}</Button>
          <Button onClick={() => setOpen(true)}><Pencil size={14} />Override</Button>
        </div>
      )}
      <ErrorNote error={open ? null : err} />
      <Modal open={open} onClose={() => setOpen(false)} title={`Override priority of ${line.line_id}`}>
        <div className="space-y-3">
          <Field label="New priority"><select name="priority" className={inputCls} value={pr} onChange={(e) => setPr(e.target.value)}>
            {["P1", "P2", "P3", "P4"].filter((x) => x !== p.recommended).map((x) => <option key={x}>{x}</option>)}</select></Field>
          <Field label="Reason (required, kept in the history)"><textarea name="reason" className={inputCls} rows={3} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
          <ErrorNote error={err} />
          <div className="flex justify-end gap-2"><Button onClick={() => setOpen(false)}>Cancel</Button><Button variant="primary" busy={busy} onClick={() => send("OVERRIDE")}>Override</Button></div>
        </div>
      </Modal>
    </Card>
  );
}

interface Review extends Envelope { lines: Line[]; pending: number; drift: number; distribution: Record<string, { recommended: number; effective: number }>; policy_version: number; policy: Record<string, unknown>; can_decide: boolean }

export default function PriorityReview() {
  const { data, error, loading, reload } = useApi<Review>("/api/priority/review");
  const [tab, setTab] = useState<"pending" | "all">("pending");
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const [focus, setFocus] = useState<string | null>(null);
  const toast = useToast();
  const rows = useMemo(() => (data?.lines ?? []).filter((l) => tab === "all" || l.priority?.review === "PENDING_REVIEW" || l.priority?.drift)
    .sort((a, b) => (b.priority?.score ?? 0) - (a.priority?.score ?? 0)), [data, tab]);
  const focused = data?.lines.find((l) => l.line_id === focus) ?? rows[0];
  const bulk = async () => {
    setBusy(true); setErr(null);
    try { const r = await post<{ confirmed: string[] }>("/api/priority/bulk-confirm", { line_ids: [...sel] }); toast(`Confirmed ${r.confirmed.length} recommendation(s)`); setSel(new Set()); bumpData(); reload(); }
    catch (e) { setErr(e as Error); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-4">
      <PageHeader title="Priority review" subtitle="The rule recommends a priority from billing value, ageing bucket and customer type (high-value, long-outstanding lines at strategic key accounts score highest). The Finance Lead confirms or overrides with a reason; every decision is kept."
        right={<SourcePill env={data} />} />
      <ErrorNote error={error ?? err} onRetry={reload} />
      {loading && !data ? <Skeleton rows={8} /> : data && (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat label="Awaiting review" value={data.pending} tone="warning" hint={`policy v${data.policy_version}`} />
            <Stat label="Recommendation changed" value={data.drift} tone="info" hint="since the last review" />
            {(["P1", "P2"] as const).map((p) => <Stat key={p} label={`${p} lines (in force)`} value={data.distribution[p]?.effective ?? 0} tone={p === "P1" ? "danger" : "primary"} hint={`${data.distribution[p]?.recommended ?? 0} recommended`} />)}
          </div>
          <div className="grid gap-4 xl:grid-cols-3">
            <Card className="xl:col-span-2" title={<Tabs value={tab} onChange={setTab} items={[{ key: "pending", label: "Needs review" }, { key: "all", label: "All open lines" }]} />}
              action={data.can_decide && <Button variant="primary" busy={busy} disabled={!sel.size} onClick={bulk}><Check size={14} />Confirm selected ({sel.size})</Button>}>
              <div className="overflow-x-auto">
                <table className="w-full text-ui-sm" data-testid="priority-table">
                  <thead className="text-left text-ui-xs uppercase text-muted-foreground"><tr>
                    {data.can_decide && <th className="w-8"></th>}<th className="py-1.5">Line</th><th>Customer</th><th>Age</th><th className="text-right">Unused USD</th><th>Score</th><th>Rec.</th><th>In force</th><th>Review</th></tr></thead>
                  <tbody>{rows.map((l) => (
                    <tr key={l.line_id} onClick={() => setFocus(l.line_id)} className={cx("cursor-pointer border-t border-border hover:bg-muted/40", focused?.line_id === l.line_id && "bg-primary/10")}>
                      {data.can_decide && <td><input type="checkbox" aria-label={`Select ${l.line_id}`} checked={sel.has(l.line_id)} onClick={(e) => e.stopPropagation()}
                        onChange={() => setSel((s) => { const n = new Set(s); if (n.has(l.line_id)) n.delete(l.line_id); else n.add(l.line_id); return n; })} /></td>}
                      <td className="py-1.5 font-mono"><Link to={`/lines/${l.line_id}`} className="text-primary hover:underline" onClick={(e) => e.stopPropagation()}>{l.line_id}</Link></td>
                      <td><div className="flex items-center gap-1"><TypeBadge t={l.customer_type} /><span className="max-w-48 truncate">{l.customer_name}</span></div></td>
                      <td><BucketBadge b={l.ageing_bucket} /></td>
                      <td className="text-right tabular">{usd(l.unused_value_usd)}</td>
                      <td className="tabular">{l.priority?.score}</td>
                      <td><PriorityBadge p={l.priority?.recommended} /></td>
                      <td><PriorityBadge p={l.priority?.effective} /></td>
                      <td>{l.priority?.review === "PENDING_REVIEW" ? <Badge tone="warning">pending</Badge> : l.priority?.drift ? <Badge tone="info">changed</Badge> : <Badge tone="success">{l.priority?.review.toLowerCase()}</Badge>}</td>
                    </tr>))}</tbody>
                </table>
                {rows.length === 0 && <div className="p-4 text-center text-ui-sm text-muted-foreground">Nothing awaiting review.</div>}
              </div>
            </Card>
            <div>{focused?.priority && <PriorityDecision key={focused.line_id + focused.version} line={focused} canDecide={data.can_decide} onDone={reload} />}</div>
          </div>
        </>
      )}
    </div>
  );
}
