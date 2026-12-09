import { Badge, type Tone } from "./ui";
import { STATUS_LABEL } from "@/lib/format";

const STATUS_TONE: Record<string, Tone> = {
  OPEN: "warning", IN_PROGRESS: "info", PENDING_CREDIT: "primary", PENDING_APPROVAL: "primary",
  FLIPPED_TO_LTC: "success", RESOLVED: "success", WRITTEN_OFF: "neutral", RECLASSIFIED: "neutral",
};
export function StatusBadge({ status }: { status: string }) {
  return <Badge tone={STATUS_TONE[status] ?? "neutral"}>{STATUS_LABEL[status] ?? status}</Badge>;
}
const P_TONE: Record<string, Tone> = { P1: "danger", P2: "warning", P3: "info", P4: "neutral" };
export function PriorityBadge({ p, title }: { p: string | null | undefined; title?: string }) {
  if (!p) return <Badge>-</Badge>;
  return <Badge tone={P_TONE[p] ?? "neutral"} title={title}>{p}</Badge>;
}
const B_TONE: Record<string, Tone> = { "0-30": "success", "31-60": "info", "61-90": "warning", "90+": "danger" };
export function BucketBadge({ b }: { b: string }) {
  return <Badge tone={B_TONE[b] ?? "neutral"}>{b} d</Badge>;
}
export function TypeBadge({ t }: { t: string }) {
  const short = t === "Strategic Key Account" ? "SKA" : t === "Key Account" ? "KA" : "STD";
  return <Badge tone={short === "SKA" ? "primary" : short === "KA" ? "info" : "neutral"} title={t}>{short}</Badge>;
}
