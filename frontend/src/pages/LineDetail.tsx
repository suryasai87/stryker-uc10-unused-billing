import { ArrowLeft, CheckCircle2, CornerDownRight, FileWarning, GitCommit, History, MessageSquare, PackageCheck, Repeat, Scale, UserPlus } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { BucketBadge, PriorityBadge, StatusBadge, TypeBadge } from "@/components/badges";
import { SourcePill } from "@/components/SourcePill";
import { Badge, Button, Card, ErrorNote, Field, inputCls, Modal, PageHeader, Skeleton, Tabs, useToast } from "@/components/ui";
import { ApiError, bumpData, post, useApi, type Envelope } from "@/lib/api";
import { cx, date, dateTime, money, STATUS_LABEL, usd } from "@/lib/format";
import type { Approval, Line } from "@/lib/types";
import { AssignModal } from "./Worklist";
import { PriorityDecision } from "./PriorityReview";

type Row = Record<string, unknown>;
interface Detail extends Envelope {
  line: Line;
  allowed: Record<string, boolean | string[]> & { status_options: string[] };
  trace: { so_lines: Row[]; credit_lines: Row[]; ar_documents: Row[]; consignment_stock: Row[]; ltc_agreement_lines: Row[]; active_agreements: string[] };
  comments: { id: string; parent_id: string | null; body: string; author: string; author_role: string; created_at: string; source: string; category: string | null }[];
  history: { id: number; at: string; actor: string; actor_role: string; entity_type: string; action: string; field: string | null; old_value: string | null; new_value: string | null; reason: string | null }[];
  approvals: Approval[];
  manual_updates: Row[];
  priority_decisions: Row[];
}

const DQ_TEXT: Record<string, string> = {
  DUPLICATE_IN_WORKBOOK: "The workbook carried this line more than once; the duplicate rows were folded in.",
  WORKBOOK_QTY_MISMATCH: "The workbook's billed quantity disagrees with JDE F4211; JDE is used.",
  WORKBOOK_STALE_STATUS: "JDE already posted a credit memo while the workbook still showed the line as open.",
  LTC_FLAG_UNCONFIRMED: "The workbook says flipped to LTC but no LTC agreement line records the flip.",
  FLIP_CREDIT_MEMO_PENDING: "Flipped to LTC but the reversing credit memo is not posted in JDE yet.",
  FLIP_OUTSIDE_AGREEMENT_TERM: "The flip date falls outside the LTC agreement term.",
  FLIP_STOCK_NOT_IN_CONSIGNMENT: "Flipped, but no stock of the SKU is in the customer's consignment location (F41021).",
};

function Mini({ rows, cols, highlight }: { rows: Row[]; cols: [string, string][]; highlight?: (r: Row) => boolean }) {
  if (!rows.length) return <div className="text-ui-sm text-muted-foreground">None.</div>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-ui-xs">
        <thead className="text-left text-muted-foreground"><tr>{cols.map(([, h]) => <th key={h} className="py-1 pr-3 font-medium">{h}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => (
          <tr key={i} className={cx("border-t border-border", highlight?.(r) && "bg-primary/10")}>
            {cols.map(([k]) => <td key={k} className="py-1 pr-3 font-mono">{r[k] === null || r[k] === undefined ? "-" : String(r[k])}</td>)}
          </tr>))}</tbody>
      </table>
    </div>
  );
}

function ActionModal({ title, open, onClose, onSubmit, children, submitLabel, tone = "primary" }: { title: string; open: boolean; onClose: () => void; onSubmit: () => Promise<void>; children: ReactNode; submitLabel: string; tone?: "primary" | "danger" | "success" }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const go = async () => {
    setBusy(true); setErr(null);
    try { await onSubmit(); onClose(); } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  };
  return (
    <Modal open={open} onClose={onClose} title={title}>
      <div className="space-y-3">{children}<ErrorNote error={err} />
        {err instanceof ApiError && err.status === 409 && <div className="text-ui-xs text-warning">Someone changed this line - close and reload to see the latest version.</div>}
        <div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button variant={tone} busy={busy} onClick={go}>{submitLabel}</Button></div>
      </div>
    </Modal>
  );
}

