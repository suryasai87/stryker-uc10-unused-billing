"""Unused billing lines: the live view model (gold facts + Lakebase workflow overlay) and every line action.

Reads go through reader.dataset (never fail). Writes lock the line row (SELECT ... FOR UPDATE), check the caller's
expected_version (optimistic concurrency -> 409 when stale), apply the change and append to change_history in ONE
transaction, then schedule the UC publish of the workflow state.
"""
from __future__ import annotations

import os
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any

from . import lakebase, notifications, publish, reader, store
from .errors import BadRequest, Conflict, Forbidden, NotFound
from .identity import ROLE_LABEL, Identity
from .pg_model import LINE_STATUSES, OPEN_STATUSES
from .rules import MANUAL_TRANSITIONS, RESOLUTIONS, ageing_bucket, merged_policy, score_line, sla

OPEN = set(OPEN_STATUSES)


def today() -> date:
    v = os.environ.get("UC10_TODAY")
    return date.fromisoformat(v) if v else datetime.now(timezone.utc).date()


def _d(v: Any) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, date):
        return v if not isinstance(v, datetime) else v.date()
    return date.fromisoformat(str(v)[:10])


def _ts(v: Any) -> str | None:
    if v is None:
        return None
    return v.isoformat() if hasattr(v, "isoformat") else str(v)


# --------------------------------------------------------------------------------------------- view model
def build_view(g: dict, st: dict | None, rec: dict | None, dec: dict | None, pending: dict | None,
               comments: tuple[int, str | None], policy: dict, ver: int, as_of: date) -> dict:
    status = (st or {}).get("status") or g.get("status") or "OPEN"
    is_open = status in OPEN
    billed = int(g.get("billed_qty") or 0)
    used = (st or {}).get("used_qty_override")
    used = int(g.get("used_qty") or 0) if used is None else int(used)
    unused = max(0, billed - used)
    price = float(g.get("unit_price") or 0)
    rate = float(g.get("usd_rate") or 0)
    unused_value = round(unused * price, 2)
    unused_usd = round(unused * price * rate, 2)
    inv = _d(g.get("invoice_date"))
    age = (as_of - inv).days if inv else int(g.get("ageing_days") or 0)
    bucket = ageing_bucket(age)
    flip_date = _d(g.get("ltc_flip_date")) or _d((st or {}).get("ltc_flip_date"))
    flagged = _d((st or {}).get("flagged_date")) or _d(g.get("flagged_date")) or inv or as_of
    view = {
        "line_id": g["line_id"], "so_number": g.get("so_number"), "so_type": g.get("so_type"),
        "so_line_number": g.get("so_line_number"), "so_line_key": g.get("so_line_key"),
        "order_date": g.get("order_date"), "case_date": g.get("case_date"),
        "invoice_number": g.get("invoice_number"), "invoice_date": g.get("invoice_date"),
        "invoice_pay_status": g.get("invoice_pay_status"), "credit_memo_number": g.get("credit_memo_number"),
        "credit_order_number": g.get("credit_order_number"), "credit_status": g.get("credit_status"),
        "customer_number": g.get("customer_number"), "customer_name": g.get("customer_name"),
        "customer_type": g.get("customer_type"), "country_code": g.get("country_code"),
        "country_name": g.get("country_name"), "region": g.get("region"), "sku": g.get("sku"),
        "item_description": g.get("item_description"), "franchise": g.get("franchise"),
        "product_line": g.get("product_line"), "billed_qty": billed, "used_qty": used, "unused_qty": unused,
        "used_qty_overridden": (st or {}).get("used_qty_override") is not None,
        "unit_price": price, "currency_code": g.get("currency_code"), "usd_rate": rate,
        "billed_value": round(billed * price, 2), "used_value": round(used * price, 2), "unused_value": unused_value,
        "billed_value_usd": round(billed * price * rate, 2), "unused_value_usd": unused_usd,
        "open_exposure_usd": unused_usd if is_open else 0.0,
        "ageing_days": age, "ageing_bucket": bucket, "reason_code": g.get("reason_code"),
        "reason_text": g.get("reason_text"), "status": status, "is_open": is_open,
        "ltc_flip_flag": bool(flip_date), "ltc_flip_date": flip_date.isoformat() if flip_date else None,
        "ltc_agreement_id": (st or {}).get("ltc_agreement_id") or g.get("ltc_agreement_id"),
        "ltc_agreement_status": g.get("ltc_agreement_status"), "consignment_on_hand": g.get("consignment_on_hand"),
        "open_action": ((st or {}).get("open_action") if st else g.get("open_action")) if is_open else None,
        "owner": (st or {}).get("owner") or g.get("owner"), "sales_rep": g.get("sales_rep"),
        "country_manager": g.get("country_manager"), "flagged_date": flagged.isoformat(),
        "source_workbook": g.get("source_workbook"),
        "dq_flags": [f for f in (g.get("dq_flags") or "").split(";") if f],
        "resolution_type": (st or {}).get("resolution_type"), "resolution_note": (st or {}).get("resolution_note"),
        "credit_reference": (st or {}).get("credit_reference"),
        "resolved_at": _ts((st or {}).get("resolved_at")), "version": int((st or {}).get("version") or 0),
        "updated_at": _ts((st or {}).get("updated_at")), "updated_by": (st or {}).get("updated_by"),
        "comment_count": comments[0], "last_comment_at": comments[1],
        "pending_approval": ({"id": pending["id"], "type": pending["request_type"], "step": pending["current_step"],
                              "steps": list(pending["steps"])} if pending else None),
    }
    if is_open:
        scored = score_line(view, policy)
        recommended = rec["priority"] if rec and rec.get("policy_version") == ver else scored["priority"]
        score = rec["score"] if rec and rec.get("policy_version") == ver else scored["score"]
        factors = rec["factors"] if rec and rec.get("policy_version") == ver else scored["factors"]
        confirmed = dec["final_priority"] if dec else None
        effective = confirmed or recommended
        view["priority"] = {
            "recommended": recommended, "score": score, "factors": factors, "explanation": scored["explanation"],
            "confirmed": confirmed, "review": (dec["decision"] if dec else "PENDING_REVIEW"),
            "decided_by": dec["decided_by"] if dec else None, "decided_at": _ts(dec["decided_at"]) if dec else None,
            "reason": dec["reason"] if dec else None, "effective": effective,
            "drift": bool(dec and dec["recommended_priority"] != recommended),
        }
        view["sla"] = sla(flagged, effective, policy, as_of, True)
    else:
        view["priority"] = None
        view["sla"] = None
    return view


