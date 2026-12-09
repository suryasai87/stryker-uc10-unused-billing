"""Maker-checker approvals for write-offs, reclassifications and large manual adjustments.

Routing comes from the active policy (rules.approval_steps): < finance_max -> FINANCE; < finance_lead_max ->
FINANCE_LEAD; above -> FINANCE_LEAD then the line's COUNTRY_MANAGER. The maker can never decide a step, nor can the
same identity decide two steps. One pending request per line (partial UNIQUE index). Every step is in change_history.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from . import lakebase, notifications, publish, store, workflow
from .errors import BadRequest, Conflict, Forbidden, NotFound
from .identity import ROLE_LABEL, Identity
from .rules import STEP_DECIDERS, approval_steps, merged_policy

TYPES = ("WRITE_OFF", "RECLASSIFICATION")
RECLASS_TARGETS = ("Sample / demo stock", "Customer goodwill (sales budget)", "Price adjustment",
                   "Freight / logistics claim", "Intercompany transfer")
APPROVAL_SLA_DAYS = 2


def _public(a: dict, ident: Identity | None = None, line: dict | None = None) -> dict:
    out = {**a, "amount_usd": float(a["amount_usd"]), "steps": list(a["steps"]),
           "requested_at": a["requested_at"].isoformat() if hasattr(a["requested_at"], "isoformat") else a["requested_at"],
           "decided_at": a["decided_at"].isoformat() if a.get("decided_at") and hasattr(a["decided_at"], "isoformat") else a.get("decided_at")}
    if a["status"] == "PENDING":
        req = a["requested_at"] if isinstance(a["requested_at"], datetime) else datetime.fromisoformat(str(a["requested_at"]))
        age = (datetime.now(timezone.utc) - req).total_seconds() / 86400
        out["age_days"] = round(age, 1)
        out["overdue"] = age > APPROVAL_SLA_DAYS
        out["next_role"] = a["steps"][a["current_step"]]
    if ident is not None:
        out["can_decide"] = _can_decide(ident, a, line) is None
        out["why_not"] = _can_decide(ident, a, line)
        out["is_maker"] = ident.sod_key == (a.get("payload") or {}).get("maker_key")
    if line:
        out["line"] = {k: line.get(k) for k in ("line_id", "customer_name", "customer_type", "country_code", "sku",
                                                "item_description", "unused_qty", "unused_value_usd", "ageing_days",
                                                "ageing_bucket", "status", "owner")}
    return out


def _can_decide(ident: Identity, a: dict, line: dict | None) -> str | None:
    if a["status"] != "PENDING":
        return f"request is {a['status']}"
    step_role = a["steps"][a["current_step"]]
    allowed = STEP_DECIDERS.get(step_role, {step_role}) | {"ADMIN"}
    if not ident.roles & allowed:
        return f"step {a['current_step'] + 1} needs {ROLE_LABEL.get(step_role, step_role)}"
    country = (line or {}).get("country_code") or a.get("payload", {}).get("country_code")
    if step_role == "COUNTRY_MANAGER" and not ident.sees(country):
        return f"needs the Country Manager of {country}"
    payload = a.get("payload") or {}
    if ident.sod_key == payload.get("maker_key"):
        return "maker-checker: you raised this request"
    if any(d.get("by_key") == ident.sod_key for d in (a.get("decisions") or [])):
        return "maker-checker: you already decided an earlier step"
    return None


def create_request(conn, ident: Identity, v: dict, request_type: str, reason: str, payload: dict, *,
                   amount_usd: float | None = None, change_line_status: bool = True) -> dict:
    _, policy = store.active_policy()
    amount = round(float(v["unused_value_usd"] if amount_usd is None else amount_usd), 2)
    steps = approval_steps(request_type, amount, policy)
    payload = {**payload, "maker_key": ident.sod_key, "country_code": v["country_code"],
               "customer_name": v["customer_name"]}
    if conn.execute("SELECT 1 FROM approval_request WHERE line_id = %s AND status = 'PENDING'", (v["line_id"],)).fetchone():
        raise Conflict(f"line {v['line_id']} already has a pending approval", code="approval_pending")
    row = conn.execute(
        "INSERT INTO approval_request (line_id, request_type, amount_usd, payload, reason, requested_by, requested_role,"
        " steps) VALUES (%s,%s,%s,%s::jsonb,%s,%s,%s,%s) RETURNING *",
        (v["line_id"], request_type, amount, json.dumps(payload, default=str), reason, ident.actor,
         ident.primary_role, steps)).fetchone()
    store.history(conn, ident.actor, ident.primary_role, "approval", str(row["id"]), "approval_requested",
                  line_id=v["line_id"], field="request_type", new=request_type,
                  reason=f"USD {amount:,.2f}; route {' -> '.join(steps)}; {reason}")
    if change_line_status:
        workflow.update_line(conn, v["line_id"], ident.actor, status="PENDING_APPROVAL",
                             open_action=f"Awaiting {ROLE_LABEL.get(steps[0], steps[0])} approval of {request_type.replace('_', '-').lower()}")
        store.history(conn, ident.actor, ident.primary_role, "line", v["line_id"], "status", line_id=v["line_id"],
                      field="status", old=v["status"], new="PENDING_APPROVAL", reason=f"{request_type} request #{row['id']}")
    notifications.enqueue(conn, kind="APPROVAL_REQUEST", dedupe_key=f"APPROVAL_REQUEST:{row['id']}:0",
                          recipients=notifications.role_recipients(conn, steps[0], v["country_code"]),
                          subject=f"Approval needed: {request_type.replace('_', ' ').title()} of USD {amount:,.0f} on {v['line_id']}",
                          body=f"{ident.actor} requests a {request_type.replace('_', ' ').lower()} for {v['line_id']} "
                               f"({v['customer_name']}, {v['country_code']}). Route: {' -> '.join(steps)}. Reason: {reason}",
                          line_id=v["line_id"], entity_id=str(row["id"]), country_code=v["country_code"])
    return row


def request(ident: Identity, line_id: str, request_type: str, reason: str | None, target: str | None,
            expected_version: int | None) -> dict:
    ident.require("approval.request")
    if request_type not in TYPES:
        raise BadRequest(f"request_type must be one of {TYPES}")
    reason = workflow._need_reason(reason, "justification", 10)
    if request_type == "RECLASSIFICATION" and target not in RECLASS_TARGETS:
        raise BadRequest(f"target must be one of {RECLASS_TARGETS}", code="bad_target")
    v = workflow.require_open_visible(ident, line_id)
    if v["unused_qty"] <= 0:
        raise Conflict("nothing unused to write off or reclassify", code="nothing_unused")
    with lakebase.transaction() as conn:
        row = workflow.lock_line(conn, line_id, expected_version)
        if row["status"] == "PENDING_APPROVAL":
            raise Conflict("line already awaits an approval", code="approval_pending")
        req = create_request(conn, ident, v, request_type, reason,
                             {"prev_status": row["status"], "prev_open_action": row["open_action"], "target": target,
                              "unused_qty": v["unused_qty"]})
    publish.schedule()
    return _public(req)


def decide(ident: Identity, request_id: int, decision: str, note: str | None, expected_version: int | None) -> dict:
    ident.require("approval.decide")
    if decision not in ("APPROVE", "REJECT"):
        raise BadRequest("decision must be APPROVE or REJECT")
    if decision == "REJECT":
        note = workflow._need_reason(note, "rejection reason")
    with lakebase.transaction() as conn:
        a = conn.execute("SELECT * FROM approval_request WHERE id = %s FOR UPDATE", (request_id,)).fetchone()
        if a is None:
            raise NotFound(f"approval request {request_id} not found")
        v, _ = workflow.get_view(ident, a["line_id"])          # 404 when outside the caller's scope
        if expected_version is not None and int(expected_version) != int(a["version"]):
            raise Conflict(f"request {request_id} changed since you loaded it", code="stale_version",
                           extra={"current_version": a["version"]})
        why = _can_decide(ident, a, v)
        if why:
            raise Forbidden(why, code="cannot_decide")
        step_role = a["steps"][a["current_step"]]
        decisions = list(a["decisions"] or []) + [{
            "step": a["current_step"], "role": step_role, "by": ident.actor, "by_key": ident.sod_key,
            "acting_role": ident.primary_role, "decision": decision, "note": note,
            "at": datetime.now(timezone.utc).isoformat()}]
        final = decision == "REJECT" or a["current_step"] + 1 >= len(a["steps"])
        status = "REJECTED" if decision == "REJECT" else ("APPROVED" if final else "PENDING")
        updated = conn.execute(
            "UPDATE approval_request SET decisions = %s::jsonb, status = %s, current_step = %s, version = version + 1,"
            " decided_at = CASE WHEN %s THEN now() ELSE decided_at END WHERE id = %s RETURNING *",
            (json.dumps(decisions), status, a["current_step"] + (0 if final else 1), final, request_id)).fetchone()
        store.history(conn, ident.actor, ident.primary_role, "approval", str(request_id), f"approval_{decision.lower()}",
                      line_id=a["line_id"], field=f"step {a['current_step'] + 1} ({step_role})", new=status, reason=note)
        if final:
            _apply_outcome(conn, ident, a, v, approved=decision == "APPROVE", note=note)
        else:
            nxt = a["steps"][a["current_step"] + 1]
            notifications.enqueue(conn, kind="APPROVAL_REQUEST", dedupe_key=f"APPROVAL_REQUEST:{request_id}:{a['current_step'] + 1}",
                                  recipients=notifications.role_recipients(conn, nxt, v["country_code"]),
                                  subject=f"Second approval needed: {a['request_type'].replace('_', ' ').title()} of USD {float(a['amount_usd']):,.0f} on {a['line_id']}",
                                  body=f"{ident.actor} approved step {a['current_step'] + 1}; your approval as "
                                       f"{ROLE_LABEL.get(nxt, nxt)} completes it.",
                                  line_id=a["line_id"], entity_id=str(request_id), country_code=v["country_code"])
    publish.schedule()
    return _public(updated)


def _apply_outcome(conn, ident: Identity, a: dict, v: dict, approved: bool, note: str | None) -> None:
    lid, payload, rtype = a["line_id"], a["payload"] or {}, a["request_type"]
    row = workflow.lock_line(conn, lid, None)
    if rtype == "MANUAL_ADJUSTMENT":
        conn.execute("UPDATE manual_update SET status = %s WHERE approval_request_id = %s",
                     ("APPLIED" if approved else "REJECTED", a["id"]))
        if approved:
            new = int(payload["new_value"])
            fields: dict = {"used_qty_override": new}
            if new >= v["billed_qty"]:
                fields.update(status="RESOLVED", resolution_type="USAGE_CONFIRMED", resolved_at=lakebase.now_utc(),
                              open_action=None, resolution_note="Usage confirmed (approved manual adjustment)")
            workflow.update_line(conn, lid, ident.actor, **fields)
            store.history(conn, ident.actor, ident.primary_role, "manual_update", lid, "manual_update", line_id=lid,
                          field="used_qty", old=payload.get("old_value"), new=new, reason=f"approved request #{a['id']}")
        else:
            workflow.update_line(conn, lid, ident.actor)
        return
    if approved:
        status = "WRITTEN_OFF" if rtype == "WRITE_OFF" else "RECLASSIFIED"
        res_note = f"Approved request #{a['id']}" + (f" -> {payload.get('target')}" if payload.get("target") else "")
        workflow.update_line(conn, lid, ident.actor, status=status, resolution_type=rtype, resolution_note=res_note,
                             resolved_at=lakebase.now_utc(), open_action=None)
    else:
        status = payload.get("prev_status") or "IN_PROGRESS"
        workflow.update_line(conn, lid, ident.actor, status=status,
                             open_action=f"{rtype.replace('_', '-').title()} rejected: {note}"[:300])
    store.history(conn, ident.actor, ident.primary_role, "line", lid, "status", line_id=lid, field="status",
                  old=row["status"], new=status, reason=f"{rtype} request #{a['id']} {'approved' if approved else 'rejected'}")


def cancel(ident: Identity, request_id: int, note: str | None) -> dict:
    note = workflow._need_reason(note, "cancellation reason")
    with lakebase.transaction() as conn:
        a = conn.execute("SELECT * FROM approval_request WHERE id = %s FOR UPDATE", (request_id,)).fetchone()
        if a is None:
            raise NotFound(f"approval request {request_id} not found")
        v, _ = workflow.get_view(ident, a["line_id"])
        if a["status"] != "PENDING":
            raise Conflict(f"request is {a['status']}", code="not_pending")
        if ident.sod_key != (a["payload"] or {}).get("maker_key") and not ident.can("admin"):
            raise Forbidden("only the maker (or an admin) can cancel a request", code="not_maker")
        updated = conn.execute("UPDATE approval_request SET status = 'CANCELLED', version = version + 1, decided_at = now()"
                               " WHERE id = %s RETURNING *", (request_id,)).fetchone()
        store.history(conn, ident.actor, ident.primary_role, "approval", str(request_id), "approval_cancelled",
                      line_id=a["line_id"], new="CANCELLED", reason=note)
        if a["request_type"] == "MANUAL_ADJUSTMENT":
            conn.execute("UPDATE manual_update SET status = 'REJECTED' WHERE approval_request_id = %s", (request_id,))
            workflow.update_line(conn, a["line_id"], ident.actor)
        else:
            prev = (a["payload"] or {}).get("prev_status") or "IN_PROGRESS"
            workflow.update_line(conn, a["line_id"], ident.actor, status=prev,
                                 open_action=(a["payload"] or {}).get("prev_open_action"))
            store.history(conn, ident.actor, ident.primary_role, "line", a["line_id"], "status", line_id=a["line_id"],
                          field="status", old="PENDING_APPROVAL", new=prev, reason=f"request #{request_id} cancelled")
    publish.schedule()
    return _public(updated)


def listing(ident: Identity, status: str | None = None) -> dict:
    vs, meta = workflow.views(ident)
    by_line = {v["line_id"]: v for v in vs}
    rows: list[dict] = []
    try:
        sql = "SELECT * FROM approval_request" + (" WHERE status = %s" if status else "") + " ORDER BY requested_at DESC"
        rows = lakebase.query(sql, (status,) if status else None)
    except Exception as exc:  # noqa: BLE001
        meta["degraded_reason"] = "; ".join(x for x in (meta.get("degraded_reason"), f"approvals unavailable ({type(exc).__name__})") if x)
    out = [_public(a, ident, by_line[a["line_id"]]) for a in rows if a["line_id"] in by_line]
    _, policy = store.active_policy()
    return {**meta, "requests": out, "thresholds": merged_policy(policy)["approval"], "reclass_targets": RECLASS_TARGETS,
            "approval_sla_days": APPROVAL_SLA_DAYS}
