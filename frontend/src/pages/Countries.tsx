import { ArrowLeft, ChevronRight } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { TypeBadge } from "@/components/badges";
import { SourcePill } from "@/components/SourcePill";
import { Badge, Card, Empty, ErrorNote, PageHeader, Skeleton, Stat } from "@/components/ui";
import { useApi, type Envelope } from "@/lib/api";
import { usd, usdK } from "@/lib/format";

interface Country {
  country_code: string; country_name: string; region: string; country_manager: string; open_lines: number; total_lines: number;
  open_exposure_usd: number; lines_90_plus: number; exposure_90_plus_usd: number; ltc_flips: number; sla_breaches: number;
  customers: { customer_number: number; customer_name: string; customer_type: string; city: string; cs_owner: string; ltc_agreement_id: string | null; ltc_agreement_status: string | null; open_lines: number; open_exposure_usd: number; max_age: number; ltc_flips: number }[];
}
interface Resp extends Envelope { countries: Country[] }

export default function Countries() {
  const { code } = useParams();
  const { data, error, loading, reload } = useApi<Resp>("/api/countries");
  const c = code ? data?.countries.find((x) => x.country_code === code) : null;
  return (
    <div className="space-y-4">
      {code && <Link to="/countries" className="inline-flex items-center gap-1 text-ui-sm text-muted-foreground hover:text-primary"><ArrowLeft size={14} />All countries</Link>}
      <PageHeader title={c ? `${c.country_name}` : "Country view"} subtitle={c ? `Country manager ${c.country_manager} · ${c.region}` : "Unused billing exposure per country and customer. Country Managers see only their own countries (enforced by the server)."}
        right={<SourcePill env={data} />} />
      <ErrorNote error={error} onRetry={reload} />
      {loading && !data ? <Skeleton rows={6} /> : !data ? null : code && !c ? <Empty title={`No data for ${code} in your scope`} /> : c ? (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <Stat label="Open exposure" value={usdK(c.open_exposure_usd)} hint={`${c.open_lines} open of ${c.total_lines}`} tone="primary" />
            <Stat label="Older than 90 days" value={c.lines_90_plus} hint={usd(c.exposure_90_plus_usd)} tone="danger" />
            <Stat label="SLA breaches" value={c.sla_breaches} tone="warning" />
            <Stat label="LTC flips" value={c.ltc_flips} tone="success" />
            <Stat label="Customers" value={c.customers.length} tone="info" />
          </div>
          <div className="flex flex-wrap gap-2 text-ui-sm">
            <Link className="rounded-lg border border-border px-3 py-1.5 hover:border-primary" to={`/lines?country=${c.country_code}&bucket=90%2B&open=1`}>Lines older than 90 days in {c.country_name} →</Link>
            <Link className="rounded-lg border border-border px-3 py-1.5 hover:border-primary" to={`/lines?country=${c.country_code}&sla=breached`}>SLA breaches →</Link>
            <Link className="rounded-lg border border-border px-3 py-1.5 hover:border-primary" to={`/lines?country=${c.country_code}&flipped=any`}>LTC flips →</Link>
          </div>
          <Card title="Customers">
            <div className="overflow-x-auto">
              <table className="w-full text-ui-sm">
                <thead className="text-left text-ui-xs uppercase text-muted-foreground"><tr><th className="py-1.5">Customer</th><th>Type</th><th>City</th><th>CS owner</th><th>LTC agreement</th><th className="text-right">Open lines</th><th className="text-right">Oldest</th><th className="text-right">Flips</th><th className="text-right">Open exposure</th></tr></thead>
                <tbody>{c.customers.map((cu) => (
                  <tr key={cu.customer_number} className="border-t border-border">
                    <td className="py-1.5"><Link to={`/lines?customer=${cu.customer_number}`} className="hover:text-primary">{cu.customer_name}</Link></td>
                    <td><TypeBadge t={cu.customer_type} /></td><td>{cu.city}</td><td>{cu.cs_owner}</td>
                    <td>{cu.ltc_agreement_id ? <span className="font-mono text-ui-xs">{cu.ltc_agreement_id} <Badge tone={cu.ltc_agreement_status === "Active" ? "success" : "warning"}>{cu.ltc_agreement_status}</Badge></span> : "-"}</td>
                    <td className="text-right tabular">{cu.open_lines}</td><td className="text-right tabular">{cu.max_age ? `${cu.max_age} d` : "-"}</td>
                    <td className="text-right tabular">{cu.ltc_flips}</td><td className="text-right font-semibold tabular">{usd(cu.open_exposure_usd)}</td>
                  </tr>))}</tbody>
              </table>
            </div>
          </Card>
        </>
      ) : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3" data-testid="country-cards">
          {data.countries.map((x) => (
            <Link key={x.country_code} to={`/countries/${x.country_code}`}>
              <Card className="h-full transition hover:border-primary/60">
                <div className="flex items-center justify-between"><div><div className="text-ui-lg font-bold">{x.country_name}</div><div className="text-ui-xs text-muted-foreground">{x.region} · CM {x.country_manager}</div></div><ChevronRight className="text-muted-foreground" /></div>
                <div className="mt-3 grid grid-cols-4 gap-2 text-center">
                  <div><div className="text-ui-lg font-bold tabular">{usdK(x.open_exposure_usd)}</div><div className="text-ui-xs text-muted-foreground">open</div></div>
                  <div><div className="text-ui-lg font-bold tabular text-destructive">{x.lines_90_plus}</div><div className="text-ui-xs text-muted-foreground">90+ lines</div></div>
                  <div><div className="text-ui-lg font-bold tabular">{x.sla_breaches}</div><div className="text-ui-xs text-muted-foreground">SLA late</div></div>
                  <div><div className="text-ui-lg font-bold tabular text-success">{x.ltc_flips}</div><div className="text-ui-xs text-muted-foreground">flips</div></div>
                </div>
              </Card>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
