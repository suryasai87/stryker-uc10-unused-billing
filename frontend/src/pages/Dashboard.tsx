import { motion } from "framer-motion";
import { AlertTriangle, ArrowRight, Info, Lightbulb } from "lucide-react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { TypeBadge } from "@/components/badges";
import { SourcePill } from "@/components/SourcePill";
import { Card, ErrorNote, PageHeader, Skeleton, Stat } from "@/components/ui";
import { useApi, type Envelope } from "@/lib/api";
import { usd, usdK } from "@/lib/format";

interface Dash extends Envelope {
  kpis: Record<string, number>;
  exposure_by_bucket: { bucket: string; usd: number; lines: number }[];
  exposure_by_country: ({ country_code: string; country_name: string; usd: number; lines: number; breaches: number } & Record<string, number | string>)[];
  exposure_by_customer_type: { customer_type: string; usd: number; lines: number }[];
  ltc_flip_trend: { month: string; flips: number; usd: number }[];
  sla_breaches_by_owner: { owner: string; breaches: number }[];
  top_customers: { customer_number: number; customer_name: string; customer_type: string; country_code: string; usd: number; lines: number; max_age: number }[];
  insights: { id: string; severity: "high" | "medium" | "info"; title: string; detail: string; link: string }[];
  last_month: string;
}

const BUCKET_COLORS: Record<string, string> = { "0-30": "hsl(152 62% 45%)", "31-60": "hsl(205 90% 60%)", "61-90": "hsl(34 94% 56%)", "90+": "hsl(0 74% 58%)" };
const TYPE_COLORS = ["hsl(42 100% 52%)", "hsl(205 90% 60%)", "hsl(220 10% 55%)"];
const tip = { contentStyle: { background: "hsl(var(--card))", border: "1px solid hsl(var(--border))", borderRadius: 8, fontSize: 12 } };
const monthLabel = (m: string) => new Date(m + "T00:00:00").toLocaleString("en-US", { month: "short", year: "2-digit" });