def _comment_stats(legacy: list[dict], app: dict) -> dict[str, tuple[int, str | None]]:
    out: dict[str, list] = defaultdict(lambda: [0, None])
    for c in legacy:
        o = out[c.get("line_id")]
        o[0] += 1
        ts = str(c.get("created_at") or "")
        o[1] = max(o[1] or "", ts) or None
    for lid, r in app.items():
        o = out[lid]
        o[0] += int(r["n"])
        ts = _ts(r["last_at"]) or ""
        o[1] = max(o[1] or "", ts) or None
    return {k: (v[0], v[1]) for k, v in out.items()}


def views(ident: Identity) -> tuple[list[dict], dict]:
    res = reader.dataset("line")
    legacy = reader.dataset("business_comment")
    ov = store.overlays()
    ver, policy = store.active_policy()
    stats = _comment_stats(legacy.rows, ov["comments"])
    as_of = today()
    out = []
    for g in res.rows:
        if not ident.sees(g.get("country_code")):
            continue
        lid = g["line_id"]
        out.append(build_view(g, ov["states"].get(lid), ov["recs"].get(lid), ov["decisions"].get(lid),
                              ov["pending"].get(lid), stats.get(lid, (0, None)), policy, ver, as_of))
    out.sort(key=lambda v: (not v["is_open"], -(v["priority"]["score"] if v["priority"] else 0), -v["ageing_days"]))
    meta = reader.combine_sources(res, legacy)
    if not ov["ok"]:
        meta["degraded_reason"] = "; ".join(x for x in (meta.get("degraded_reason"),
                                                         f"workflow state unavailable ({ov['error']}) - build-time status shown") if x)
        meta["source"] = "synthetic" if meta["source"] == "synthetic" else meta["source"]
        meta["workflow_state"] = "unavailable"
    else:
        meta["workflow_state"] = "lakebase"
    meta["policy_version"] = ver
    meta["as_of_date"] = as_of.isoformat()
    meta["scope"] = ident.countries or "all"
    return out, meta


