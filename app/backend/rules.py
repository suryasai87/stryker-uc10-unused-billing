"""Pure business rules (no I/O): priority scoring, SLA, ageing buckets, approval routing and allowed transitions.

Everything here is deterministic and explainable, so the Finance Lead can see exactly why a line got its priority,
and the tests can pin the behaviour.
"""
from __future__ import annotations

import copy
from datetime import date, timedelta

DEFAULT_POLICY: dict = {
    "name": "Unused billing priority & approval policy",
    # unused USD value -> points (first band whose floor the value reaches)
    "value_bands_usd": [[50000, 40], [20000, 30], [5000, 20], [1000, 10], [0, 5]],
    "ageing_points": {"0-30": 5, "31-60": 15, "61-90": 25, "90+": 35},
    "customer_type_points": {"Strategic Key Account": 25, "Key Account": 15, "Standard": 5},
    # score -> priority (first band whose floor the score reaches)
    "priority_bands": [[75, "P1"], [55, "P2"], [35, "P3"], [0, "P4"]],
    # days from the flag date to resolve the line, by priority in force
    "sla_days": {"P1": 10, "P2": 20, "P3": 30, "P4": 45},
    # write-off / reclassification routing (USD): below finance_max -> FINANCE; below finance_lead_max -> FINANCE_LEAD;
    # at or above -> FINANCE_LEAD then the COUNTRY_MANAGER of the line's country
    "approval": {"finance_max_usd": 5000, "finance_lead_max_usd": 25000, "manual_adjustment_review_usd": 5000},
    "review_sla_days": 3,
}

AGEING_BUCKETS = ("0-30", "31-60", "61-90", "90+")


def merged_policy(doc: dict | None) -> dict:
    p = copy.deepcopy(DEFAULT_POLICY)
    for k, v in (doc or {}).items():
        if isinstance(v, dict) and isinstance(p.get(k), dict):
            p[k].update(v)
        else:
            p[k] = v
    return p


def validate_policy(doc: dict) -> list[str]:
    """Return a list of problems (empty = valid)."""
    errs: list[str] = []
    p = merged_policy(doc)
    try:
        vb = p["value_bands_usd"]
        if not vb or any(len(b) != 2 for b in vb) or [b[0] for b in vb] != sorted([b[0] for b in vb], reverse=True):
            errs.append("value_bands_usd must be [floor, points] pairs sorted by floor descending")
        if vb and vb[-1][0] != 0:
            errs.append("value_bands_usd must end with a floor of 0")
        for b in vb:
            if not (0 <= float(b[1]) <= 100):
                errs.append("value points must be 0..100")
        if set(p["ageing_points"]) != set(AGEING_BUCKETS):
            errs.append(f"ageing_points needs exactly {AGEING_BUCKETS}")
        if set(p["customer_type_points"]) != {"Strategic Key Account", "Key Account", "Standard"}:
            errs.append("customer_type_points needs Strategic Key Account, Key Account, Standard")
        pb = p["priority_bands"]
        if [b[1] for b in pb] != ["P1", "P2", "P3", "P4"] or pb[-1][0] != 0:
            errs.append("priority_bands must be P1..P4 with descending floors ending at 0")
        if [b[0] for b in pb] != sorted([b[0] for b in pb], reverse=True):
            errs.append("priority_bands floors must descend")
        sla = p["sla_days"]
        if set(sla) != {"P1", "P2", "P3", "P4"} or any(int(v) < 1 or int(v) > 365 for v in sla.values()):
            errs.append("sla_days needs P1..P4 between 1 and 365")
        ap = p["approval"]
        if not (0 < float(ap["finance_max_usd"]) < float(ap["finance_lead_max_usd"])):
            errs.append("approval thresholds must satisfy 0 < finance_max_usd < finance_lead_max_usd")
        max_score = max(b[1] for b in vb) + max(p["ageing_points"].values()) + max(p["customer_type_points"].values())
        if max_score > 100:
            errs.append(f"maximum possible score is {max_score}; keep it <= 100")
    except (KeyError, TypeError, ValueError) as exc:
        errs.append(f"malformed policy: {exc}")
    return errs


