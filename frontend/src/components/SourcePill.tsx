import { Database, HardDrive, TriangleAlert } from "lucide-react";
import type { Envelope } from "@/lib/api";
import { cx } from "@/lib/format";

/** Where the page's data came from: Lakebase (fast path), the SQL warehouse (UC), or the labelled synthetic snapshot. */
export function SourcePill({ env }: { env: Envelope | null | undefined }) {
  if (!env) {
    return <span data-testid="source-pill" data-source="loading" className="inline-flex items-center gap-1.5 rounded-full border border-border px-2.5 py-1 text-ui-xs text-muted-foreground">checking source...</span>;
  }
  const src = env.source ?? "synthetic";
  const label = src === "lakebase" ? "Lakebase" : src === "warehouse" ? "Unity Catalog (warehouse)" : "Synthetic snapshot";
  const Icon = src === "synthetic" ? TriangleAlert : src === "lakebase" ? Database : HardDrive;
  return (
    <span data-testid="source-pill" data-source={src} title={env.degraded_reason ?? (env.as_of ? `as of ${env.as_of}` : label)}
      className={cx("inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-ui-xs font-semibold",
        src === "synthetic" ? "border-warning/50 bg-warning/15 text-warning"
          : src === "warehouse" ? "border-info/40 bg-info/10 text-info" : "border-success/40 bg-success/10 text-success")}>
      <Icon size={12} /> {label}
    </span>
  );
}
