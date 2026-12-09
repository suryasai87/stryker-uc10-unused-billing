import { Database, Hammer, RefreshCw, Send, Shield, Trash2, UploadCloud } from "lucide-react";
import { useState } from "react";
import { SourcePill } from "@/components/SourcePill";
import { Badge, Button, Card, ErrorNote, Field, inputCls, PageHeader, Skeleton, useToast } from "@/components/ui";
import { api, bumpData, post, useApi, type Envelope } from "@/lib/api";
import { COUNTRY, cx, dateTime, ROLE_LABEL } from "@/lib/format";
import { useMe } from "@/lib/me";

interface Users extends Envelope { users: { email: string; display_name: string | null; grants: { id: number; role: string; countries: string[]; granted_by: string; granted_at: string }[] }[]; audit: { id: number; at: string; actor: string; action: string; email: string; role: string; countries: string[]; reason: string | null }[]; roles: string[]; countries: string[]; bootstrap_admins: string[] }
interface Policy extends Envelope { active_version: number; policy: Record<string, unknown>; versions: { version: number; active: boolean; reason: string; created_by: string; created_at: string }[]; can_edit: boolean }
interface Status extends Envelope { serving_cache: Record<string, number>; publish: Record<string, unknown>; build_runs: { run_id: number; life_cycle_state: string; result_state: string | null; url: string }[]; startup: Record<string, unknown> }

function Roles() {
  const { data, error, reload } = useApi<Users>("/api/admin/users");
  const toast = useToast();
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("CUSTOMER_SERVICE");
  const [countries, setCountries] = useState<string[]>([]);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);
  const grant = async () => {
    setBusy(true); setErr(null);
    try { await post("/api/admin/grants", { email, role, countries, reason: reason || null }); toast(`Granted ${ROLE_LABEL[role]} to ${email}`); setEmail(""); setReason(""); setCountries([]); reload(); }
    catch (e) { setErr(e as Error); } finally { setBusy(false); }
  };
  const revoke = async (em: string, r: string) => {
    setErr(null);
    try { await post("/api/admin/revoke", { email: em, role: r, reason: "Revoked from the Admin page" }); toast(`Revoked ${ROLE_LABEL[r]} from ${em}`); reload(); }
    catch (e) { setErr(e as Error); }
  };
  return (
    <Card title={<span className="flex items-center gap-2"><Shield size={15} />Users & roles</span>} action={<SourcePill env={data} />}>
      <ErrorNote error={error ?? err} onRetry={reload} />
      <div className="grid gap-2 md:grid-cols-5">
        <Field label="E-mail"><input name="grant-email" className={inputCls} value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@company.com" /></Field>
        <Field label="Role"><select name="grant-role" className={inputCls} value={role} onChange={(e) => setRole(e.target.value)}>{(data?.roles ?? Object.keys(ROLE_LABEL)).map((r) => <option key={r} value={r}>{ROLE_LABEL[r] ?? r}</option>)}</select></Field>
        <Field label="Country scope" hint={role === "COUNTRY_MANAGER" ? "required" : "empty = all countries"}>
          <div className="flex flex-wrap gap-1">{Object.keys(COUNTRY).map((c) => (
            <button key={c} type="button" onClick={() => setCountries((xs) => (xs.includes(c) ? xs.filter((x) => x !== c) : [...xs, c]))}
              className={cx("rounded border px-1.5 py-0.5 text-ui-xs", countries.includes(c) ? "border-primary bg-primary/15 text-primary" : "border-border")}>{c}</button>))}</div>
        </Field>
        <Field label="Reason"><input name="grant-reason" className={inputCls} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <div className="flex items-end"><Button variant="primary" busy={busy} disabled={!email.includes("@")} onClick={grant}>Grant</Button></div>
      </div>
      <div className="mt-4 overflow-x-auto">
        <table className="w-full text-ui-sm">
          <thead className="text-left text-ui-xs uppercase text-muted-foreground"><tr><th className="py-1.5">User</th><th>Roles</th></tr></thead>
          <tbody>{data?.users.map((u) => (
            <tr key={u.email} className="border-t border-border"><td className="py-1.5">{u.email}{data.bootstrap_admins.includes(u.email) && <Badge tone="primary" className="ml-1">bootstrap admin</Badge>}</td>
              <td><div className="flex flex-wrap gap-1.5">{u.grants.map((g) => (
                <span key={g.id} className="inline-flex items-center gap-1 rounded-md border border-border px-1.5 py-0.5 text-ui-xs">
                  {ROLE_LABEL[g.role] ?? g.role}{g.countries.length ? ` (${g.countries.join(", ")})` : ""}
                  <button aria-label={`Revoke ${g.role} from ${u.email}`} onClick={() => void revoke(u.email, g.role)} className="text-muted-foreground hover:text-destructive"><Trash2 size={11} /></button>
                </span>))}</div></td></tr>))}</tbody>
        </table>
      </div>
      <details className="mt-3"><summary className="cursor-pointer text-ui-sm font-semibold">Role audit ({data?.audit.length ?? 0})</summary>
        <div className="mt-2 space-y-1 text-ui-xs">{data?.audit.map((a) => <div key={a.id}>{dateTime(a.at)} · <b>{a.action}</b> {ROLE_LABEL[a.role] ?? a.role}{a.countries.length ? ` (${a.countries.join(", ")})` : ""} → {a.email} by {a.actor}{a.reason ? ` - ${a.reason}` : ""}</div>)}</div>
      </details>
    </Card>
  );
}

