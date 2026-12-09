"""Startup: idempotent migrations as the app SP (so it owns the schema), then seed-if-empty of the demo state.

Seeds are deterministic in content and use timestamps relative to the seed time, so the SLA / approval rules fire
on real ages: four lines await approval (two overdue, one at step 2 of 2), the Finance Lead has reviewed eight
priorities (two overrides), a few app comments / manual updates exist, and the change history tells that story.
No e-mail address is seeded: seeded actors are the fictional people of the source data.
"""
from __future__ import annotations

import json
import logging

from . import admin, lakebase, notifications, priority, reader
from .config import get_settings
from .errors import StoreUnavailable
from .pg_model import REQUIRED_INDEXES, migration_statements
from .rules import DEFAULT_POLICY, approval_steps, score_line

log = logging.getLogger("uc10.seed")

FIN_LEAD = "Anika Verma (Finance Lead)"
FINANCE = "Marcus Hall (Finance)"


def migrate() -> dict:
    schema = get_settings().pg_schema
    stmts = migration_statements(schema)
    with lakebase.connection() as conn:
        for st in stmts:
            conn.execute(st)
        found = {r["indexname"] for r in conn.execute(
            "SELECT indexname FROM pg_indexes WHERE schemaname = %s", (schema,)).fetchall()}
    missing = [i for i in REQUIRED_INDEXES if i not in found]
    if missing:
        raise StoreUnavailable(f"required unique indexes missing: {missing}")
    return {"statements": len(stmts), "indexes_ok": True}


