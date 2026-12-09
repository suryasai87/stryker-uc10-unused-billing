import { CheckCircle2, Clock, XCircle } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { TypeBadge } from "@/components/badges";
import { SourcePill } from "@/components/SourcePill";
import { Badge, Button, Card, Empty, ErrorNote, Field, inputCls, Modal, PageHeader, Skeleton, Tabs, useToast } from "@/components/ui";
import { bumpData, post, useApi, type Envelope } from "@/lib/api";
import { cx, dateTime, ROLE_LABEL, usd } from "@/lib/format";
import type { Approval } from "@/lib/types";

interface Resp extends Envelope { requests: Approval[]; thresholds: Record<string, number>; approval_sla_days: number }

function Steps({ a }: { a: Approval }) {
  return (
    <div className="flex flex-wrap items-center gap-1 text-ui-xs">
      {a.steps.map((s, i) => {
        const d = a.decisions.find((x) => x.step === i);
        const state = d ? (d.decision === "APPROVE" ? "ok" : "no") : a.status === "PENDING" && i === a.current_step ? "now" : "todo";
        return (
          <span key={i} className={cx("inline-flex items-center gap-1 rounded-full border px-2 py-0.5",
            state === "ok" ? "border-success/40 text-success" : state === "no" ? "border-destructive/40 text-destructive" : state === "now" ? "border-warning/50 text-warning" : "border-border text-muted-foreground")}>
            {state === "ok" ? <CheckCircle2 size={11} /> : state === "no" ? <XCircle size={11} /> : <Clock size={11} />}
            {i + 1}. {ROLE_LABEL[s] ?? s}{d ? ` · ${d.by}` : ""}
          </span>
        );
      })}
    </div>
  );
}