def get_view(ident: Identity, line_id: str) -> tuple[dict, dict]:
    vs, meta = views(ident)
    for v in vs:
        if v["line_id"] == line_id:
            return v, meta
    raise NotFound(f"line {line_id} not found or outside your country scope")


# --------------------------------------------------------------------------------------------- detail
def allowed_actions(ident: Identity, v: dict) -> dict:
    is_open, status = v["is_open"], v["status"]
    pending = v.get("pending_approval")
    return {
        "comment": ident.can("line.comment"),
        "assign": ident.can("line.assign") and is_open,
        "set_status": ident.can("line.status") and is_open and not pending and bool(MANUAL_TRANSITIONS.get(status)),
        "status_options": sorted(MANUAL_TRANSITIONS.get(status, set())) if is_open and not pending else [],
        "resolve": ident.can("line.resolve") and is_open and not pending,
        "flip": ident.can("line.flip") and is_open and not pending and v["unused_qty"] > 0,
        "manual_update": ident.can("line.manual_update") and is_open and not pending,
        "request_write_off": ident.can("approval.request") and is_open and not pending and v["unused_qty"] > 0,
        "request_reclass": ident.can("approval.request") and is_open and not pending and v["unused_qty"] > 0,
        "priority_decide": ident.can("priority.decide") and is_open,
    }


def detail(ident: Identity, line_id: str) -> dict:
    v, meta = get_view(ident, line_id)
    so = reader.dataset("so_line")
    ar = reader.dataset("ar_document")
    stock = reader.dataset("consignment_stock")
    ltc = reader.dataset("ltc_agreement_line")
    legacy = reader.dataset("business_comment")
    so_lines = [r for r in so.rows if r.get("so_number") == v["so_number"]]
    credit_lines = [r for r in so.rows if r.get("is_credit") and r.get("credit_for_so_number") == v["so_number"]
                    and float(r.get("credit_for_line_number") or 0) == float(v["so_line_number"] or 0)]
    doc_numbers = {v["invoice_number"]} | {r.get("invoice_number") for r in credit_lines if r.get("invoice_number")}
    docs = [r for r in ar.rows if r.get("doc_number") in doc_numbers]
    cons = [r for r in stock.rows if r.get("customer_number") == v["customer_number"]]
    agreement = [r for r in ltc.rows if r.get("customer_number") == v["customer_number"]]
    thread = [{"id": f"legacy:{c['comment_id']}", "parent_id": None, "body": c.get("comment_text"),
               "author": c.get("author_name"), "author_role": c.get("author_role"), "created_at": c.get("created_at"),
               "source": "POWER_APPS_LEGACY", "category": c.get("category")}
              for c in legacy.rows if c.get("line_id") == line_id]
    history: list[dict] = []
    approvals: list[dict] = []
    manual: list[dict] = []
    decisions: list[dict] = []
    try:
        with lakebase.connection() as conn:
            for c in conn.execute("SELECT * FROM line_comment WHERE line_id = %s ORDER BY created_at", (line_id,)).fetchall():
                thread.append({"id": str(c["id"]), "parent_id": str(c["parent_id"]) if c["parent_id"] else None,
                               "body": c["body"], "author": c["author"], "author_role": c["author_role"],
                               "created_at": _ts(c["created_at"]), "source": "APP", "category": None})
            history = [{**h, "at": _ts(h["at"])} for h in conn.execute(
                "SELECT * FROM change_history WHERE line_id = %s ORDER BY at DESC, id DESC LIMIT 100", (line_id,)).fetchall()]
            approvals = [_approval_public(a) for a in conn.execute(
                "SELECT * FROM approval_request WHERE line_id = %s ORDER BY requested_at DESC", (line_id,)).fetchall()]
            manual = [{**m, "submitted_at": _ts(m["submitted_at"])} for m in conn.execute(
                "SELECT * FROM manual_update WHERE line_id = %s ORDER BY submitted_at DESC", (line_id,)).fetchall()]
            decisions = [{**d, "decided_at": _ts(d["decided_at"])} for d in conn.execute(
                "SELECT * FROM priority_decision WHERE line_id = %s ORDER BY decided_at DESC", (line_id,)).fetchall()]
    except Exception as exc:  # noqa: BLE001 - detail still renders from UC
        meta["degraded_reason"] = "; ".join(x for x in (meta.get("degraded_reason"), f"app history unavailable ({type(exc).__name__})") if x)
    thread.sort(key=lambda c: str(c.get("created_at") or ""))
    agreements_active = sorted({a["agreement_id"] for a in agreement if a.get("agreement_status") == "Active"})
    return {
        **meta, "line": v, "allowed": allowed_actions(ident, v),
        "trace": {"so_lines": so_lines, "credit_lines": credit_lines, "ar_documents": docs,
                  "consignment_stock": cons, "ltc_agreement_lines": agreement,
                  "active_agreements": agreements_active},
        "comments": thread, "history": history, "approvals": approvals, "manual_updates": manual,
        "priority_decisions": decisions,
        "trace_source": reader.combine_sources(so, ar, stock, ltc)["source"],
    }


