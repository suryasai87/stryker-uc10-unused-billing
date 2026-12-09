import { Mail, MessagesSquare, Play } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { SourcePill } from "@/components/SourcePill";
import { Badge, Button, Card, compactCls, Empty, ErrorNote, PageHeader, Skeleton, useToast } from "@/components/ui";
import { bumpData, post, useApi, type Envelope } from "@/lib/api";
import { cx, dateTime } from "@/lib/format";
import { can, useMe } from "@/lib/me";

interface Msg { id: number; rule_id: string | null; kind: string; channels: string[]; recipients: string[]; subject: string; body: string; line_id: string | null; entity_id: string | null; country_code: string | null; status: string; attempts: number; error: string | null; created_at: string; sent_at: string | null }
interface Rule { rule_id: string; name: string; description: string; kind: string; entity: string; level: number; threshold_days: number; recipients: string[]; channels: string[]; active: boolean; updated_by: string | null; updated_at: string }
interface Resp extends Envelope { messages: Msg[]; rules: Rule[]; adapters: { teams: boolean; smtp: boolean } }

export default function Notifications() {
  const { data, error, loading, reload } = useApi<Resp>("/api/notifications");
  const { me } = useMe();
  const toast = useToast();
  const [kind, setKind] = useState("");
  const [sel, setSel] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const msgs = (data?.messages ?? []).filter((m) => !kind || m.kind === kind);
  const cur = msgs.find((m) => m.id === sel) ?? msgs[0];
  const sweep = async () => {
    setBusy(true); setErr(null);
    try {
      const r = await post<{ fired: Record<string, number>; delivered: Record<string, number> }>("/api/notifications/sweep");
      const n = Object.values(r.fired).reduce((a, b) => a + b, 0);
      toast(n ? `Sweep queued ${n} new message(s)` : "Sweep ran - nothing new to send (every message is idempotent)");
      bumpData(); reload();
    } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  };
  const toggleRule = async (r: Rule) => {
    try { await post(`/api/notifications/rules/${r.rule_id}`, { active: !r.active, reason: `${r.active ? "Paused" : "Re-enabled"} from the Notifications page` }); reload(); }
    catch (e) { setErr(e as Error); }
  };
  return (
    <div className="space-y-4">
      <PageHeader title="Notifications" subtitle="Reminders and escalations computed by rules on real timestamps (SLA due dates, approval and review ages). Teams and e-mail adapters deliver when configured; otherwise each message is recorded here as SIMULATED."
        right={<>{can(me, "notify.sweep") && <Button variant="primary" busy={busy} onClick={sweep}><Play size={14} />Run sweep now</Button>}<SourcePill env={data} /></>} />
      <ErrorNote error={error ?? err} onRetry={reload} />
      {data && (
        <div className="flex flex-wrap gap-2 text-ui-sm">
          <Badge tone={data.adapters.teams ? "success" : "warning"}><MessagesSquare size={12} />Teams webhook {data.adapters.teams ? "configured" : "not configured - simulated"}</Badge>
          <Badge tone={data.adapters.smtp ? "success" : "warning"}><Mail size={12} />SMTP {data.adapters.smtp ? "configured" : "not configured - simulated"}</Badge>
        </div>
      )}
      {loading && !data ? <Skeleton rows={8} /> : data && (
        <>
          <div className="grid gap-4 xl:grid-cols-5">
            <Card className="xl:col-span-2" title={`Outbox (${msgs.length})`} action={
              <select aria-label="Kind" name="kind" className={cx(compactCls, "w-40")} value={kind} onChange={(e) => setKind(e.target.value)}>
                <option value="">All kinds</option>{["REMINDER", "ESCALATION", "APPROVAL_REQUEST", "DIGEST", "ASSIGNMENT"].map((k) => <option key={k}>{k}</option>)}
              </select>}>
              {msgs.length === 0 ? <Empty title="No messages yet">Run the sweep to evaluate the rules.</Empty> : (
                <div className="max-h-[560px] space-y-1 overflow-y-auto" data-testid="outbox">
                  {msgs.map((m) => (
                    <button key={m.id} onClick={() => setSel(m.id)} className={cx("w-full rounded-lg border p-2 text-left text-ui-sm transition", cur?.id === m.id ? "border-primary/60 bg-primary/10" : "border-border hover:bg-muted/40")}>
                      <div className="flex items-center gap-1.5"><Badge tone={m.kind === "ESCALATION" ? "danger" : m.kind === "REMINDER" ? "warning" : "info"}>{m.kind}</Badge>
                        <Badge tone={m.status === "SENT" ? "success" : m.status === "FAILED" ? "danger" : "neutral"}>{m.status}</Badge><span className="ml-auto text-ui-xs text-muted-foreground">{dateTime(m.created_at)}</span></div>
                      <div className="mt-1 line-clamp-2">{m.subject}</div>
                    </button>
                  ))}
                </div>
              )}
            </Card>
            <Card className="xl:col-span-3" title="Message">
              {cur ? (
                <div className="space-y-2 text-ui-sm">
                  <div className="text-ui-md font-semibold">{cur.subject}</div>
                  <div className="flex flex-wrap gap-1.5 text-ui-xs">{cur.channels.map((c) => <Badge key={c} tone="info">{c}</Badge>)}{cur.rule_id && <Badge>{cur.rule_id}</Badge>}{cur.country_code && <Badge>{cur.country_code}</Badge>}</div>
                  <div><span className="text-muted-foreground">To:</span> {cur.recipients.join("; ")}</div>
                  <div className="whitespace-pre-wrap rounded-lg border border-border bg-muted/40 p-3">{cur.body}</div>
                  <div className="text-ui-xs text-muted-foreground">Queued {dateTime(cur.created_at)} · {cur.status}{cur.sent_at ? ` ${dateTime(cur.sent_at)}` : ""} · attempts {cur.attempts}{cur.error ? ` · ${cur.error}` : ""}</div>
                  {cur.line_id && <Link to={`/lines/${cur.line_id}`} className="text-primary hover:underline">Open {cur.line_id} →</Link>}
                </div>
              ) : <div className="text-muted-foreground">Select a message.</div>}
            </Card>
          </div>
          <Card title="Reminder & escalation rules">
            <div className="overflow-x-auto">
              <table className="w-full text-ui-sm">
                <thead className="text-left text-ui-xs uppercase text-muted-foreground"><tr><th className="py-1.5">Rule</th><th>Fires when</th><th>Threshold</th><th>Recipients</th><th>Channels</th><th>Active</th></tr></thead>
                <tbody>{data.rules.map((r) => (
                  <tr key={r.rule_id} className="border-t border-border">
                    <td className="py-1.5"><div className="font-semibold">{r.name}</div><div className="font-mono text-ui-xs text-muted-foreground">{r.rule_id} · {r.kind} L{r.level}</div></td>
                    <td className="max-w-md text-muted-foreground">{r.description}</td>
                    <td className="tabular">{r.threshold_days} d</td><td className="text-ui-xs">{r.recipients.join(", ")}</td><td className="text-ui-xs">{r.channels.join(", ")}</td>
                    <td>{can(me, "admin") ? <button onClick={() => void toggleRule(r)} className={cx("rounded-full px-2 py-0.5 text-ui-xs font-semibold", r.active ? "bg-success/20 text-success" : "bg-muted text-muted-foreground")}>{r.active ? "On" : "Off"}</button>
                      : <Badge tone={r.active ? "success" : "neutral"}>{r.active ? "On" : "Off"}</Badge>}</td>
                  </tr>))}</tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
