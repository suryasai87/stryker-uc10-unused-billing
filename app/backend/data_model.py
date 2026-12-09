"""GET /api/data-model: the ER explorer payload (Architecture -> Domains -> Entities -> Columns).

Columns and descriptions are read live from Unity Catalog (tables API, i.e. the COMMENTs the build wrote) and from
Lakebase pg_catalog; row counts from one UNION ALL count on the warehouse and count(*) in Postgres. When a store is
down the declared model (uc_model / pg_model) is served instead and labelled. Domains, logical relationships, primary
keys and the architecture are declared here and validated by tests against the real tables.
"""
from __future__ import annotations

import logging
import threading
import time

from . import lakebase, warehouse
from .config import get_settings, workspace_client
from .pg_model import TABLES as PG_TABLES
from .uc_model import ALL_TABLES, RELATIONSHIPS

log = logging.getLogger("uc10.data_model")

UC_DOMAINS = [
    ("unused_billing", "Unused billing lines", "The flagged lines from the legacy workbooks, conformed against JDE, "
     "and the gold fact with ageing, exposure, LTC flip and live workflow status.",
     ["bronze_unused_billing_lines", "silver_unused_billing_line", "gold_unused_billing_line", "gold_line_workflow_status"]),
    ("customers", "Customers & exposure", "Customer Master with customer type and country, FX, and the customer / "
     "country exposure roll-ups.",
     ["bronze_customer_master", "bronze_ref_fx_rates", "silver_customer", "gold_customer_exposure", "gold_country_exposure"]),
    ("orders", "JDE orders & invoices", "JDE F4211 sales-order lines, F03B11 invoices / credit memos, F4101 items "
     "and the order-management Sales Order History.",
     ["bronze_jde_f4211_sales_order_detail", "bronze_sales_order_history", "bronze_jde_f03b11_customer_ledger",
      "bronze_jde_f4101_item_master", "silver_so_line", "silver_ar_document", "silver_item"]),
    ("ltc", "LTC consignment", "Long-Term Consignment agreements and flips, consignment stock at customer locations "
     "(F41021) and the monthly flip trend.",
     ["bronze_ltc_consignment_agreements", "bronze_ltc_agreement_lines", "bronze_jde_f41021_item_location",
      "silver_ltc_agreement_line", "silver_consignment_stock", "gold_ltc_flip_monthly"]),
    ("comments", "Business comments", "Legacy Power Apps write-back comments (read-only history) and the app's "
     "threaded comments that replace them.", ["bronze_business_comments", "silver_business_comment"]),
]
PG_DOMAINS = {
    "workflow": ("Workflow & change history", "Live line state, manual updates, comments and the append-only change history."),
    "priority": ("Priority governance", "Versioned policy, rule recommendations and Finance Lead decisions."),
    "approvals": ("Approvals (maker-checker)", "Write-off, reclassification and manual-adjustment requests."),
    "notifications": ("Reminders & escalations", "SLA / age rules and the notification outbox."),
    "access": ("Roles & access", "In-app role grants with country scope, and their audit."),
    "serving": ("Serving cache", "Lakebase copies of the UC datasets the app reads first."),
    "genie": ("Ask Genie", "Persisted questions, generated SQL and the rows shown."),
}
PG_RELATIONSHIPS = [
    ("line_state.line_id", "gold.gold_unused_billing_line.line_id", "live state of"),
    ("priority_recommendation.line_id", "line_state.line_id", "recommendation for"),
    ("priority_decision.line_id", "line_state.line_id", "review of"),
    ("priority_decision.policy_version", "policy_version.version", "under policy"),
    ("priority_recommendation.policy_version", "policy_version.version", "scored with"),
    ("line_comment.line_id", "line_state.line_id", "comment on"),
    ("line_comment.parent_id", "line_comment.id", "reply to"),
    ("approval_request.line_id", "line_state.line_id", "approval for"),
    ("manual_update.line_id", "line_state.line_id", "update of"),
    ("manual_update.approval_request_id", "approval_request.id", "approved by"),
    ("change_history.line_id", "line_state.line_id", "history of"),
    ("notification_outbox.rule_id", "notification_rule.rule_id", "fired by"),
    ("notification_outbox.line_id", "line_state.line_id", "about"),
    ("srv_line.pk", "gold.gold_unused_billing_line.line_id", "cache of"),
    ("srv_business_comment.pk", "silver.silver_business_comment.comment_id", "cache of"),
]