def ageing_bucket(days: int) -> str:
    if days <= 30:
        return "0-30"
    if days <= 60:
        return "31-60"
    if days <= 90:
        return "61-90"
    return "90+"


def score_line(line: dict, policy: dict) -> dict:
    """Explainable priority: value points + ageing points + customer-type points (0-100) -> P1..P4."""
    p = merged_policy(policy)
    value = float(line.get("unused_value_usd") or 0)
    bucket = line.get("ageing_bucket") or ageing_bucket(int(line.get("ageing_days") or 0))
    ctype = line.get("customer_type") or "Standard"
    v_pts = next((int(pts) for floor, pts in p["value_bands_usd"] if value >= floor), 0)
    a_pts = int(p["ageing_points"].get(bucket, 0))
    c_pts = int(p["customer_type_points"].get(ctype, 0))
    score = max(0, min(100, v_pts + a_pts + c_pts))
    priority = next((pr for floor, pr in p["priority_bands"] if score >= floor), "P4")
    max_v = max(b[1] for b in p["value_bands_usd"])
    factors = [
        {"factor": "Billing value", "value": f"USD {value:,.0f} unused", "points": v_pts, "max": max_v},
        {"factor": "Ageing bucket", "value": f"{bucket} days", "points": a_pts, "max": max(p["ageing_points"].values())},
        {"factor": "Customer type", "value": ctype, "points": c_pts, "max": max(p["customer_type_points"].values())},
    ]
    top = max(factors, key=lambda f: f["points"] / max(1, f["max"]))
    explanation = (f"{priority} (score {score}): {v_pts} pts for USD {value:,.0f} unused, {a_pts} pts for the {bucket} "
                   f"day bucket, {c_pts} pts as a {ctype}. Strongest driver: {top['factor'].lower()}.")
    return {"score": score, "priority": priority, "factors": factors, "explanation": explanation}


def sla(flagged: date, priority: str, policy: dict, today: date, is_open: bool) -> dict:
    p = merged_policy(policy)
    days = int(p["sla_days"].get(priority, 45))
    due = flagged + timedelta(days=days)
    past = (today - due).days
    return {"sla_days": days, "due_date": due.isoformat(), "days_past_due": max(0, past) if is_open else 0,
            "days_to_due": (due - today).days, "breached": bool(is_open and past > 0)}


def approval_steps(request_type: str, amount_usd: float, policy: dict) -> list[str]:
    ap = merged_policy(policy)["approval"]
    big = amount_usd >= float(ap["finance_lead_max_usd"])
    if request_type == "RECLASSIFICATION":
        return ["FINANCE_LEAD", "COUNTRY_MANAGER"] if big else ["FINANCE_LEAD"]
    if request_type == "MANUAL_ADJUSTMENT":
        return ["FINANCE_LEAD"]
    if amount_usd < float(ap["finance_max_usd"]):
        return ["FINANCE"]
    return ["FINANCE_LEAD", "COUNTRY_MANAGER"] if big else ["FINANCE_LEAD"]


# roles allowed to decide a step (FINANCE steps may also be decided by the Finance Lead)
STEP_DECIDERS = {"FINANCE": {"FINANCE", "FINANCE_LEAD"}, "FINANCE_LEAD": {"FINANCE_LEAD"},
                 "COUNTRY_MANAGER": {"COUNTRY_MANAGER"}}

# status transitions a user can make directly (everything else goes through resolve / flip / approvals)
MANUAL_TRANSITIONS = {
    "OPEN": {"IN_PROGRESS", "PENDING_CREDIT"},
    "IN_PROGRESS": {"OPEN", "PENDING_CREDIT"},
    "PENDING_CREDIT": {"IN_PROGRESS"},
    "PENDING_APPROVAL": set(),
}
RESOLUTIONS = {"CREDIT_ISSUED", "USAGE_CONFIRMED", "REBILLED"}
