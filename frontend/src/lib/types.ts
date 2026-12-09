import type { Envelope } from "./api";

export interface Factor { factor: string; value: string; points: number; max: number }
export interface Priority {
  recommended: string; score: number; factors: Factor[]; explanation: string; confirmed: string | null;
  review: "PENDING_REVIEW" | "CONFIRMED" | "OVERRIDDEN"; decided_by: string | null; decided_at: string | null;
  reason: string | null; effective: string; drift: boolean;
}
export interface Sla { sla_days: number; due_date: string; days_past_due: number; days_to_due: number; breached: boolean }
export interface Line {
  line_id: string; so_number: number; so_type: string; so_line_number: number; so_line_key: string;
  order_date: string | null; case_date: string | null; invoice_number: number; invoice_date: string;
  invoice_pay_status: string | null; credit_memo_number: number | null; credit_order_number: number | null; credit_status: string;
  customer_number: number; customer_name: string; customer_type: string; country_code: string; country_name: string;
  region: string; sku: string; item_description: string; franchise: string; product_line: string;
  billed_qty: number; used_qty: number; unused_qty: number; used_qty_overridden: boolean; unit_price: number;
  currency_code: string; usd_rate: number; billed_value: number; used_value: number; unused_value: number;
  billed_value_usd: number; unused_value_usd: number; open_exposure_usd: number; ageing_days: number; ageing_bucket: string;
  reason_code: string; reason_text: string; status: string; is_open: boolean; ltc_flip_flag: boolean;
  ltc_flip_date: string | null; ltc_agreement_id: string | null; ltc_agreement_status: string | null;
  consignment_on_hand: number | null; open_action: string | null; owner: string; sales_rep: string; country_manager: string;
  flagged_date: string; source_workbook: string; dq_flags: string[]; resolution_type: string | null;
  resolution_note: string | null; credit_reference: string | null; resolved_at: string | null; version: number;
  updated_at: string | null; updated_by: string | null; comment_count: number; last_comment_at: string | null;
  pending_approval: { id: number; type: string; step: number; steps: string[] } | null;
  priority: Priority | null; sla: Sla | null;
}
export interface LinesResp extends Envelope { lines: Line[]; count: number; policy_version: number; as_of_date: string; scope: string[] | "all"; workflow_state: string }
export interface Me {
  email: string; actor: string; roles: string[]; primary_role: string; role_label: string; countries: string[];
  is_admin: boolean; view_as: string | null; bootstrap_admin: boolean; permissions: string[];
  personas: { key: string; label: string }[];
}
export interface Approval {
  id: number; line_id: string; request_type: string; amount_usd: number; payload: Record<string, unknown>; reason: string;
  requested_by: string; requested_role: string; requested_at: string; steps: string[]; current_step: number;
  decisions: { step: number; role: string; by: string; decision: string; note: string | null; at: string | null }[];
  status: string; version: number; decided_at: string | null; age_days?: number; overdue?: boolean; next_role?: string;
  can_decide?: boolean; why_not?: string | null; is_maker?: boolean;
  line?: Partial<Line>;
}