export default function Dashboard() {
  const { data, error, loading, reload } = useApi<Dash>("/api/dashboard");
  const k = data?.kpis;
  return (
    <div className="space-y-5">
      <PageHeader title="Management dashboard" subtitle="Financial exposure of unused billing by ageing bucket, country and customer type; LTC flips; SLA breaches; and what to act on next."
        right={<SourcePill env={data} />} />
      <ErrorNote error={error} onRetry={reload} />
      {loading && !data ? <Skeleton rows={8} /> : data && k && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 xl:grid-cols-6">
            <Stat label="Open exposure" value={usdK(k.open_exposure_usd)} hint={`${k.open_lines} open lines`} tone="primary" />
            <Stat label="Older than 90 days" value={usdK(k.exposure_90_plus_usd)} hint={`${k.lines_90_plus} lines`} tone="danger" />
            <Stat label="Strategic key accounts" value={usdK(k.ska_exposure_usd)} hint="open exposure" tone="warning" />
            <Stat label="LTC flips last month" value={k.ltc_flips_last_month} hint={`${usdK(k.ltc_flips_last_month_usd)} · ${k.ltc_flips_prior_month} the month before`} tone="success" />
            <Stat label="SLA breaches" value={k.sla_breaches} hint={`${k.p1_open} open P1 lines`} tone="danger" />
            <Stat label="Approvals pending" value={k.pending_approvals} hint={`${k.overdue_approvals} overdue · ${k.pending_priority_reviews} priority reviews`} tone="info" />
          </div>

          <Card title={<span className="flex items-center gap-2"><Lightbulb size={16} className="text-primary" />Actionable insights</span>}>
            <div className="grid gap-2 md:grid-cols-2">
              {data.insights.map((i, n) => (
                <motion.div key={i.id} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: n * 0.04 }}>
                  <Link to={i.link} data-testid={`insight-${i.id}`}
                    className="group flex h-full items-start gap-2 rounded-lg border border-border p-3 transition hover:border-primary/60 hover:bg-muted/50">
                    {i.severity === "high" ? <AlertTriangle size={16} className="mt-0.5 shrink-0 text-destructive" />
                      : i.severity === "medium" ? <AlertTriangle size={16} className="mt-0.5 shrink-0 text-warning" />
                        : <Info size={16} className="mt-0.5 shrink-0 text-info" />}
                    <div className="flex-1">
                      <div className="text-ui-base font-semibold">{i.title}</div>
                      <div className="text-ui-sm text-muted-foreground">{i.detail}</div>
                    </div>
                    <ArrowRight size={15} className="mt-0.5 text-muted-foreground transition group-hover:translate-x-0.5 group-hover:text-primary" />
                  </Link>
                </motion.div>
              ))}
            </div>
          </Card>

          <div className="grid gap-4 xl:grid-cols-3">
            <Card title="Open exposure by ageing bucket" className="xl:col-span-1">
              <div className="h-64">
                <ResponsiveContainer>
                  <BarChart data={data.exposure_by_bucket}>
                    <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" />
                    <XAxis dataKey="bucket" tick={{ fontSize: 12, fill: "hsl(var(--muted-foreground))" }} />
                    <YAxis tickFormatter={(v) => usdK(Number(v))} tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }} width={56} />
                    <Tooltip {...tip} formatter={(v) => usd(Number(v))} />
                    <Bar dataKey="usd" name="Open exposure" radius={[6, 6, 0, 0]}>
                      {data.exposure_by_bucket.map((b) => <Cell key={b.bucket} fill={BUCKET_COLORS[b.bucket]} />)}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <Card title="Open exposure by country and bucket" className="xl:col-span-2">
              <div className="h-64">
                <ResponsiveContainer>
                  <BarChart data={data.exposure_by_country}>
                    <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" />
                    <XAxis dataKey="country_code" tick={{ fontSize: 12, fill: "hsl(var(--muted-foreground))" }} />
                    <YAxis tickFormatter={(v) => usdK(Number(v))} tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }} width={56} />
                    <Tooltip {...tip} formatter={(v) => usd(Number(v))} />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                    {["0-30", "31-60", "61-90", "90+"].map((b) => <Bar key={b} dataKey={`b_${b}`} name={`${b} d`} stackId="a" fill={BUCKET_COLORS[b]} />)}
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
          </div>

          <div className="grid gap-4 xl:grid-cols-3">
            <Card title="LTC flips per month">
              <div className="h-60">
                <ResponsiveContainer>
                  <BarChart data={data.ltc_flip_trend.map((t) => ({ ...t, label: monthLabel(t.month) }))}>
                    <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" />
                    <XAxis dataKey="label" tick={{ fontSize: 12, fill: "hsl(var(--muted-foreground))" }} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }} width={30} />
                    <Tooltip {...tip} formatter={(v, n) => (n === "Flipped value" ? usd(Number(v)) : v)} />
                    <Bar dataKey="flips" name="Lines flipped" fill="hsl(152 62% 45%)" radius={[6, 6, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <Card title="Exposure by customer type">
              <div className="h-60">
                <ResponsiveContainer>
                  <PieChart>
                    <Pie data={data.exposure_by_customer_type} dataKey="usd" nameKey="customer_type" innerRadius={52} outerRadius={84} paddingAngle={2}>
                      {data.exposure_by_customer_type.map((_, i) => <Cell key={i} fill={TYPE_COLORS[i % TYPE_COLORS.length]} />)}
                    </Pie>
                    <Tooltip {...tip} formatter={(v) => usd(Number(v))} />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                  </PieChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <Card title="SLA breaches by owner">
              <div className="space-y-1.5">
                {data.sla_breaches_by_owner.slice(0, 8).map((o) => (
                  <div key={o.owner} className="flex items-center gap-2 text-ui-sm">
                    <span className="w-40 truncate">{o.owner}</span>
                    <div className="h-2 flex-1 rounded bg-muted">
                      <div className="h-2 rounded bg-destructive" style={{ width: `${(o.breaches / Math.max(...data.sla_breaches_by_owner.map((x) => x.breaches))) * 100}%` }} />
                    </div>
                    <span className="w-6 text-right tabular">{o.breaches}</span>
                  </div>
                ))}
                {data.sla_breaches_by_owner.length === 0 && <div className="text-ui-sm text-muted-foreground">No SLA breaches.</div>}
              </div>
            </Card>
          </div>

          <Card title="Customers with the highest open exposure">
            <div className="overflow-x-auto">
              <table className="w-full text-ui-sm">
                <thead className="text-left text-muted-foreground">
                  <tr><th className="py-1.5">Customer</th><th>Type</th><th>Country</th><th className="text-right">Open lines</th><th className="text-right">Oldest (days)</th><th className="text-right">Open exposure</th></tr>
                </thead>
                <tbody>
                  {data.top_customers.map((c) => (
                    <tr key={c.customer_number} className="border-t border-border">
                      <td className="py-1.5"><Link className="hover:text-primary" to={`/lines?customer=${c.customer_number}`}>{c.customer_name}</Link></td>
                      <td><TypeBadge t={c.customer_type} /></td><td>{c.country_code}</td>
                      <td className="text-right tabular">{c.lines}</td><td className="text-right tabular">{c.max_age}</td>
                      <td className="text-right font-semibold tabular">{usd(c.usd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