def _approval_public(a: dict) -> dict:
    return {**a, "amount_usd": float(a["amount_usd"]), "requested_at": _ts(a["requested_at"]),
            "decided_at": _ts(a["decided_at"]), "steps": list(a["steps"])}


# --------------------------------------------------------------------------------------------- writes
def lock_line(conn, line_id: str, expected_version: int | None) -> dict:
    row = conn.execute("SELECT * FROM line_state WHERE line_id = %s FOR UPDATE", (line_id,)).fetchone()
    if row is None:
        raise NotFound(f"line {line_id} has no workflow state yet")
    if expected_version is not None and int(expected_version) != int(row["version"]):
        raise Conflict(f"line {line_id} changed since you loaded it (version {row['version']}, you had "
                       f"{expected_version}) - reload and retry", code="stale_version",
                       extra={"current_version": row["version"]})
    return row


def update_line(conn, line_id: str, actor: str, **fields: Any) -> int:
    sets = ", ".join(f"{k} = %s" for k in fields)
    row = conn.execute(f"UPDATE line_state SET {sets}{', ' if sets else ''}version = version + 1, updated_at = now(), "
                       f"updated_by = %s WHERE line_id = %s RETURNING version", (*fields.values(), actor, line_id)).fetchone()
    return int(row["version"])


def _visible(ident: Identity, line_id: str) -> dict:
    v, _ = get_view(ident, line_id)
    return v


def _need_reason(text: str | None, what: str = "reason", min_len: int = 5) -> str:
    t = (text or "").strip()
    if len(t) < min_len:
        raise BadRequest(f"a {what} of at least {min_len} characters is required", code="reason_required")
    return t[:2000]