export default function Approvals() {
  const [tab, setTab] = useState<"PENDING" | "DONE" | "ALL">("PENDING");
  const { data, error, loading, reload } = useApi<Resp>("/api/approvals");
  const [act, setAct] = useState<{ a: Approval; decision: "APPROVE" | "REJECT" | "CANCEL" } | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const toast = useToast();
  const rows = (data?.requests ?? []).filter((a) => tab === "ALL" || (tab === "PENDING" ? a.status === "PENDING" : a.status !== "PENDING"));
  const submit = async () => {
    if (!act) return;
    setBusy(true); setErr(null);
    try {
      if (act.decision === "CANCEL") await post(`/api/approvals/${act.a.id}/cancel`, { note });
      else await post(`/api/approvals/${act.a.id}/decision`, { decision: act.decision, note: note || null, expected_version: act.a.version });
      toast(`Request #${act.a.id} ${act.decision === "APPROVE" ? "approved" : act.decision === "REJECT" ? "rejected" : "cancelled"}`);
      setAct(null); setNote(""); bumpData(); reload();
    } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  };
  const t = data?.thresholds;
  return (
    <div className="space-y-4">
      <PageHeader title="Approvals" subtitle="Maker-checker approval of write-offs, reclassifications and large manual adjustments. Routing follows the USD thresholds of the active policy; the maker can never approve their own request."
        right={<SourcePill env={data} />} />
      {t && (
        <Card className="!p-3">
          <div className="flex flex-wrap gap-4 text-ui-sm">
            <span><b>Write-off &lt; {usd(t.finance_max_usd)}</b>: Finance</span>
            <span><b>{usd(t.finance_max_usd)} - {usd(t.finance_lead_max_usd)}</b>: Finance Lead</span>
            <span><b>&ge; {usd(t.finance_lead_max_usd)}</b>: Finance Lead, then the Country Manager</span>
            <span><b>Reclassification</b>: Finance Lead (+ CM above {usd(t.finance_lead_max_usd)})</span>
            <span className="text-muted-foreground">Reminder after {data?.approval_sla_days} days pending, escalation after 5.</span>
          </div>
        </Card>
      )}
      <Tabs value={tab} onChange={setTab} items={[{ key: "PENDING", label: `Pending (${(data?.requests ?? []).filter((a) => a.status === "PENDING").length})` }, { key: "DONE", label: "Decided" }, { key: "ALL", label: "All" }]} />
      <ErrorNote error={error} onRetry={reload} />
      {loading && !data ? <Skeleton rows={6} /> : rows.length === 0 ? <Empty title="No approval requests here" /> : (
        <div className="grid gap-3 lg:grid-cols-2" data-testid="approvals-list">
          {rows.map((a) => (
            <Card key={a.id} className={cx(a.overdue && "border-destructive/50")}>
              <div className="flex flex-wrap items-center gap-2">
                <b className="text-ui-md">#{a.id} {a.request_type.replaceAll("_", " ").toLowerCase()}</b>
                <Badge tone={a.status === "APPROVED" ? "success" : a.status === "REJECTED" ? "danger" : a.status === "PENDING" ? "warning" : "neutral"}>{a.status}</Badge>
                {a.overdue && <Badge tone="danger">overdue · {a.age_days} d</Badge>}
                <span className="ml-auto text-ui-lg font-bold tabular">{usd(a.amount_usd)}</span>
              </div>
              {a.line && (
                <div className="mt-1 flex flex-wrap items-center gap-1.5 text-ui-sm">
                  <Link to={`/lines/${a.line_id}`} className="font-mono text-primary hover:underline">{a.line_id}</Link>
                  {a.line.customer_type && <TypeBadge t={a.line.customer_type} />}<span>{a.line.customer_name}</span><span className="text-muted-foreground">· {a.line.country_code} · {a.line.sku} · {a.line.unused_qty} unused · {a.line.ageing_days} d</span>
                </div>
              )}
              <div className="mt-2 text-ui-sm">{a.reason}</div>
              {typeof a.payload?.target === "string" && <div className="text-ui-xs text-muted-foreground">Reclassify to: {String(a.payload.target)}</div>}
              {a.request_type === "MANUAL_ADJUSTMENT" && <div className="text-ui-xs text-muted-foreground">Used qty {String(a.payload?.old_value)} → {String(a.payload?.new_value)}</div>}
              <div className="mt-2"><Steps a={a} /></div>
              <div className="mt-1 text-ui-xs text-muted-foreground">Requested by {a.requested_by} · {dateTime(a.requested_at)}</div>
              {a.decisions.filter((d) => d.note).map((d, i) => <div key={i} className="text-ui-xs text-muted-foreground">“{d.note}” - {d.by}</div>)}
              {a.status === "PENDING" && (
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  {a.can_decide ? (
                    <>
                      <Button variant="success" onClick={() => { setNote(""); setAct({ a, decision: "APPROVE" }); }}><CheckCircle2 size={14} />Approve step {a.current_step + 1}</Button>
                      <Button variant="danger" onClick={() => { setNote(""); setAct({ a, decision: "REJECT" }); }}><XCircle size={14} />Reject</Button>
                    </>
                  ) : <span className="text-ui-xs text-muted-foreground">{a.why_not}</span>}
                  {a.is_maker && <Button variant="ghost" onClick={() => { setNote(""); setAct({ a, decision: "CANCEL" }); }}>Cancel request</Button>}
                </div>
              )}
            </Card>
          ))}
        </div>
      )}
      <Modal open={!!act} onClose={() => setAct(null)} title={act ? `${act.decision === "APPROVE" ? "Approve" : act.decision === "REJECT" ? "Reject" : "Cancel"} request #${act.a.id}` : ""}>
        <div className="space-y-3">
          <Field label={act?.decision === "APPROVE" ? "Note (optional)" : "Reason (required)"}><textarea name="note" className={inputCls} rows={3} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
          <ErrorNote error={err} />
          <div className="flex justify-end gap-2"><Button onClick={() => setAct(null)}>Close</Button>
            <Button variant={act?.decision === "APPROVE" ? "success" : "danger"} busy={busy} onClick={submit}>Confirm</Button></div>
        </div>
      </Modal>
    </div>
  );
}