_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()


def _uc_live() -> tuple[dict[str, dict], dict[str, int], str | None]:
    s = get_settings()
    meta: dict[str, dict] = {}
    for t in workspace_client().tables.list(s.catalog, s.schema):
        meta[t.name] = {"comment": t.comment or "",
                        "columns": [{"name": c.name, "type": (c.type_text or str(c.type_name or "")).upper(),
                                     "comment": c.comment or "", "nullable": c.nullable} for c in (t.columns or [])]}
    counts: dict[str, int] = {}
    err = None
    try:
        sql = " UNION ALL ".join(f"SELECT '{t.name}' AS t, count(*) AS n FROM {s.table(t.name)}"
                                 for t in ALL_TABLES if t.name in meta)
        counts = {r["t"]: int(r["n"]) for r in warehouse.cached(sql, ttl_s=600)}
    except Exception as exc:  # noqa: BLE001
        err = f"row counts unavailable ({type(exc).__name__})"
    return meta, counts, err


def _pg_live() -> tuple[dict[str, dict], dict[str, int]]:
    schema = get_settings().pg_schema
    out: dict[str, dict] = {}
    with lakebase.connection() as conn:
        for r in conn.execute(
                "SELECT c.relname AS t, obj_description(c.oid) AS tc, a.attname AS col, format_type(a.atttypid, a.atttypmod) AS typ,"
                " NOT a.attnotnull AS nullable, col_description(c.oid, a.attnum) AS cc FROM pg_class c"
                " JOIN pg_namespace n ON n.oid = c.relnamespace JOIN pg_attribute a ON a.attrelid = c.oid"
                " WHERE n.nspname = %s AND c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped"
                " ORDER BY c.relname, a.attnum", (schema,)).fetchall():
            t = out.setdefault(r["t"], {"comment": r["tc"] or "", "columns": []})
            t["columns"].append({"name": r["col"], "type": r["typ"], "nullable": r["nullable"], "comment": r["cc"] or ""})
        counts = {}
        if out:
            sql = " UNION ALL ".join(f"SELECT '{t}' AS t, count(*) AS n FROM {schema}.{t}" for t in out)
            counts = {r["t"]: int(r["n"]) for r in conn.execute(sql).fetchall()}
    return out, counts


