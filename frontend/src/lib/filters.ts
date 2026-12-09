import type { Line } from "./types";

export interface LineFilters {
  q: string; country: string; status: string; bucket: string; priority: string; ctype: string; owner: string;
  sla: string; flip_candidate: string; dq: string; stale: string; disputed: string; flipped: string; customer: string;
  open: string; review: string;
}
export const FILTER_KEYS: (keyof LineFilters)[] = ["q", "country", "status", "bucket", "priority", "ctype", "owner", "sla",
  "flip_candidate", "dq", "stale", "disputed", "flipped", "customer", "open", "review"];

export function readFilters(sp: URLSearchParams): LineFilters {
  const f = {} as LineFilters;
  for (const k of FILTER_KEYS) f[k] = sp.get(k) ?? "";
  return f;
}

function lastMonthRange(today: Date): [string, string] {
  const y = today.getUTCFullYear(), m = today.getUTCMonth();
  const start = new Date(Date.UTC(y, m - 1, 1)).toISOString().slice(0, 10);
  const end = new Date(Date.UTC(y, m, 1)).toISOString().slice(0, 10);
  return [start, end];
}

/** The same predicates the dashboard insights use, so an insight link lands on exactly its lines. */
export function applyFilters(lines: Line[], f: LineFilters, today = new Date()): Line[] {
  const q = f.q.trim().toLowerCase();
  const [lmStart, lmEnd] = lastMonthRange(today);
  return lines.filter((l) => {
    if (q && ![l.line_id, l.customer_name, l.sku, l.item_description, String(l.so_number), String(l.invoice_number), l.owner]
      .some((x) => String(x ?? "").toLowerCase().includes(q))) return false;
    if (f.country && l.country_code !== f.country) return false;
    if (f.open === "1" && !l.is_open) return false;
    if (f.status === "open" && !l.is_open) return false;
    if (f.status === "closed" && l.is_open) return false;
    if (f.status && !["open", "closed"].includes(f.status) && l.status !== f.status) return false;
    if (f.bucket && l.ageing_bucket !== f.bucket) return false;
    if (f.priority && l.priority?.effective !== f.priority) return false;
    if (f.ctype && l.customer_type !== f.ctype) return false;
    if (f.owner && l.owner !== f.owner) return false;
    if (f.sla === "breached" && !l.sla?.breached) return false;
    if (f.review === "pending" && l.priority?.review !== "PENDING_REVIEW") return false;
    if (f.flip_candidate === "1" && !(l.is_open && l.ltc_agreement_status === "Active" && l.unused_qty > 0 && l.status !== "PENDING_APPROVAL")) return false;
    if (f.dq && !l.dq_flags.some((d) => d.startsWith(f.dq))) return false;
    if (f.stale === "1") {
      const last = l.last_comment_at ? new Date(l.last_comment_at).getTime() : 0;
      if (!l.is_open || (last && (today.getTime() - last) / 86400000 <= 30)) return false;
    }
    if (f.disputed === "1" && !(l.is_open && l.invoice_pay_status === "On hold (disputed)")) return false;
    if (f.flipped === "last_month" && !(l.ltc_flip_date && l.ltc_flip_date >= lmStart && l.ltc_flip_date < lmEnd)) return false;
    if (f.flipped === "any" && !l.ltc_flip_flag) return false;
    if (f.customer && String(l.customer_number) !== f.customer) return false;
    return true;
  });
}