def assign(ident: Identity, line_ids: list[str], owner: str, note: str | None = None) -> dict:
    ident.require("line.assign")
    owner = (owner or "").strip()
    if not owner or len(owner) > 200:
        raise BadRequest("owner is required", code="owner_required")
    if not line_ids or len(line_ids) > 100:
        raise BadRequest("select 1-100 lines")
    vs = {v["line_id"]: v for v in views(ident)[0]}
    missing = [lid for lid in line_ids if lid not in vs]
    if missing:
        raise NotFound(f"lines not found or outside your scope: {missing[:5]}")
    closed = [lid for lid in line_ids if not vs[lid]["is_open"]]
    if closed:
        raise Conflict(f"closed lines cannot be reassigned: {closed[:5]}", code="line_closed")
    done = []
    with lakebase.transaction() as conn:
        for lid in line_ids:
            row = lock_line(conn, lid, None)
            if row["owner"] == owner:
                continue
            ver = update_line(conn, lid, ident.actor, owner=owner, assigned_at=lakebase.now_utc())
            store.history(conn, ident.actor, ident.primary_role, "line", lid, "assign", line_id=lid, field="owner",
                          old=row["owner"], new=owner, reason=note)
            done.append({"line_id": lid, "version": ver})
        if done:
            notifications.enqueue(conn, kind="ASSIGNMENT", dedupe_key=f"ASSIGN:{owner}:{lakebase.now_utc():%Y%m%d%H%M%S%f}",
                                  recipients=[f"{owner} (new owner)"],
                                  subject=f"{len(done)} unused billing line(s) assigned to you",
                                  body=f"{ident.actor} assigned {', '.join(d['line_id'] for d in done)} to {owner}."
                                       + (f" Note: {note}" if note else ""),
                                  line_id=done[0]["line_id"] if len(done) == 1 else None,
                                  country_code=vs[done[0]["line_id"]]["country_code"])
    publish.schedule()
    return {"assigned": done, "skipped": [lid for lid in line_ids if lid not in {d["line_id"] for d in done}]}


def set_status(ident: Identity, line_id: str, status: str, open_action: str | None, note: str | None,
               expected_version: int | None) -> dict:
    ident.require("line.status")
    v = _visible(ident, line_id)
    if status not in LINE_STATUSES:
        raise BadRequest(f"unknown status {status}")
    with lakebase.transaction() as conn:
        row = lock_line(conn, line_id, expected_version)
        if status not in MANUAL_TRANSITIONS.get(row["status"], set()):
            raise Conflict(f"cannot move a {row['status']} line to {status} directly", code="bad_transition")
        fields: dict[str, Any] = {"status": status}
        if open_action is not None:
            fields["open_action"] = open_action.strip()[:300] or None
        ver = update_line(conn, line_id, ident.actor, **fields)
        store.history(conn, ident.actor, ident.primary_role, "line", line_id, "status", line_id=line_id,
                      field="status", old=row["status"], new=status, reason=note)
        if open_action is not None and open_action != row["open_action"]:
            store.history(conn, ident.actor, ident.primary_role, "line", line_id, "open_action", line_id=line_id,
                          field="open_action", old=row["open_action"], new=fields.get("open_action"))
    publish.schedule()
    return {"line_id": line_id, "version": ver, "status": status, "previous": v["status"]}


def resolve(ident: Identity, line_id: str, resolution: str, reference: str | None, note: str | None,
            expected_version: int | None) -> dict:
    ident.require("line.resolve")
    _visible(ident, line_id)
    if resolution not in RESOLUTIONS:
        raise BadRequest(f"resolution must be one of {sorted(RESOLUTIONS)}")
    note = _need_reason(note, "resolution note")
    with lakebase.transaction() as conn:
        row = lock_line(conn, line_id, expected_version)
        if row["status"] not in OPEN or row["status"] == "PENDING_APPROVAL":
            raise Conflict(f"a {row['status']} line cannot be resolved", code="line_not_resolvable")
        ver = update_line(conn, line_id, ident.actor, status="RESOLVED", resolution_type=resolution,
                          resolution_note=f"{reference or ''} {note}".strip()[:500], resolved_at=lakebase.now_utc(),
                          open_action=None, credit_reference=(reference or row["credit_reference"]))
        store.history(conn, ident.actor, ident.primary_role, "line", line_id, "resolve", line_id=line_id,
                      field="status", old=row["status"], new="RESOLVED", reason=f"{resolution}: {note}")
    publish.schedule()
    return {"line_id": line_id, "version": ver, "status": "RESOLVED"}