function PolicyEditor() {
  const { data, error, reload } = useApi<Policy>("/api/admin/policy");
  const toast = useToast();
  const [text, setText] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true); setErr(null);
    try {
      const doc = JSON.parse(text ?? "{}");
      const r = await post<{ version: number }>("/api/admin/policy", { doc, reason, expected_version: data?.active_version });
      toast(`Policy v${r.version} active - recommendations recomputed`); setText(null); setReason(""); bumpData(); reload();
    } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  };
  return (
    <Card title={`Governed policy (v${data?.active_version ?? "-"})`} action={<SourcePill env={data} />}>
      <ErrorNote error={error ?? err} onRetry={reload} />
      <p className="mb-2 text-ui-sm text-muted-foreground">Priority weights and bands, SLA days per priority and approval thresholds. Edits are validated, versioned and recorded in the change history; recommendations are recomputed immediately.</p>
      {data && (
        <>
          <textarea aria-label="Policy JSON" name="policy" className={cx(inputCls, "font-mono text-ui-xs")} rows={14} value={text ?? JSON.stringify(data.policy, null, 2)} onChange={(e) => setText(e.target.value)} readOnly={!data.can_edit} />
          {data.can_edit && (
            <div className="mt-2 flex gap-2"><input name="policy-reason" className={inputCls} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason for the change (required)" />
              <Button variant="primary" busy={busy} disabled={text === null || reason.trim().length < 10} onClick={save}>Save new version</Button></div>
          )}
          <div className="mt-2 space-y-0.5 text-ui-xs text-muted-foreground">{data.versions.map((v) => <div key={v.version}>v{v.version}{v.active ? " (active)" : ""} · {dateTime(v.created_at)} · {v.created_by} · {v.reason}</div>)}</div>
        </>
      )}
    </Card>
  );
}

