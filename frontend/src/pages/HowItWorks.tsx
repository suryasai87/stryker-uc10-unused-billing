import { motion } from "framer-motion";
import { Bell, Boxes, Database, ExternalLink, FileSpreadsheet, GitBranch, Layers, Sparkles, Table2, Users, Workflow } from "lucide-react";
import FlowDiagram, { type FlowEdge, type FlowNode } from "@/components/FlowDiagram";
import { Card, PageHeader } from "@/components/ui";
import { useApi, type Envelope } from "@/lib/api";
import { SourcePill } from "@/components/SourcePill";

const P = "hsl(var(--primary))";
const TEAL = "hsl(var(--db-teal))";
const ORANGE = "hsl(var(--db-orange))";
const LAVA = "hsl(var(--db-lava))";
const IC = { size: 15 };

const NODES: FlowNode[] = [
  { id: "jde", x: 20, y: 20, step: 1, title: "JD Edwards ERP", subtitle: "F4211 · F41021 · F03B11 · F4101", icon: <Boxes {...IC} />, accent: ORANGE },
  { id: "xls", x: 20, y: 150, step: 2, title: "Flagging workbooks", subtitle: "Excel UB sheets · Power Apps comments", icon: <FileSpreadsheet {...IC} />, accent: ORANGE },
  { id: "crm", x: 20, y: 280, step: 3, title: "Customer & contracts", subtitle: "Customer Master · LTC agreements · SO history", icon: <Users {...IC} />, accent: ORANGE },
  { id: "bronze", x: 260, y: 150, step: 4, title: "Bronze (UC)", subtitle: "11 source tables, as landed", icon: <Layers {...IC} />, accent: P },
  { id: "silver", x: 490, y: 150, step: 5, title: "Silver (UC)", subtitle: "dedupe · match JDE · DQ flags", icon: <GitBranch {...IC} />, accent: P },
  { id: "gold", x: 720, y: 50, step: 6, title: "Gold (UC)", subtitle: "line fact · ageing · exposure · flips", icon: <Table2 {...IC} />, accent: P },
  { id: "lakebase", x: 950, y: 50, step: 7, title: "Lakebase", subtitle: "workflow · approvals · history · outbox", icon: <Database {...IC} />, accent: TEAL },
  { id: "genie", x: 720, y: 290, step: 8, title: "Genie space", subtitle: "plain-English questions", icon: <Sparkles {...IC} />, accent: TEAL },
  { id: "app", x: 950, y: 290, step: 9, title: "This app", subtitle: "worklist · priority · approvals", icon: <Workflow {...IC} />, accent: P },
  { id: "outbox", x: 720, y: 430, step: 10, title: "Reminders & escalations", subtitle: "SLA rules -> Teams / e-mail outbox", icon: <Bell {...IC} />, accent: LAVA },
  { id: "users", x: 950, y: 430, title: "CS · Finance · Sales · CMs", subtitle: "role- and country-scoped", icon: <Users {...IC} />, accent: ORANGE },
];
const EDGES: FlowEdge[] = [
  { from: "jde", to: "bronze", color: ORANGE, dots: 2, label: "extract" },
  { from: "xls", to: "bronze", color: ORANGE, dots: 2 },
  { from: "crm", to: "bronze", color: ORANGE, dots: 2 },
  { from: "bronze", to: "silver", color: P, dots: 2 },
  { from: "silver", to: "gold", color: P, dots: 2 },
  { from: "gold", to: "lakebase", color: TEAL, dots: 2 },
  { from: "gold", to: "genie", fromSide: "bottom", toSide: "top", color: TEAL, dots: 3, label: "governed tables" },
  { from: "lakebase", to: "app", fromSide: "bottom", toSide: "top", color: TEAL, dots: 3, label: "live state" },
  { from: "genie", to: "app", color: TEAL, dots: 2 },
  { from: "app", to: "outbox", fromSide: "bottom", toSide: "right", color: LAVA, dots: 2, dashed: true },
  { from: "app", to: "users", fromSide: "bottom", toSide: "top", color: ORANGE, dots: 2 },
];
const STEPS: [string, string, string][] = [
  ["1-3", "Land every source once", "JDE sales-order, consignment-stock and invoice tables, the regional flagging workbooks, the old Power Apps comments, Customer Master, LTC agreements and Sales Order History land as bronze tables in Unity Catalog."],
  ["4-5", "Conform and find the truth", "Silver removes duplicate workbook rows, matches every flagged line to its JDE F4211 line (JDE quantity wins), decodes Julian dates and flags quality issues such as stale workbook statuses."],
  ["6", "Gold facts", "One row per unused billing line: billed vs used quantity and value, USD exposure, ageing bucket (0-30, 31-60, 61-90, 90+), LTC flip flag and date, SO / invoice / credit references - plus customer, country and monthly flip roll-ups."],
  ["7", "Lakebase is the workflow system of record", "Status, owner, threaded comments, priority decisions, maker-checker approvals, manual updates, a complete change history and the notification outbox live in Postgres; the app publishes the live state back to UC for Genie."],
  ["8-9", "Work and ask", "Customer Service works the worklist, the Finance Lead confirms or overrides the explainable priority, approvers decide write-offs and reclassifications, and anyone can ask Genie in plain English."],
  ["10", "Nothing falls through", "Rules on real timestamps send reminders and escalations for lines past their SLA and approvals left pending - through Teams / e-mail when configured, otherwise recorded as simulated."],
];

interface Resources extends Envelope { groups: { title: string; items: { label: string; value: string; url: string | null }[] }[]; note: string }

function WhereItRuns() {
  const { data } = useApi<Resources>("/api/platform/resources");
  if (!data || !data.groups?.length) return null;
  return (
    <Card title="Where it runs" action={<span className="text-ui-xs text-muted-foreground">{data.note}</span>}>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {data.groups.map((g) => (
          <div key={g.title} className="rounded-lg border border-border p-3">
            <div className="mb-1.5 text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">{g.title}</div>
            {g.items.map((i) => (
              <div key={i.label} className="flex items-baseline justify-between gap-2 py-0.5 text-ui-sm">
                <span className="text-muted-foreground">{i.label}</span>
                {i.url ? (
                  <a href={i.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 truncate font-mono text-primary hover:underline">
                    {i.value}<ExternalLink size={11} />
                  </a>
                ) : <span className="truncate font-mono">{i.value}</span>}
              </div>
            ))}
          </div>
        ))}
      </div>
    </Card>
  );
}

export default function HowItWorks() {
  const { data } = useApi<Resources>("/api/platform/resources");
  return (
    <div className="space-y-5">
      <PageHeader title="How It Works" right={<SourcePill env={data} />}
        subtitle="From manual Excel flagging workbooks and scattered comment trackers to one governed platform: every unused billing line identified, aged, prioritised, worked, approved and reported - with plain-English questions through Genie." />
      <Card className="!p-3"><FlowDiagram nodes={NODES} edges={EDGES} width={1160} height={540} /></Card>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {STEPS.map(([n, t, d], i) => (
          <motion.div key={n} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.06, duration: 0.4 }}>
            <Card className="h-full">
              <div className="font-mono text-ui-xs text-primary">{n}</div>
              <div className="text-ui-md font-bold">{t}</div>
              <div className="mt-1 text-ui-sm text-muted-foreground">{d}</div>
            </Card>
          </motion.div>
        ))}
      </div>
      <WhereItRuns />
    </div>
  );
}