def flip_to_ltc(ident: Identity, line_id: str, agreement_id: str, flip_date: str | None, reference: str | None,
                note: str | None, expected_version: int | None) -> dict:
    """Record an LTC flip where JDE / the agreement system is not updated yet (controlled manual update)."""
    ident.require("line.flip")
    v = _visible(ident, line_id)
    note = _need_reason(note, "flip justification")
    ltc = reader.dataset("ltc_agreement_line").rows
    agr = {r["agreement_id"]: r for r in ltc if r.get("customer_number") == v["customer_number"]}
    if agreement_id not in agr:
        raise Conflict(f"{agreement_id} is not an LTC agreement of {v['customer_name']}", code="no_agreement")
    if agr[agreement_id].get("agreement_status") != "Active":
        raise Conflict(f"agreement {agreement_id} is {agr[agreement_id].get('agreement_status')}; only an Active "
                       f"agreement can take a flip", code="agreement_not_active")
    fd = _d(flip_date) or today()
    if fd > today() or (_d(v["invoice_date"]) and fd < _d(v["invoice_date"])):
        raise BadRequest("flip date must be between the invoice date and today")
    if v["unused_qty"] <= 0:
        raise Conflict("nothing unused to flip", code="nothing_to_flip")
    with lakebase.transaction() as conn:
        row = lock_line(conn, line_id, expected_version)
        if row["status"] not in OPEN or row["status"] == "PENDING_APPROVAL":
            raise Conflict(f"a {row['status']} line cannot be flipped", code="line_not_flippable")
        ver = update_line(conn, line_id, ident.actor, status="FLIPPED_TO_LTC", ltc_flip_date=fd,
                          ltc_agreement_id=agreement_id, resolution_type="LTC_FLIP",
                          resolution_note=(reference or "")[:200] or None, resolved_at=lakebase.now_utc(), open_action=None)
        conn.execute("INSERT INTO manual_update (line_id, field, old_value, new_value, reason, evidence, submitted_by, status)"
                     " VALUES (%s, 'ltc_flip', NULL, %s, %s, %s, %s, 'APPLIED')",
                     (line_id, f"{agreement_id} on {fd.isoformat()} ({v['unused_qty']} units)", note, reference, ident.actor))
        store.history(conn, ident.actor, ident.primary_role, "line", line_id, "ltc_flip", line_id=line_id,
                      field="status", old=row["status"], new="FLIPPED_TO_LTC",
                      reason=f"{agreement_id} {fd.isoformat()}: {note}")
    publish.schedule()
    return {"line_id": line_id, "version": ver, "status": "FLIPPED_TO_LTC", "ltc_flip_date": fd.isoformat()}


MANUAL_FIELDS = ("used_qty", "credit_reference")