function Operations() {
  const { data, reload } = useApi<Status>("/api/admin/status");
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<Error | null>(null);
  const [run, setRun] = useState<{ run_id: number; url: string; life_cycle_state?: string; result_state?: string | null } | null>(null);
  const op = async (key: string, path: string, body: unknown, msg: (r: Record<string, unknown>) => string) => {
    setBusy(key); setErr(null);
    try { const r = await post<Record<string, unknown>>(path, body); toast(msg(r)); bumpData(); reload(); return r; }
    catch (e) { setErr(e as Error); return null; } finally { setBusy(null); }
  };
  const build = async () => {
    const r = await op("build", "/api/admin/build", { reseed: false }, (x) => `Build job run ${x.run_id} started`);
    if (!r) return;
    setRun(r as never);
    const tick = async (n: number) => {
      try {
        const s = await api<{ run_id: number; url: string; life_cycle_state: string; result_state: string | null }>(`/api/admin/build/${r.run_id}`);
        setRun(s);
        if (s.life_cycle_state !== "TERMINATED" && s.life_cycle_state !== "INTERNAL_ERROR" && n < 120) setTimeout(() => void tick(n + 1), 5000);
      } catch { /* keep the last state */ }
    };
    void tick(0);
  };
  return (
    <Card title="Operations" action={<SourcePill env={data} />}>
      <ErrorNote error={err} />
      <div className="flex flex-wrap gap-2">
        <Button busy={busy === "build"} onClick={() => void build()}><Hammer size={14} />Rebuild medallion (job)</Button>
        <Button busy={busy === "cache"} onClick={() => void op("cache", "/api/admin/refresh-cache", {}, () => "Serving cache refreshed from Unity Catalog")}><Database size={14} />Refresh Lakebase serving cache</Button>
        <Button busy={busy === "pub"} onClick={() => void op("pub", "/api/admin/publish", {}, (x) => `Published ${x.rows} workflow rows to UC`)}><UploadCloud size={14} />Publish workflow state to UC</Button>
        <Button busy={busy === "rec"} onClick={() => void op("rec", "/api/priority/recompute", {}, (x) => `Recomputed ${x.scored} recommendations`)}><RefreshCw size={14} />Recompute priorities</Button>
        <Button busy={busy === "sweep"} onClick={() => void op("sweep", "/api/notifications/sweep", {}, () => "Notification sweep done")}><Send size={14} />Run notification sweep</Button>
      </div>
      {run && <div className="mt-2 text-ui-sm">Build run <a className="font-mono text-primary hover:underline" href={run.url} target="_blank" rel="noreferrer">{run.run_id}</a>: {run.life_cycle_state ?? "PENDING"} {run.result_state ?? ""}</div>}
      {data && (
        <div className="mt-3 grid gap-3 text-ui-xs md:grid-cols-3">
          <div><div className="mb-1 font-semibold">Serving cache rows</div>{Object.entries(data.serving_cache).map(([k, v]) => <div key={k} className="flex justify-between font-mono"><span>{k}</span><span>{v}</span></div>)}</div>
          <div><div className="mb-1 font-semibold">UC publish</div><div>last: {String(data.publish.last_publish ?? "-")}</div><div>rows: {String(data.publish.rows ?? "-")}</div>{data.publish.last_error ? <div className="text-destructive">{String(data.publish.last_error)}</div> : null}</div>
          <div><div className="mb-1 font-semibold">Recent build runs</div>{data.build_runs.length === 0 ? <div className="text-muted-foreground">none</div> : data.build_runs.map((r) => <div key={r.run_id}><a className="font-mono text-primary" href={r.url} target="_blank" rel="noreferrer">{r.run_id}</a> {r.life_cycle_state} {r.result_state}</div>)}</div>
        </div>
      )}
    </Card>
  );
}

export default function Admin() {
  const { me } = useMe();
  if (!me) return <Skeleton rows={6} />;
  if (!me.permissions.includes("admin")) {
    return (
      <div className="space-y-4">
        <PageHeader title="Admin & roles" subtitle="Role administration is for app admins." />
        <Card><div className="text-ui-base">You act as <b>{me.role_label}</b>{me.countries.length ? ` for ${me.countries.join(", ")}` : ""}. Your permissions:</div>
          <div className="mt-2 flex flex-wrap gap-1">{me.permissions.map((p) => <Badge key={p}>{p}</Badge>)}</div>
          {me.is_admin && <div className="mt-2 text-ui-sm text-muted-foreground">Switch "View as" back to yourself to administer the app.</div>}</Card>
      </div>
    );
  }
  return (
    <div className="space-y-4">
      <PageHeader title="Admin & roles" subtitle="Grant Customer Service, Finance, Finance Lead, Sales, Country Manager (country-scoped) and Admin roles; every grant and revoke is audited and the last admin cannot be removed. Use View-as in the top bar to walk every persona." />
      <Roles />
      <div className="grid gap-4 xl:grid-cols-2"><PolicyEditor /><Operations /></div>
    </div>
  );
}
