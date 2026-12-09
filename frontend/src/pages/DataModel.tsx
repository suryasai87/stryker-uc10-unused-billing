import { lazy, Suspense, useMemo } from "react";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { SourcePill } from "@/components/SourcePill";
import { Card, ErrorNote, PageHeader, Skeleton } from "@/components/ui";
import { useApi, type Envelope } from "@/lib/api";
import { toErModel } from "@/modules/datamodel/adapter";

const ErExplorer = lazy(() => import("@/modules/datamodel/ErExplorer").then((m) => ({ default: m.ErExplorer })));

interface Payload extends Envelope { totals?: { uc_tables: number; lakebase_tables: number; uc_rows: number | null }; uc_source?: string; lakebase_source?: string }

export default function DataModel() {
  const { data, error, loading, reload } = useApi<Payload>("/api/data-model");
  const model = useMemo(() => (data ? toErModel(data) : null), [data]);
  return (
    <div className="space-y-4">
      <PageHeader title="Data model" subtitle="Architecture → Domains → Entities → Columns. Source systems sit outside the Databricks boundary (referenced, never copied back); bronze / silver / gold in Unity Catalog and the app's operational state in Lakebase. Descriptions are the Unity Catalog and Postgres comments."
        right={<SourcePill env={data} />} />
      <ErrorNote error={error} onRetry={reload} />
      {data?.totals && <div className="text-ui-sm text-muted-foreground">{data.totals.uc_tables} Unity Catalog tables ({data.uc_source}) · {data.totals.lakebase_tables} Lakebase tables ({data.lakebase_source}){data.totals.uc_rows ? ` · ${data.totals.uc_rows.toLocaleString()} UC rows` : ""}</div>}
      {loading && !data ? <Skeleton rows={8} /> : model && (
        <Card className="!p-3">
          <ErrorBoundary label="The data-model explorer">
            <Suspense fallback={<Skeleton rows={8} />}>
              <ErExplorer model={model} filePrefix="stryker-uc10-data-model" sourceSlot={<SourcePill env={data} />} />
            </Suspense>
          </ErrorBoundary>
        </Card>
      )}
    </div>
  );
}