def build_payload() -> dict:
    s = get_settings()
    notes: list[str] = []
    uc_source = "warehouse"
    try:
        uc_meta, uc_counts, err = _uc_live()
        if err:
            notes.append(err)
    except Exception as exc:  # noqa: BLE001
        uc_meta, uc_counts, uc_source = {}, {}, "synthetic"
        notes.append(f"Unity Catalog metadata unavailable ({type(exc).__name__}) - declared model shown")
    pg_source = "lakebase"
    try:
        pg_meta, pg_counts = _pg_live()
    except Exception as exc:  # noqa: BLE001
        pg_meta, pg_counts, pg_source = {}, {}, "synthetic"
        notes.append(f"Lakebase catalog unavailable ({type(exc).__name__}) - declared model shown")

    dom_of = {t: d[0] for d in UC_DOMAINS for t in d[3]}
    schemas: dict[str, dict] = {}
    for t in ALL_TABLES:
        live = uc_meta.get(t.name)
        cols = live["columns"] if live else [{"name": n, "type": ty, "comment": c} for n, ty, c in t.columns]
        sch = schemas.setdefault(t.layer, {"name": t.layer, "schema": t.layer, "layer": t.layer,
                                           "full_name": f"{s.catalog}.{s.schema}",
                                           "comment": f"{t.layer.title()} layer of {s.catalog}.{s.schema}", "tables": []})
        sch["tables"].append({"name": t.name, "table": f"{t.layer}.{t.name}", "full_name": f"{s.catalog}.{s.schema}.{t.name}",
                              "schema": t.layer, "layer": t.layer, "comment": (live or {}).get("comment") or t.comment,
                              "row_count": uc_counts.get(t.name), "columns": cols, "primary_key": t.primary_key,
                              "primary_key_source": "declared", "domain": dom_of.get(t.name, "unused_billing"),
                              "exists": bool(live) if uc_meta else None})
    lb_tables = []
    for t in PG_TABLES:
        live = pg_meta.get(t.name)
        cols = live["columns"] if live else [{"name": n, "type": ty.split()[0], "nullable": "NOT NULL" not in ty and "PRIMARY" not in ty, "comment": c}
                                             for n, ty, c in t.columns]
        pk = [n for n, ty, _ in t.columns if "PRIMARY KEY" in ty]
        lb_tables.append({"name": t.name, "full_name": f"{s.pg_schema}.{t.name}", "schema": s.pg_schema, "store": "lakebase",
                          "comment": (live or {}).get("comment") or t.comment, "row_count": pg_counts.get(t.name),
                          "primary_key": pk, "columns": cols, "domain": f"lb_{t.domain}"})
    domains = [{"id": d[0], "name": d[1], "summary": d[2], "tables": [f"{ALL_BY[t].layer}.{t}" for t in d[3]]}
               for d in UC_DOMAINS]
    for key, (name, summary) in PG_DOMAINS.items():
        domains.append({"id": f"lb_{key}", "name": name, "summary": summary,
                        "tables": [f"{s.pg_schema}.{t.name}" for t in PG_TABLES if t.domain == key]})

    def uc_end(e: str) -> str:
        tbl, col = e.split(".", 1)
        return f"{ALL_BY[tbl].layer}.{tbl}.{col}"

    def pg_end(e: str) -> str:
        parts = e.split(".")
        if parts[0] in ("gold", "silver", "bronze"):
            return e
        return f"{s.pg_schema}.{e}"

    relationships = [{"id": f"rel-{i + 1:02d}", "from": uc_end(f), "to": uc_end(to), "label": lab, "kind": "medallion",
                      "enforced": False} for i, (f, to, lab) in enumerate(RELATIONSHIPS)]
    relationships += [{"id": f"rel-lb-{i + 1:02d}", "from": pg_end(f), "to": pg_end(to), "label": lab,
                       "kind": "operational", "enforced": False} for i, (f, to, lab) in enumerate(PG_RELATIONSHIPS)]
    total_rows = sum(uc_counts.values()) if uc_counts else None
    return {
        "catalog": s.catalog, "schemas": list(schemas.values()),
        "lakebase": {"schema": s.pg_schema, "tier": "stryker-demo / production", "tables": lb_tables},
        "domains": domains, "relationships": relationships, "architecture": architecture(uc_counts, pg_counts),
        "totals": {"uc_tables": len(ALL_TABLES), "lakebase_tables": len(PG_TABLES), "uc_rows": total_rows},
        "source": "synthetic" if (uc_source == "synthetic" and pg_source == "synthetic") else
                  ("warehouse" if uc_source == "warehouse" and pg_source == "synthetic" else
                   ("lakebase" if pg_source == "lakebase" else uc_source)),
        "uc_source": uc_source, "lakebase_source": pg_source,
        "degraded_reason": "; ".join(notes) or None,
    }


ALL_BY = {t.name: t for t in ALL_TABLES}