function Actions({ d, reload }: { d: Detail; reload: () => void }) {
  const l = d.line, a = d.allowed;
  const toast = useToast();
  const [m, setM] = useState<string | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const v = (k: string) => form[k] ?? "";
  const setF = (k: string, val: string) => setForm((f) => ({ ...f, [k]: val }));
  const done = (msg: string) => { toast(msg); setForm({}); bumpData(); reload(); };
  const open = (k: string, init: Record<string, string> = {}) => { setForm(init); setM(k); };
  const ev = l.version;
  return (
    <Card title="Actions">
      <div className="grid grid-cols-2 gap-2">
        {a.set_status && <Button onClick={() => open("status", { status: a.status_options[0] ?? "", open_action: l.open_action ?? "" })}><Repeat size={14} />Update status</Button>}
        {a.assign && <Button onClick={() => setM("assign")}><UserPlus size={14} />Reassign</Button>}
        {a.resolve && <Button variant="success" onClick={() => open("resolve", { resolution: "CREDIT_ISSUED" })}><CheckCircle2 size={14} />Resolve</Button>}
        {a.flip && <Button onClick={() => open("flip", { agreement_id: d.trace.active_agreements[0] ?? "", flip_date: new Date().toISOString().slice(0, 10) })}><PackageCheck size={14} />Flip to LTC</Button>}
        {a.manual_update && <Button onClick={() => open("manual", { field: "used_qty", new_value: String(l.used_qty) })}><GitCommit size={14} />Manual update</Button>}
        {a.request_write_off && <Button variant="danger" onClick={() => open("writeoff")}><FileWarning size={14} />Request write-off</Button>}
        {a.request_reclass && <Button onClick={() => open("reclass", { target: "Sample / demo stock" })}><Scale size={14} />Request reclass</Button>}
      </div>
      {!l.is_open && <div className="mt-2 text-ui-sm text-muted-foreground">Closed: {STATUS_LABEL[l.status]}{l.resolution_note ? ` - ${l.resolution_note}` : ""}.</div>}
      {l.pending_approval && <div className="mt-2 text-ui-sm text-warning">Awaiting approval #{l.pending_approval.id} ({l.pending_approval.type.replace("_", " ").toLowerCase()}): step {l.pending_approval.step + 1} of {l.pending_approval.steps.length} ({l.pending_approval.steps.join(" -> ")}). Actions are locked until it is decided.</div>}

      <ActionModal title="Update status" open={m === "status"} onClose={() => setM(null)} submitLabel="Save"
        onSubmit={async () => { await post(`/api/lines/${l.line_id}/status`, { status: v("status"), open_action: v("open_action"), note: v("note") || null, expected_version: ev }); done("Status updated"); }}>
        <Field label="New status"><select name="status" className={inputCls} value={v("status")} onChange={(e) => setF("status", e.target.value)}>
          {a.status_options.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}</select></Field>
        <Field label="Open action"><input name="open_action" className={inputCls} value={v("open_action")} onChange={(e) => setF("open_action", e.target.value)} /></Field>
        <Field label="Note"><textarea name="note" className={inputCls} rows={2} value={v("note")} onChange={(e) => setF("note", e.target.value)} /></Field>
      </ActionModal>
      <ActionModal title="Resolve line" open={m === "resolve"} onClose={() => setM(null)} submitLabel="Resolve" tone="success"
        onSubmit={async () => { await post(`/api/lines/${l.line_id}/resolve`, { resolution: v("resolution"), reference: v("reference") || null, note: v("note"), expected_version: ev }); done(`${l.line_id} resolved`); }}>
        <Field label="Resolution"><select name="resolution" className={inputCls} value={v("resolution")} onChange={(e) => setF("resolution", e.target.value)}>
          <option value="CREDIT_ISSUED">Credit issued (and stock returned)</option><option value="USAGE_CONFIRMED">Usage confirmed - billing correct</option><option value="REBILLED">Re-billed to the correct order</option></select></Field>
        <Field label="Reference (credit memo / RMA / order)"><input name="reference" className={inputCls} value={v("reference")} onChange={(e) => setF("reference", e.target.value)} /></Field>
        <Field label="Resolution note (required)"><textarea name="note" className={inputCls} rows={2} value={v("note")} onChange={(e) => setF("note", e.target.value)} /></Field>
      </ActionModal>
      <ActionModal title="Flip to Long-Term Consignment" open={m === "flip"} onClose={() => setM(null)} submitLabel="Record flip"
        onSubmit={async () => { await post(`/api/lines/${l.line_id}/flip`, { agreement_id: v("agreement_id"), flip_date: v("flip_date"), reference: v("reference") || null, note: v("note"), expected_version: ev }); done(`${l.line_id} flipped to LTC`); }}>
        <p className="text-ui-sm text-muted-foreground">Converts the {l.unused_qty} unused unit(s) into consignment stock under an Active LTC agreement instead of credit-and-return. Use when JDE / the agreement system is not updated yet (controlled manual update).</p>
        <Field label="LTC agreement"><select name="agreement_id" className={inputCls} value={v("agreement_id")} onChange={(e) => setF("agreement_id", e.target.value)}>
          {d.trace.active_agreements.length === 0 && <option value="">No Active agreement for this customer</option>}
          {d.trace.active_agreements.map((x) => <option key={x} value={x}>{x}</option>)}</select></Field>
        <Field label="Flip date"><input type="date" name="flip_date" className={inputCls} value={v("flip_date")} onChange={(e) => setF("flip_date", e.target.value)} /></Field>
        <Field label="Reference"><input name="reference" className={inputCls} value={v("reference")} onChange={(e) => setF("reference", e.target.value)} /></Field>
        <Field label="Justification (required)"><textarea name="note" className={inputCls} rows={2} value={v("note")} onChange={(e) => setF("note", e.target.value)} /></Field>
      </ActionModal>
      <ActionModal title="Controlled manual update" open={m === "manual"} onClose={() => setM(null)} submitLabel="Submit"
        onSubmit={async () => {
          const r = await post<{ approval_request_id?: number }>(`/api/lines/${l.line_id}/manual-update`, { field: v("field"), new_value: v("field") === "used_qty" ? Number(v("new_value")) : v("new_value"), reason: v("reason"), evidence: v("evidence") || null, expected_version: ev });
          done(r.approval_request_id ? `Submitted for Finance Lead approval (#${r.approval_request_id})` : "Manual update applied");
        }}>
        <p className="text-ui-sm text-muted-foreground">Only allow-listed fields; a reason is mandatory. Raising the used quantity lowers exposure - changes worth USD 5,000 or more go to the Finance Lead for approval.</p>
        <Field label="Field"><select name="field" className={inputCls} value={v("field")} onChange={(e) => setF("field", e.target.value)}>
          <option value="used_qty">Used quantity (usage sheet)</option><option value="credit_reference">Credit memo / RMA reference</option></select></Field>
        <Field label={v("field") === "used_qty" ? `New used quantity (0 - ${l.billed_qty})` : "Reference"}>
          <input name="new_value" type={v("field") === "used_qty" ? "number" : "text"} min={0} max={l.billed_qty} className={inputCls} value={v("new_value")} onChange={(e) => setF("new_value", e.target.value)} /></Field>
        <Field label="Reason (required)"><textarea name="reason" className={inputCls} rows={2} value={v("reason")} onChange={(e) => setF("reason", e.target.value)} /></Field>
        <Field label="Evidence"><input name="evidence" className={inputCls} value={v("evidence")} onChange={(e) => setF("evidence", e.target.value)} placeholder="usage sheet no., e-mail, ticket" /></Field>
      </ActionModal>
      <ActionModal title={`Request write-off of ${usd(l.unused_value_usd)}`} open={m === "writeoff"} onClose={() => setM(null)} submitLabel="Submit for approval" tone="danger"
        onSubmit={async () => { await post(`/api/lines/${l.line_id}/approval-request`, { request_type: "WRITE_OFF", reason: v("reason"), expected_version: ev }); done("Write-off submitted for approval"); }}>
        <p className="text-ui-sm text-muted-foreground">Maker-checker: below USD 5,000 Finance approves, up to USD 25,000 the Finance Lead, above that the Finance Lead and then the Country Manager. You cannot approve your own request.</p>
        <Field label="Justification (required)"><textarea name="reason" className={inputCls} rows={3} value={v("reason")} onChange={(e) => setF("reason", e.target.value)} /></Field>
      </ActionModal>
      <ActionModal title="Request reclassification" open={m === "reclass"} onClose={() => setM(null)} submitLabel="Submit for approval"
        onSubmit={async () => { await post(`/api/lines/${l.line_id}/approval-request`, { request_type: "RECLASSIFICATION", target: v("target"), reason: v("reason"), expected_version: ev }); done("Reclassification submitted for approval"); }}>
        <Field label="Reclassify to"><select name="target" className={inputCls} value={v("target")} onChange={(e) => setF("target", e.target.value)}>
          {["Sample / demo stock", "Customer goodwill (sales budget)", "Price adjustment", "Freight / logistics claim", "Intercompany transfer"].map((t) => <option key={t}>{t}</option>)}</select></Field>
        <Field label="Justification (required)"><textarea name="reason" className={inputCls} rows={3} value={v("reason")} onChange={(e) => setF("reason", e.target.value)} /></Field>
      </ActionModal>
      <AssignModal open={m === "assign"} onClose={() => setM(null)} lineIds={[l.line_id]} onDone={() => { bumpData(); reload(); }} />
    </Card>
  );
}

function Comments({ d, reload }: { d: Detail; reload: () => void }) {
  const [body, setBody] = useState("");
  const [reply, setReply] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const roots = d.comments.filter((c) => !c.parent_id);
  const kids = (id: string) => d.comments.filter((c) => c.parent_id === id);
  const send = async () => {
    setBusy(true); setErr(null);
    try { await post(`/api/lines/${d.line.line_id}/comments`, { body, parent_id: reply }); setBody(""); setReply(null); reload(); }
    catch (e) { setErr(e as Error); } finally { setBusy(false); }
  };
  const item = (c: Detail["comments"][number], nested = false) => (
    <div key={c.id} className={cx("rounded-lg border border-border p-2.5", nested && "ml-6")}>
      <div className="flex flex-wrap items-center gap-1.5 text-ui-xs text-muted-foreground">
        {nested && <CornerDownRight size={12} />}<b className="text-foreground">{c.author}</b><span>· {c.author_role}</span><span>· {dateTime(c.created_at)}</span>
        {c.source === "POWER_APPS_LEGACY" ? <Badge>Power Apps (legacy)</Badge> : <Badge tone="primary">App</Badge>}
        {!c.id.startsWith("legacy:") && !nested && <button className="ml-auto text-primary hover:underline" onClick={() => setReply(c.id)}>Reply</button>}
      </div>
      <div className="mt-1 whitespace-pre-wrap text-ui-sm">{c.body}</div>
    </div>
  );
  return (
    <Card title={<span className="flex items-center gap-2"><MessageSquare size={15} />Comments ({d.comments.length})</span>}>
      <div className="space-y-2">
        {roots.length === 0 && <div className="text-ui-sm text-muted-foreground">No comments yet.</div>}
        {roots.map((c) => <div key={c.id} className="space-y-1.5">{item(c)}{kids(c.id).map((k) => item(k, true))}</div>)}
      </div>
      <div className="mt-3 space-y-2">
        {reply && <div className="text-ui-xs text-primary">Replying to comment #{reply} <button className="underline" onClick={() => setReply(null)}>cancel</button></div>}
        <textarea aria-label="New comment" name="comment" className={inputCls} rows={2} value={body} onChange={(e) => setBody(e.target.value)} placeholder="Add a business comment (replaces the Power Apps form)" />
        <ErrorNote error={err} />
        <div className="flex justify-end"><Button variant="primary" busy={busy} disabled={!body.trim()} onClick={send}>Post comment</Button></div>
      </div>
    </Card>
  );
}

export default function LineDetail() {
  const { lineId = "" } = useParams();
  const { data, error, loading, reload } = useApi<Detail>(`/api/lines/${encodeURIComponent(lineId)}`);
  const [tab, setTab] = useState<"trace" | "history" | "approvals">("trace");
  const l = data?.line;
  return (
    <div className="space-y-4">
      <Link to="/lines" className="inline-flex items-center gap-1 text-ui-sm text-muted-foreground hover:text-primary"><ArrowLeft size={14} />All lines</Link>
      <ErrorNote error={error} onRetry={reload} />
      {loading && !data ? <Skeleton rows={8} /> : data && l && (
        <>
          <PageHeader title={`${l.line_id} · ${l.customer_name}`}
            subtitle={<span className="flex flex-wrap items-center gap-1.5"><TypeBadge t={l.customer_type} />{l.country_name} · SO {l.so_number} ({l.so_type}) line {l.so_line_number} · invoice {l.invoice_number} of {date(l.invoice_date)} · {l.sku} {l.item_description}</span>}
            right={<><StatusBadge status={l.status} />{l.priority && <PriorityBadge p={l.priority.effective} />}<SourcePill env={data} /></>} />
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <Card className="!p-3"><div className="text-ui-xs text-muted-foreground">Billed vs used</div><div className="text-ui-xl font-bold tabular">{l.billed_qty} / {l.used_qty}</div><div className="text-ui-xs text-muted-foreground">{l.unused_qty} unused{l.used_qty_overridden ? " · used qty updated manually" : ""}</div></Card>
            <Card className="!p-3"><div className="text-ui-xs text-muted-foreground">Unused value</div><div className="text-ui-xl font-bold tabular">{usd(l.unused_value_usd)}</div><div className="text-ui-xs text-muted-foreground">{money(l.unused_value, l.currency_code)}</div></Card>
            <Card className="!p-3"><div className="text-ui-xs text-muted-foreground">Ageing</div><div className="flex items-center gap-2 text-ui-xl font-bold tabular">{l.ageing_days}d <BucketBadge b={l.ageing_bucket} /></div><div className="text-ui-xs text-muted-foreground">since invoice {date(l.invoice_date)}</div></Card>
            <Card className="!p-3"><div className="text-ui-xs text-muted-foreground">SLA</div><div className={cx("text-ui-xl font-bold tabular", l.sla?.breached && "text-destructive")}>{l.sla ? (l.sla.breached ? `${l.sla.days_past_due}d late` : `${l.sla.days_to_due}d left`) : "-"}</div><div className="text-ui-xs text-muted-foreground">{l.sla ? `${l.sla.sla_days}d from flag ${date(l.flagged_date)} · due ${date(l.sla.due_date)}` : "closed"}</div></Card>
            <Card className="!p-3"><div className="text-ui-xs text-muted-foreground">LTC</div><div className="text-ui-xl font-bold">{l.ltc_flip_flag ? "Flipped" : l.ltc_agreement_status === "Active" ? "Candidate" : "-"}</div><div className="text-ui-xs text-muted-foreground">{l.ltc_flip_date ? `on ${l.ltc_flip_date} · ` : ""}{l.ltc_agreement_id ?? "no agreement"}{l.ltc_agreement_status ? ` (${l.ltc_agreement_status})` : ""}</div></Card>
            <Card className="!p-3"><div className="text-ui-xs text-muted-foreground">Owner · open action</div><div className="truncate text-ui-md font-bold">{l.owner}</div><div className="truncate text-ui-xs text-muted-foreground">{l.open_action ?? "-"}</div></Card>
          </div>
          {l.dq_flags.length > 0 && (
            <div className="rounded-xl border border-warning/40 bg-warning/10 p-3 text-ui-sm">
              <div className="mb-1 font-semibold text-warning">Data-quality findings</div>
              {l.dq_flags.map((f) => <div key={f}><span className="font-mono text-ui-xs">{f}</span> - {DQ_TEXT[f] ?? f}</div>)}
            </div>
          )}
          <div className="grid gap-4 xl:grid-cols-3">
            <div className="space-y-4 xl:col-span-2">
              <Card title={<Tabs value={tab} onChange={setTab} items={[{ key: "trace", label: "SO / invoice / consignment trace" }, { key: "history", label: `Change history (${data.history.length})` }, { key: "approvals", label: `Approvals (${data.approvals.length})` }]} />}>
                {tab === "trace" && (
                  <div className="space-y-4">
                    <div><div className="mb-1 text-ui-sm font-semibold">JDE F4211 sales-order lines (SO {l.so_number})</div>
                      <Mini rows={data.trace.so_lines} highlight={(r) => r.so_line_key === l.so_line_key} cols={[["so_line_key", "Line key"], ["so_type_desc", "Type"], ["sku", "SKU"], ["qty_ordered", "Ordered"], ["qty_shipped", "Shipped"], ["unit_price", "Unit price"], ["extended_price", "Extended"], ["status_desc", "Status"], ["invoice_number", "Invoice"], ["lot_number", "Lot"]]} /></div>
                    <div><div className="mb-1 text-ui-sm font-semibold">Credit orders reversing this line</div>
                      <Mini rows={data.trace.credit_lines} cols={[["so_line_key", "Credit order"], ["line_type", "Line type"], ["qty_ordered", "Qty"], ["extended_price", "Amount"], ["status_desc", "Status"], ["invoice_number", "Credit memo"], ["reference", "Reference"]]} /></div>
                    <div><div className="mb-1 text-ui-sm font-semibold">JDE F03B11 AR documents</div>
                      <Mini rows={data.trace.ar_documents} cols={[["doc_number", "Document"], ["doc_type_desc", "Type"], ["invoice_date", "Date"], ["due_date", "Due"], ["gross_amount", "Gross"], ["open_amount", "Open"], ["pay_status_desc", "Pay status"], ["remark", "Remark"]]} /></div>
                    <div><div className="mb-1 text-ui-sm font-semibold">JDE F41021 consignment stock at the customer</div>
                      <Mini rows={data.trace.consignment_stock} highlight={(r) => r.sku === l.sku} cols={[["sku", "SKU"], ["branch_plant", "Branch"], ["location", "Location"], ["lot_number", "Lot"], ["on_hand_qty", "On hand"], ["available_qty", "Available"], ["last_updated", "Updated"]]} /></div>
                    <div><div className="mb-1 text-ui-sm font-semibold">LTC agreement lines</div>
                      <Mini rows={data.trace.ltc_agreement_lines} highlight={(r) => r.source_so_line_key === l.so_line_key} cols={[["agreement_id", "Agreement"], ["agreement_status", "Status"], ["sku", "SKU"], ["agreed_par_qty", "Par"], ["flip_date", "Flip date"], ["flipped_qty", "Flipped"], ["flip_reference", "Reference"]]} /></div>
                  </div>
                )}
                {tab === "history" && (
                  <ol className="space-y-2">
                    {data.history.length === 0 && <li className="text-ui-sm text-muted-foreground">No app changes yet.</li>}
                    {data.history.map((h) => (
                      <li key={h.id} className="flex gap-2 text-ui-sm"><History size={14} className="mt-0.5 shrink-0 text-muted-foreground" />
                        <div><b>{h.action.replaceAll("_", " ")}</b>{h.field ? <> · <span className="font-mono text-ui-xs">{h.field}</span></> : null}
                          {(h.old_value || h.new_value) && <span className="text-muted-foreground"> {h.old_value ?? "-"} → {h.new_value ?? "-"}</span>}
                          <div className="text-ui-xs text-muted-foreground">{dateTime(h.at)} · {h.actor} ({h.actor_role}){h.reason ? ` · ${h.reason}` : ""}</div></div></li>
                    ))}
                  </ol>
                )}
                {tab === "approvals" && (
                  <div className="space-y-2">
                    {data.approvals.length === 0 && <div className="text-ui-sm text-muted-foreground">No approval requests.</div>}
                    {data.approvals.map((a) => (
                      <div key={a.id} className="rounded-lg border border-border p-2.5 text-ui-sm">
                        <div className="flex items-center gap-2"><b>#{a.id} {a.request_type.replace("_", " ")}</b><Badge tone={a.status === "APPROVED" ? "success" : a.status === "REJECTED" ? "danger" : a.status === "PENDING" ? "warning" : "neutral"}>{a.status}</Badge><span className="ml-auto tabular">{usd(a.amount_usd)}</span></div>
                        <div className="text-ui-xs text-muted-foreground">by {a.requested_by} · {dateTime(a.requested_at)} · route {a.steps.join(" -> ")}</div>
                        <div className="mt-1">{a.reason}</div>
                        {a.decisions.map((x, i) => <div key={i} className="text-ui-xs text-muted-foreground">step {x.step + 1} {x.role}: {x.decision} by {x.by}{x.note ? ` - ${x.note}` : ""}</div>)}
                      </div>
                    ))}
                  </div>
                )}
              </Card>
              <Comments d={data} reload={reload} />
            </div>
            <div className="space-y-4">
              <Actions d={data} reload={reload} />
              {l.priority && <PriorityDecision line={l} canDecide={!!data.allowed.priority_decide} onDone={reload} />}
              <Card title="Manual updates">
                {data.manual_updates.length === 0 ? <div className="text-ui-sm text-muted-foreground">None.</div> : data.manual_updates.map((mu, i) => (
                  <div key={i} className="border-t border-border py-1.5 text-ui-sm first:border-0">
                    <span className="font-mono text-ui-xs">{String(mu.field)}</span> {String(mu.old_value ?? "-")} → {String(mu.new_value)} <Badge tone={mu.status === "APPLIED" ? "success" : mu.status === "REJECTED" ? "danger" : "warning"}>{String(mu.status)}</Badge>
                    <div className="text-ui-xs text-muted-foreground">{String(mu.submitted_by)} · {dateTime(String(mu.submitted_at))} · {String(mu.reason)}</div>
                  </div>))}
              </Card>
              <Card title="Line facts">
                <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-ui-sm">
                  {([["Reason", l.reason_code], ["Workbook", l.source_workbook], ["Flagged", date(l.flagged_date)], ["Case date", date(l.case_date)], ["Invoice status", l.invoice_pay_status ?? "-"], ["Credit", `${l.credit_status}${l.credit_memo_number ? ` · RM ${l.credit_memo_number}` : ""}`], ["Credit ref", l.credit_reference ?? "-"], ["Unit price", money(l.unit_price, l.currency_code)], ["Sales rep", l.sales_rep], ["Country manager", l.country_manager], ["Consignment on hand", String(l.consignment_on_hand ?? 0)], ["Version", String(l.version)]] as [string, string][]).map(([k, val]) => (
                    <div key={k} className="contents"><dt className="text-muted-foreground">{k}</dt><dd className="truncate" title={val}>{val}</dd></div>
                  ))}
                </dl>
                <div className="mt-2 text-ui-xs text-muted-foreground">{l.reason_text}</div>
              </Card>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