def manual_update(ident: Identity, line_id: str, field: str, new_value: Any, reason: str | None,
                  evidence: str | None, expected_version: int | None) -> dict:
    ident.require("line.manual_update")
    v = _visible(ident, line_id)
    if field not in MANUAL_FIELDS:
        raise BadRequest(f"field must be one of {MANUAL_FIELDS}", code="field_not_allowed")
    reason = _need_reason(reason)
    _, policy = store.active_policy()
    threshold = float(merged_policy(policy)["approval"]["manual_adjustment_review_usd"])
    if field == "used_qty":
        try:
            new = int(new_value)
        except (TypeError, ValueError):
            raise BadRequest("used_qty must be a whole number") from None
        if not 0 <= new <= v["billed_qty"]:
            raise BadRequest(f"used_qty must be between 0 and the billed quantity {v['billed_qty']}", code="out_of_bounds")
        if new == v["used_qty"]:
            raise BadRequest("used_qty is unchanged")
        impact = round((new - v["used_qty"]) * v["unit_price"] * v["usd_rate"], 2)
    else:
        new = str(new_value or "").strip()[:120]
        if not new:
            raise BadRequest("credit_reference is required")
        impact = 0.0
    with lakebase.transaction() as conn:
        row = lock_line(conn, line_id, expected_version)
        if row["status"] not in OPEN or row["status"] == "PENDING_APPROVAL":
            raise Conflict(f"a {row['status']} line cannot be updated manually", code="line_locked")
        old = v["used_qty"] if field == "used_qty" else row["credit_reference"]
        if field == "used_qty" and impact >= threshold:
            # exposure drops by >= threshold: maker-checker through the Finance Lead
            from . import approvals
            req = approvals.create_request(conn, ident, v, "MANUAL_ADJUSTMENT", reason,
                                           {"field": field, "old_value": old, "new_value": new, "impact_usd": impact,
                                            "evidence": evidence}, amount_usd=impact, change_line_status=False)
            conn.execute("INSERT INTO manual_update (line_id, field, old_value, new_value, reason, evidence, submitted_by,"
                         " status, approval_request_id) VALUES (%s,%s,%s,%s,%s,%s,%s,'PENDING_APPROVAL',%s)",
                         (line_id, field, str(old), str(new), reason, evidence, ident.actor, req["id"]))
            store.history(conn, ident.actor, ident.primary_role, "manual_update", line_id, "manual_update_submitted",
                          line_id=line_id, field=field, old=old, new=new,
                          reason=f"{reason} (exposure -USD {impact:,.2f} needs Finance Lead approval)")
            ver = update_line(conn, line_id, ident.actor)
            result = {"line_id": line_id, "version": ver, "status": "PENDING_APPROVAL", "approval_request_id": req["id"]}
        else:
            fields: dict[str, Any] = {"used_qty_override": new} if field == "used_qty" else {"credit_reference": new}
            auto_resolved = field == "used_qty" and new == v["billed_qty"]
            if auto_resolved:
                fields.update(status="RESOLVED", resolution_type="USAGE_CONFIRMED", resolved_at=lakebase.now_utc(),
                              open_action=None, resolution_note="Usage confirmed for the full billed quantity")
            ver = update_line(conn, line_id, ident.actor, **fields)
            conn.execute("INSERT INTO manual_update (line_id, field, old_value, new_value, reason, evidence, submitted_by,"
                         " status) VALUES (%s,%s,%s,%s,%s,%s,%s,'APPLIED')",
                         (line_id, field, None if old is None else str(old), str(new), reason, evidence, ident.actor))
            store.history(conn, ident.actor, ident.primary_role, "manual_update", line_id, "manual_update",
                          line_id=line_id, field=field, old=old, new=new, reason=reason)
            if auto_resolved:
                store.history(conn, ident.actor, ident.primary_role, "line", line_id, "resolve", line_id=line_id,
                              field="status", old=row["status"], new="RESOLVED", reason="USAGE_CONFIRMED (manual update)")
            result = {"line_id": line_id, "version": ver, "status": "RESOLVED" if auto_resolved else row["status"],
                      "applied": True, "impact_usd": impact}
    publish.schedule()
    return result


def add_comment(ident: Identity, line_id: str, body: str, parent_id: str | None) -> dict:
    ident.require("line.comment")
    _visible(ident, line_id)
    body = (body or "").strip()
    if not body:
        raise BadRequest("comment is empty", code="empty_comment")
    if len(body) > 4000:
        raise BadRequest("comment is longer than 4000 characters")
    pid = None
    if parent_id and not str(parent_id).startswith("legacy:"):
        try:
            pid = int(parent_id)
        except ValueError:
            raise BadRequest("bad parent_id") from None
    with lakebase.transaction() as conn:
        if pid is not None and not conn.execute("SELECT 1 FROM line_comment WHERE id = %s AND line_id = %s",
                                                (pid, line_id)).fetchone():
            raise NotFound("parent comment not found on this line")
        row = conn.execute("INSERT INTO line_comment (line_id, parent_id, body, author, author_role) VALUES "
                           "(%s,%s,%s,%s,%s) RETURNING id, created_at",
                           (line_id, pid, body, ident.actor, ROLE_LABEL.get(ident.primary_role, ident.primary_role))).fetchone()
        store.history(conn, ident.actor, ident.primary_role, "comment", str(row["id"]), "comment", line_id=line_id,
                      new=body[:200] + ("..." if len(body) > 200 else ""),
                      reason=f"reply to {parent_id}" if parent_id else None)
    return {"id": str(row["id"]), "created_at": _ts(row["created_at"])}


def require_open_visible(ident: Identity, line_id: str) -> dict:
    v = _visible(ident, line_id)
    if not v["is_open"]:
        raise Conflict(f"line {line_id} is {v['status']}", code="line_closed")
    return v


def assert_can_see(ident: Identity, country: str | None) -> None:
    if not ident.sees(country):
        raise Forbidden("outside your country scope", code="out_of_scope")
