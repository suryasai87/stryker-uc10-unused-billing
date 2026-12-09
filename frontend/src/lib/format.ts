export const usd = (v: number | null | undefined, digits = 0) =>
  v === null || v === undefined || Number.isNaN(v) ? "-" : `$${Number(v).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
export const usdK = (v: number | null | undefined) => {
  if (v === null || v === undefined) return "-";
  const a = Math.abs(v);
  return a >= 1e6 ? `$${(v / 1e6).toFixed(2)}M` : a >= 1e3 ? `$${(v / 1e3).toFixed(1)}k` : `$${v.toFixed(0)}`;
};
export const money = (v: number | null | undefined, cur?: string | null) =>
  v === null || v === undefined ? "-" : `${Number(v).toLocaleString("en-US", { minimumFractionDigits: cur === "JPY" ? 0 : 2, maximumFractionDigits: cur === "JPY" ? 0 : 2 })} ${cur ?? ""}`.trim();
export const num = (v: number | null | undefined) => (v === null || v === undefined ? "-" : Number(v).toLocaleString("en-US"));
export const date = (v: string | null | undefined) => (v ? String(v).slice(0, 10) : "-");
export function dateTime(v: string | null | undefined): string {
  if (!v) return "-";
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? String(v) : d.toLocaleString("en-GB", { year: "numeric", month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit" });
}
export function ago(v: string | null | undefined): string {
  if (!v) return "-";
  const t = new Date(v).getTime();
  if (Number.isNaN(t)) return String(v);
  const s = (Date.now() - t) / 1000;
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}
export const STATUS_LABEL: Record<string, string> = {
  OPEN: "Open", IN_PROGRESS: "In progress", PENDING_CREDIT: "Pending credit", PENDING_APPROVAL: "Pending approval",
  FLIPPED_TO_LTC: "Flipped to LTC", RESOLVED: "Resolved", WRITTEN_OFF: "Written off", RECLASSIFIED: "Reclassified",
};
export const COUNTRY: Record<string, string> = { US: "United States", CA: "Canada", GB: "United Kingdom", DE: "Germany", AU: "Australia", JP: "Japan" };
export const ROLE_LABEL: Record<string, string> = {
  CUSTOMER_SERVICE: "Customer Service", FINANCE: "Finance", FINANCE_LEAD: "Finance Lead", SALES: "Sales",
  COUNTRY_MANAGER: "Country Manager", ADMIN: "Admin",
};
export const cx = (...xs: (string | false | null | undefined)[]) => xs.filter(Boolean).join(" ");