def _count(conn, table: str) -> int:
    return int(conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"])


def seed_if_empty() -> dict:
    out: dict = {}
    with lakebase.connection() as conn:
        if _count(conn, "srv_line") == 0:
            out["serving_cache"] = None
    if "serving_cache" in out:
        out["serving_cache"] = reader.refresh_serving_cache()
    out["bootstrap_admins"] = admin.ensure_bootstrap_admins()
    lines = reader.dataset("line", fresh=True)
    if lines.source == "synthetic":
        raise StoreUnavailable("gold lines unavailable - not seeding workflow state from the synthetic snapshot")
    with lakebase.transaction() as conn:
        if _count(conn, "policy_version") == 0:
            conn.execute("INSERT INTO policy_version (version, doc, active, reason, created_by) VALUES (1, %s::jsonb, true,"
                         " 'Initial policy agreed with Finance: value, ageing and customer type', 'seed')",
                         (json.dumps(DEFAULT_POLICY),))
            out["policy"] = 1
        out["rules"] = notifications.seed_rules(conn)
        first_time = _count(conn, "line_state") == 0
        added = 0
        for g in lines.rows:
            added += conn.execute(
                "INSERT INTO line_state (line_id, status, owner, open_action, flagged_date, assigned_at, resolution_type,"
                " resolved_at, updated_by) VALUES (%s,%s,%s,%s,%s,%s::date,%s,%s,'seed') ON CONFLICT (line_id) DO NOTHING",
                (g["line_id"], g["status"], g["owner"], g["open_action"], g["flagged_date"], g["flagged_date"],
                 {"FLIPPED_TO_LTC": "LTC_FLIP", "RESOLVED": "CREDIT_ISSUED", "WRITTEN_OFF": "WRITE_OFF",
                  "RECLASSIFIED": "RECLASSIFICATION"}.get(g["status"]),
                 g.get("ltc_flip_date") if g["status"] == "FLIPPED_TO_LTC" else None)).rowcount
        out["line_state_added"] = added
        if first_time:
            out["story"] = _seed_story(conn, {g["line_id"]: g for g in lines.rows})
    out["recommendations"] = priority.recompute("seed")
    return out


def _seed_story(conn, by_id: dict[str, dict]) -> dict:
    rows = sorted(by_id.values(), key=lambda g: g["line_id"])
    n = {"approvals": 0, "decisions": 0, "comments": 0, "manual": 0, "history": 0}

    def hist(days: float, actor: str, role: str, etype: str, eid: str, action: str, line_id: str | None = None,
             field: str | None = None, old=None, new=None, reason: str | None = None) -> None:
        conn.execute("INSERT INTO change_history (at, actor, actor_role, entity_type, entity_id, line_id, action, field,"
                     " old_value, new_value, reason) VALUES (now() - make_interval(secs => %s),%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                     (days * 86400, actor, role, etype, eid, line_id, action, field,
                      None if old is None else str(old), None if new is None else str(new), reason))
        n["history"] += 1

    # 1. pending approvals for the four PENDING_APPROVAL lines (ages 9, 6, 3 and 1 days)
    pending = [g for g in rows if g["status"] == "PENDING_APPROVAL"]
    ages = [9, 6, 3, 1]
    for g, age in zip(pending, ages):
        rtype = "RECLASSIFICATION" if g["country_code"] == "GB" else "WRITE_OFF"
        amount = float(g["unused_value_usd"])
        steps = approval_steps(rtype, amount, DEFAULT_POLICY)
        maker = f"{g['owner']} (Customer Service)"
        target = "Sample / demo stock" if rtype == "RECLASSIFICATION" else None
        decisions, step = [], 0
        if len(steps) > 1:   # the > USD 25k write-off already passed the Finance Lead
            decisions = [{"step": 0, "role": "FINANCE_LEAD", "by": FIN_LEAD, "by_key": FIN_LEAD, "acting_role": "FINANCE_LEAD",
                          "decision": "APPROVE", "note": "Customer confirmed the units were scrapped after the recall notice",
                          "at": None}]
            step = 1
        reason = {"WRITE_OFF": "Implants opened in theatre but not used; sterility broken so they cannot be returned or "
                               "flipped to consignment.",
                  "RECLASSIFICATION": "Units were left with the hospital as evaluation samples for a new surgeon - "
                                      "reclassify from unused billing to sample / demo stock."}[rtype]
        row = conn.execute(
            "INSERT INTO approval_request (line_id, request_type, amount_usd, payload, reason, requested_by, requested_role,"
            " requested_at, steps, current_step, decisions) VALUES (%s,%s,%s,%s::jsonb,%s,%s,'CUSTOMER_SERVICE',"
            " now() - make_interval(days => %s),%s,%s,%s::jsonb) RETURNING id",
            (g["line_id"], rtype, amount, json.dumps({"prev_status": "IN_PROGRESS", "target": target, "maker_key": maker,
                                                       "country_code": g["country_code"], "customer_name": g["customer_name"],
                                                       "unused_qty": g["unused_qty"]}),
             reason, maker, age, steps, step, json.dumps(decisions))).fetchone()
        n["approvals"] += 1
        hist(age, maker, "CUSTOMER_SERVICE", "approval", str(row["id"]), "approval_requested", g["line_id"],
             "request_type", None, rtype, f"USD {amount:,.2f}; route {' -> '.join(steps)}")
        hist(age, maker, "CUSTOMER_SERVICE", "line", g["line_id"], "status", g["line_id"], "status", "IN_PROGRESS",
             "PENDING_APPROVAL", f"{rtype} request #{row['id']}")
        if decisions:
            hist(age - 1, FIN_LEAD, "FINANCE_LEAD", "approval", str(row["id"]), "approval_approve", g["line_id"],
                 "step 1 (FINANCE_LEAD)", None, "PENDING", decisions[0]["note"])
    # 2. decided approvals behind the WRITTEN_OFF / RECLASSIFIED lines
    for g in [r for r in rows if r["status"] in ("WRITTEN_OFF", "RECLASSIFIED")]:
        rtype = "WRITE_OFF" if g["status"] == "WRITTEN_OFF" else "RECLASSIFICATION"
        amount = float(g["unused_value_usd"])
        steps = approval_steps(rtype, amount, DEFAULT_POLICY)
        maker = f"{g['owner']} (Customer Service)"
        approver = FINANCE if steps == ["FINANCE"] else FIN_LEAD
        row = conn.execute(
            "INSERT INTO approval_request (line_id, request_type, amount_usd, payload, reason, requested_by, requested_role,"
            " requested_at, steps, current_step, decisions, status, decided_at) VALUES (%s,%s,%s,%s::jsonb,%s,%s,"
            "'CUSTOMER_SERVICE', now() - interval '40 days',%s,0,%s::jsonb,'APPROVED', now() - interval '37 days') RETURNING id",
            (g["line_id"], rtype, amount, json.dumps({"prev_status": "IN_PROGRESS", "maker_key": maker,
                                                       "country_code": g["country_code"],
                                                       "target": "Sample / demo stock" if rtype == "RECLASSIFICATION" else None}),
             "Low-value consumables never returned by the customer after 90+ days of follow-up.", maker, steps,
             json.dumps([{"step": 0, "role": steps[0], "by": approver, "by_key": approver, "acting_role": steps[0],
                          "decision": "APPROVE", "note": "Approved - below materiality, cost of recovery exceeds value",
                          "at": None}]))).fetchone()
        n["approvals"] += 1
        hist(40, maker, "CUSTOMER_SERVICE", "approval", str(row["id"]), "approval_requested", g["line_id"], "request_type",
             None, rtype, f"USD {amount:,.2f}")
        hist(37, approver, steps[0], "approval", str(row["id"]), "approval_approve", g["line_id"], "step 1", None, "APPROVED")
        hist(37, approver, steps[0], "line", g["line_id"], "status", g["line_id"], "status", "PENDING_APPROVAL", g["status"])
    # 3. one rejected write-off on an open line (kept in history)
    rej = next((g for g in rows if g["status"] == "IN_PROGRESS" and g["country_code"] == "JP"), None)
    if rej:
        row = conn.execute(
            "INSERT INTO approval_request (line_id, request_type, amount_usd, payload, reason, requested_by, requested_role,"
            " requested_at, steps, current_step, decisions, status, decided_at) VALUES (%s,'WRITE_OFF',%s,%s::jsonb,%s,%s,"
            "'CUSTOMER_SERVICE', now() - interval '12 days',%s,0,%s::jsonb,'REJECTED', now() - interval '11 days') RETURNING id",
            (rej["line_id"], float(rej["unused_value_usd"]),
             json.dumps({"prev_status": "IN_PROGRESS", "maker_key": f"{rej['owner']} (Customer Service)",
                         "country_code": rej["country_code"]}),
             "Customer unresponsive; propose write-off.", f"{rej['owner']} (Customer Service)",
             approval_steps("WRITE_OFF", float(rej["unused_value_usd"]), DEFAULT_POLICY),
             json.dumps([{"step": 0, "role": "FINANCE", "by": FINANCE, "by_key": FINANCE, "acting_role": "FINANCE",
                          "decision": "REJECT", "note": "Customer holds an LTC agreement - flip or return instead", "at": None}]))).fetchone()
        n["approvals"] += 1
        hist(12, f"{rej['owner']} (Customer Service)", "CUSTOMER_SERVICE", "approval", str(row["id"]), "approval_requested",
             rej["line_id"], "request_type", None, "WRITE_OFF")
        hist(11, FINANCE, "FINANCE", "approval", str(row["id"]), "approval_reject", rej["line_id"], "step 1", None,
             "REJECTED", "Customer holds an LTC agreement - flip or return instead")
    # 4. Finance Lead priority reviews: confirm the six highest-scoring open lines, override two
    open_rows = [g for g in rows if g["is_open"]]
    scored = sorted(((score_line(g, DEFAULT_POLICY), g) for g in open_rows), key=lambda t: (-t[0]["score"], t[1]["line_id"]))
    for i, (s, g) in enumerate(scored[:6]):
        conn.execute("INSERT INTO priority_decision (line_id, recommended_priority, recommended_score, decision, final_priority,"
                     " reason, policy_version, decided_by, decided_at) VALUES (%s,%s,%s,'CONFIRMED',%s,NULL,1,%s,"
                     " now() - make_interval(days => %s))", (g["line_id"], s["priority"], s["score"], s["priority"], FIN_LEAD, 5 - i % 3))
        hist(5 - i % 3, FIN_LEAD, "FINANCE_LEAD", "priority", g["line_id"], "priority_confirmed", g["line_id"], "priority",
             f"recommended {s['priority']}", s["priority"], f"score {s['score']}")
        n["decisions"] += 1
    overrides = [t for t in scored[6:] if t[0]["priority"] in ("P3", "P4")][:2]
    for (s, g), new, why in zip(overrides, ("P2", "P2"), (
            "Customer is in a contract renewal next month - resolve before the negotiation",
            "Same SKU flagged again at this account; repeat pattern needs root-cause follow-up")):
        conn.execute("INSERT INTO priority_decision (line_id, recommended_priority, recommended_score, decision, final_priority,"
                     " reason, policy_version, decided_by, decided_at) VALUES (%s,%s,%s,'OVERRIDDEN',%s,%s,1,%s, now() - interval '2 days')",
                     (g["line_id"], s["priority"], s["score"], new, why, FIN_LEAD))
        hist(2, FIN_LEAD, "FINANCE_LEAD", "priority", g["line_id"], "priority_overridden", g["line_id"], "priority",
             f"recommended {s['priority']}", new, why)
        n["decisions"] += 1
    # 5. a few app comments (one thread with a reply) on the top lines
    for s, g in scored[:3]:
        c1 = conn.execute("INSERT INTO line_comment (line_id, body, author, author_role, created_at) VALUES "
                          "(%s,%s,%s,'Customer Service', now() - interval '4 days') RETURNING id",
                          (g["line_id"], f"Spoke with the materials manager at {g['customer_name']}: {g['unused_qty']} unit(s) "
                                         f"of {g['sku']} are still on the shelf. They prefer to keep them under consignment.",
                           f"{g['owner']} (Customer Service)")).fetchone()
        conn.execute("INSERT INTO line_comment (line_id, parent_id, body, author, author_role, created_at) VALUES "
                     "(%s,%s,%s,%s,'Sales', now() - interval '3 days')",
                     (g["line_id"], c1["id"], "Agreed - the surgeon wants them on site for the next block of cases. "
                                              "I will confirm par levels for an LTC flip.", f"{g['sales_rep']} (Sales)"))
        conn.execute("INSERT INTO line_comment (line_id, body, author, author_role, created_at) VALUES "
                     "(%s,%s,%s,'Finance Lead', now() - interval '1 day')",
                     (g["line_id"], f"Confirmed {s['priority']} - USD {float(g['unused_value_usd']):,.0f} at a "
                                    f"{g['customer_type']}. Please close before month-end.", FIN_LEAD))
        n["comments"] += 3
        hist(4, f"{g['owner']} (Customer Service)", "CUSTOMER_SERVICE", "comment", str(c1["id"]), "comment", g["line_id"])
    # 6. controlled manual updates: a credit reference and a used-quantity correction
    pc = next((g for g in rows if g["status"] == "PENDING_CREDIT"), None)
    if pc:
        ref = f"RMA-{pc['so_number']}-1"
        conn.execute("UPDATE line_state SET credit_reference = %s, version = version + 1 WHERE line_id = %s", (ref, pc["line_id"]))
        conn.execute("INSERT INTO manual_update (line_id, field, old_value, new_value, reason, evidence, submitted_by, status,"
                     " submitted_at) VALUES (%s,'credit_reference',NULL,%s,%s,%s,%s,'APPLIED', now() - interval '3 days')",
                     (pc["line_id"], ref, "JDE credit order entered but the RMA lives in the courier portal",
                      "Courier portal screenshot", f"{pc['owner']} (Customer Service)"))
        hist(3, f"{pc['owner']} (Customer Service)", "CUSTOMER_SERVICE", "manual_update", pc["line_id"], "manual_update",
             pc["line_id"], "credit_reference", None, ref, "RMA reference recorded manually")
        n["manual"] += 1
    uq = next((g for g in rows if g["status"] == "IN_PROGRESS" and int(g["unused_qty"]) >= 2
               and float(g["unused_value_usd"]) / max(1, int(g["unused_qty"])) < 3000), None)
    if uq:
        new = int(g_used := uq["used_qty"]) + 1
        conn.execute("UPDATE line_state SET used_qty_override = %s, version = version + 1 WHERE line_id = %s", (new, uq["line_id"]))
        conn.execute("INSERT INTO manual_update (line_id, field, old_value, new_value, reason, evidence, submitted_by, status,"
                     " submitted_at) VALUES (%s,'used_qty',%s,%s,%s,%s,%s,'APPLIED', now() - interval '6 days')",
                     (uq["line_id"], str(g_used), str(new), "Late usage sheet: one more unit implanted in a revision case",
                      "Signed usage sheet #US-2231", f"{uq['owner']} (Customer Service)"))
        hist(6, f"{uq['owner']} (Customer Service)", "CUSTOMER_SERVICE", "manual_update", uq["line_id"], "manual_update",
             uq["line_id"], "used_qty", g_used, new, "Late usage sheet")
        n["manual"] += 1
    # 7. the migration from the workbook is itself in the history
    hist(14, "seed", "ADMIN", "line", "all", "imported_from_workbooks", None, None, None, f"{len(rows)} lines",
         "Unused billing lines imported from the regional flagging workbooks; Power Apps comments kept read-only")
    return n


def startup() -> dict:
    import os

    res = {"migrate": "skipped (UC10_SKIP_MIGRATE)" if os.environ.get("UC10_SKIP_MIGRATE") else migrate()}
    res["seed"] = seed_if_empty()
    return res