def architecture(uc_counts: dict, pg_counts: dict) -> dict:
    def rows(layer: str):
        vals = [uc_counts.get(t.name) for t in ALL_TABLES if t.layer == layer]
        return sum(v for v in vals if v is not None) if uc_counts else None

    outside = [
        ("jde", "JD Edwards ERP", "F4211 · F41021 · F03B11 · F4101", "JD",
         "Sales-order lines, consignment stock, invoices / credit memos and items in standard JDE layout",
         ["bronze.bronze_jde_f4211_sales_order_detail", "bronze.bronze_jde_f41021_item_location",
          "bronze.bronze_jde_f03b11_customer_ledger", "bronze.bronze_jde_f4101_item_master"]),
        ("excel", "Excel flagging workbooks", "Regional UB workbooks", "XL",
         "The manual flagging workbooks being replaced - extracted once, never written back",
         ["bronze.bronze_unused_billing_lines"]),
        ("powerapps", "Power Apps comments", "Legacy write-back", "PA",
         "Business comments written back by the old Power Apps form (read-only history)", ["bronze.bronze_business_comments"]),
        ("crm", "CRM / MDM", "Customer Master", "CR", "Customer golden record: type, country, owners",
         ["bronze.bronze_customer_master"]),
        ("ltcsys", "Consignment contracts", "LTC agreements", "LT", "Long-Term Consignment agreements and schedule lines",
         ["bronze.bronze_ltc_consignment_agreements", "bronze.bronze_ltc_agreement_lines"]),
        ("oms", "Order management", "Sales Order History", "OM", "Order headers with case, surgeon, PO and channel",
         ["bronze.bronze_sales_order_history"]),
        ("treasury", "Group Treasury", "Month-end FX", "FX", "Month-end FX rates for USD exposure", ["bronze.bronze_ref_fx_rates"]),
    ]
    nodes = [{"id": i, "label": lab, "vendor": vend, "kind": "external", "zone": "outside", "col": 0, "row": r,
              "logo": None, "mono": mono, "summary": summ,
              "facts": [{"label": "App reads", "value": summ}, {"label": "Write-back", "value": "No - referenced, never copied back"}],
              "targets": tg} for r, (i, lab, vend, mono, summ, tg) in enumerate(outside)]
    inside = [
        ("bronze", "Bronze", "Unity Catalog · raw sources", 1, 0, "bronze", ["unity-catalog", "delta-lake"]),
        ("silver", "Silver", "conformed + DQ flags", 2, 0, "silver", ["unity-catalog", "delta-lake"]),
        ("gold", "Gold", "line fact + roll-ups", 3, 0, "gold", ["unity-catalog", "delta-lake"]),
        ("lakebase", "Lakebase", "workflow system of record", 3, 1, "lakebase", ["lakebase"]),
        ("app", "Databricks App", "worklist · approvals · dashboards", 4, 1, None, ["databricks-apps"]),
        ("genie", "Genie space", "plain-English questions", 4, 0, None, ["genie"]),
    ]
    for i, lab, sub, col, row, lane, prods in inside:
        n_tables = (sum(1 for t in ALL_TABLES if t.layer == lane) if lane in ("bronze", "silver", "gold")
                    else len(PG_TABLES) if lane == "lakebase" else None)
        nodes.append({"id": i, "label": lab, "vendor": sub, "kind": "layer" if lane in ("bronze", "silver", "gold") else
                      ("store" if lane == "lakebase" else "consumer" if i == "app" else "service"),
                      "zone": "inside", "col": col, "row": row, "lane": lane, "products": prods, "summary": sub,
                      "tables": n_tables, "rows": rows(lane) if lane in ("bronze", "silver", "gold") else
                      (sum(pg_counts.values()) if lane == "lakebase" and pg_counts else None), "facts": []})
    edges = [{"from": i, "to": "bronze", "label": "extract (read-only)", "kind": "read"} for i, *_ in outside]
    edges += [{"from": "bronze", "to": "silver", "label": "conform · dedupe · match JDE", "kind": "flow"},
              {"from": "silver", "to": "gold", "label": "ageing · exposure · flips", "kind": "flow"},
              {"from": "gold", "to": "lakebase", "label": "serving cache", "kind": "publish"},
              {"from": "gold", "to": "genie", "label": "governed tables + comments", "kind": "flow"},
              {"from": "lakebase", "to": "app", "label": "workflow state", "kind": "flow"},
              {"from": "app", "to": "gold", "label": "publishes live status", "kind": "publish"}]
    return {"title": "Unused Billing & LTC Flip Tracking - architecture to columns", "boundary": "Databricks",
            "nodes": nodes, "edges": edges}


def payload(fresh: bool = False) -> dict:
    now = time.time()
    with _lock:
        hit = _cache.get("p")
        if hit and not fresh and now - hit[0] < 300:
            return hit[1]
    p = build_payload()
    with _lock:
        _cache["p"] = (now, p)
    return p
