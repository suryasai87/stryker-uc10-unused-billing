"""Management dashboard, country roll-ups and rule-based actionable insights - computed from the live line views."""
from __future__ import annotations

from collections import defaultdict
from datetime import date

from . import approvals, reader, workflow
from .identity import Identity
from .rules import AGEING_BUCKETS

COUNTRY_NAMES = {"US": "United States", "CA": "Canada", "GB": "United Kingdom", "DE": "Germany", "AU": "Australia",
                 "JP": "Japan"}


def _month(d: date, delta: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + delta, 12)
    return date(y, m + 1, 1)


def _fmt(x: float) -> str:
    return f"USD {x:,.0f}"


def dashboard(ident: Identity) -> dict:
    lines, meta = workflow.views(ident)
    today = workflow.today()
    open_ = [v for v in lines if v["is_open"]]
    exposure = sum(v["open_exposure_usd"] for v in open_)
    by_bucket = {b: {"bucket": b, "usd": 0.0, "lines": 0} for b in AGEING_BUCKETS}
    by_country: dict[str, dict] = {}
    by_type: dict[str, dict] = defaultdict(lambda: {"usd": 0.0, "lines": 0})
    by_status: dict[str, int] = defaultdict(int)
    by_customer: dict[int, dict] = {}
    for v in lines:
        by_status[v["status"]] += 1
    for v in open_:
        b = by_bucket[v["ageing_bucket"]]
        b["usd"] += v["open_exposure_usd"]
        b["lines"] += 1
        c = by_country.setdefault(v["country_code"], {"country_code": v["country_code"], "country_name": v["country_name"],
                                                       "usd": 0.0, "lines": 0, **{f"b_{k}": 0.0 for k in AGEING_BUCKETS},
                                                       "breaches": 0})
        c["usd"] += v["open_exposure_usd"]
        c["lines"] += 1
        c[f"b_{v['ageing_bucket']}"] += v["open_exposure_usd"]
        c["breaches"] += 1 if (v.get("sla") or {}).get("breached") else 0
        t = by_type[v["customer_type"]]
        t["usd"] += v["open_exposure_usd"]
        t["lines"] += 1
        cu = by_customer.setdefault(v["customer_number"], {"customer_number": v["customer_number"],
                                                            "customer_name": v["customer_name"],
                                                            "customer_type": v["customer_type"],
                                                            "country_code": v["country_code"], "usd": 0.0, "lines": 0,
                                                            "max_age": 0})
        cu["usd"] += v["open_exposure_usd"]
        cu["lines"] += 1
        cu["max_age"] = max(cu["max_age"], v["ageing_days"])

    # LTC flip trend: the last 6 calendar months incl. the current one
    months = [_month(today, -i) for i in range(5, -1, -1)]
    trend = {m.isoformat(): {"month": m.isoformat(), "flips": 0, "usd": 0.0} for m in months}
    for v in lines:
        if v["ltc_flip_date"]:
            d = date.fromisoformat(v["ltc_flip_date"])
            k = date(d.year, d.month, 1).isoformat()
            if k in trend:
                trend[k]["flips"] += 1
                trend[k]["usd"] += v["unused_value_usd"]
    last_month = _month(today, -1).isoformat()
    prior_month = _month(today, -2).isoformat()

    breaches = [v for v in open_ if (v.get("sla") or {}).get("breached")]
    by_owner: dict[str, int] = defaultdict(int)
    for v in breaches:
        by_owner[v["owner"]] += 1
    appr = approvals.listing(ident, "PENDING")
    overdue_appr = [a for a in appr["requests"] if a.get("overdue")]
    pending_review = [v for v in open_ if v.get("priority") and v["priority"]["review"] == "PENDING_REVIEW"]

    insights = _insights(lines, open_, breaches, by_owner, overdue_appr, pending_review, trend, last_month, prior_month,
                         by_country, today)
    kpis = {
        "open_lines": len(open_), "open_exposure_usd": round(exposure, 2),
        "exposure_90_plus_usd": round(by_bucket["90+"]["usd"], 2), "lines_90_plus": by_bucket["90+"]["lines"],
        "ska_exposure_usd": round(by_type["Strategic Key Account"]["usd"], 2),
        "ltc_flips_last_month": trend.get(last_month, {}).get("flips", 0),
        "ltc_flips_last_month_usd": round(trend.get(last_month, {}).get("usd", 0.0), 2),
        "ltc_flips_prior_month": trend.get(prior_month, {}).get("flips", 0),
        "sla_breaches": len(breaches), "pending_approvals": len(appr["requests"]), "overdue_approvals": len(overdue_appr),
        "pending_priority_reviews": len(pending_review),
        "avg_open_age_days": round(sum(v["ageing_days"] for v in open_) / len(open_), 1) if open_ else 0,
        "closed_lines": len(lines) - len(open_),
        "p1_open": sum(1 for v in open_ if v["priority"] and v["priority"]["effective"] == "P1"),
    }
    return {**meta, "kpis": kpis,
            "exposure_by_bucket": [{**b, "usd": round(b["usd"], 2)} for b in by_bucket.values()],
            "exposure_by_country": sorted(({**c, "usd": round(c["usd"], 2)} for c in by_country.values()), key=lambda c: -c["usd"]),
            "exposure_by_customer_type": [{"customer_type": k, "usd": round(v["usd"], 2), "lines": v["lines"]}
                                          for k, v in sorted(by_type.items(), key=lambda kv: -kv[1]["usd"])],
            "status_mix": [{"status": k, "lines": n} for k, n in sorted(by_status.items())],
            "ltc_flip_trend": [{**t, "usd": round(t["usd"], 2)} for t in trend.values()],
            "last_month": last_month,
            "sla_breaches_by_owner": [{"owner": k, "breaches": n} for k, n in sorted(by_owner.items(), key=lambda kv: -kv[1])],
            "top_customers": sorted(({**c, "usd": round(c["usd"], 2)} for c in by_customer.values()), key=lambda c: -c["usd"])[:8],
            "insights": insights}


def _insights(lines, open_, breaches, by_owner, overdue_appr, pending_review, trend, last_month, prior_month,
              by_country, today) -> list[dict]:
    out: list[dict] = []
    old = [v for v in open_ if v["ageing_bucket"] == "90+"]
    if old:
        usd = sum(v["open_exposure_usd"] for v in old)
        ska = sum(v["open_exposure_usd"] for v in old if v["customer_type"] == "Strategic Key Account")
        out.append({"id": "aged_90", "severity": "high", "title": f"{len(old)} lines older than 90 days hold {_fmt(usd)}",
                    "detail": f"{ska / usd * 100:.0f}% of it sits with Strategic Key Accounts - these score highest for "
                              f"follow-up.", "link": "/lines?bucket=90%2B&open=1"})
        worst = max(by_country.values(), key=lambda c: c["b_90+"])
        if worst["b_90+"] > 0:
            n = sum(1 for v in old if v["country_code"] == worst["country_code"])
            out.append({"id": "country_90", "severity": "high",
                        "title": f"{worst['country_name']} carries the largest 90+ exposure ({_fmt(worst['b_90+'])})",
                        "detail": f"{n} line(s) older than 90 days in {worst['country_name']}.",
                        "link": f"/countries/{worst['country_code']}"})
    if breaches:
        top_owner, n = max(by_owner.items(), key=lambda kv: kv[1])
        out.append({"id": "sla", "severity": "high", "title": f"{len(breaches)} open lines are past their SLA",
                    "detail": f"{top_owner} owns {n} of them; reminders and escalations go out from the outbox.",
                    "link": "/lines?sla=breached"})
    cand = [v for v in open_ if v["ltc_agreement_status"] == "Active" and v["unused_qty"] > 0
            and v["status"] != "PENDING_APPROVAL"]
    if cand:
        out.append({"id": "flip_candidates", "severity": "medium",
                    "title": f"{len(cand)} lines ({_fmt(sum(v['open_exposure_usd'] for v in cand))}) could flip to LTC",
                    "detail": "The customer already holds an Active LTC agreement: flipping keeps the stock on site "
                              "instead of a credit-and-return.", "link": "/lines?flip_candidate=1"})
    stale = [v for v in lines if "WORKBOOK_STALE_STATUS" in v["dq_flags"]]
    if stale:
        out.append({"id": "stale_workbook", "severity": "info",
                    "title": f"{len(stale)} lines were closed by JDE credit memos while the workbook still said Open",
                    "detail": "JDE F03B11 credit memos are authoritative - the app shows them as Resolved.",
                    "link": "/lines?dq=WORKBOOK_STALE_STATUS"})
    flips_ex = [v for v in lines if any(f.startswith("FLIP_") for f in v["dq_flags"])]
    if flips_ex:
        out.append({"id": "flip_exceptions", "severity": "medium",
                    "title": f"{len(flips_ex)} LTC flips need follow-up",
                    "detail": "Credit memo not posted, stock missing from the consignment location, or the flip falls "
                              "outside the agreement term.", "link": "/lines?dq=FLIP_"})
    no_touch = [v for v in open_ if not v["last_comment_at"]
                or (today - date.fromisoformat(str(v["last_comment_at"])[:10])).days > 30]
    if no_touch:
        out.append({"id": "no_followup", "severity": "medium",
                    "title": f"{len(no_touch)} open lines have no comment in 30+ days",
                    "detail": "No recorded customer contact or note - follow up or reassign.", "link": "/lines?stale=1"})
    disputed = [v for v in open_ if v.get("invoice_pay_status") == "On hold (disputed)"]
    if disputed:
        out.append({"id": "disputed", "severity": "info",
                    "title": f"{len(disputed)} open lines sit on short-paid (disputed) invoices",
                    "detail": "The customer withheld payment for the unused items; resolving them releases cash.",
                    "link": "/lines?disputed=1"})
    if overdue_appr:
        out.append({"id": "approvals", "severity": "high", "title": f"{len(overdue_appr)} approvals are overdue",
                    "detail": "Write-off / reclassification requests pending longer than the approval SLA.",
                    "link": "/approvals"})
    if pending_review:
        out.append({"id": "review", "severity": "medium",
                    "title": f"{len(pending_review)} recommended priorities await Finance Lead review",
                    "detail": "Confirm or override (with a reason) on the Priority review page.", "link": "/priority"})
    lm, pm = trend.get(last_month, {}).get("flips", 0), trend.get(prior_month, {}).get("flips", 0)
    if lm or pm:
        delta = f"{(lm - pm) / pm * 100:+.0f}%" if pm else "new"
        out.append({"id": "flip_trend", "severity": "info", "title": f"{lm} lines flipped to LTC last month ({delta} vs the month before)",
                    "detail": f"{_fmt(trend.get(last_month, {}).get('usd', 0.0))} of unused billing converted to "
                              f"consignment instead of credit-and-return.", "link": "/lines?flipped=last_month"})
    return out


def countries(ident: Identity) -> dict:
    lines, meta = workflow.views(ident)
    cust = reader.dataset("customer")
    out: dict[str, dict] = {}
    for c in cust.rows:
        if not ident.sees(c.get("country_code")):
            continue
        cc = c["country_code"]
        o = out.setdefault(cc, {"country_code": cc, "country_name": c.get("country_name") or COUNTRY_NAMES.get(cc, cc),
                                "region": c.get("region"), "country_manager": c.get("country_manager"),
                                "customers": [], "open_lines": 0, "open_exposure_usd": 0.0, "lines_90_plus": 0,
                                "exposure_90_plus_usd": 0.0, "ltc_flips": 0, "sla_breaches": 0, "total_lines": 0})
        o["customers"].append({"customer_number": c["customer_number"], "customer_name": c["customer_name"],
                               "customer_type": c["customer_type"], "city": c.get("city"), "cs_owner": c.get("cs_owner"),
                               "ltc_agreement_id": c.get("ltc_agreement_id"),
                               "ltc_agreement_status": c.get("ltc_agreement_status"),
                               "open_lines": 0, "open_exposure_usd": 0.0, "max_age": 0, "ltc_flips": 0})
    for v in lines:
        o = out.get(v["country_code"])
        if o is None:
            continue
        cu = next((c for c in o["customers"] if c["customer_number"] == v["customer_number"]), None)
        o["total_lines"] += 1
        if v["ltc_flip_flag"]:
            o["ltc_flips"] += 1
            if cu:
                cu["ltc_flips"] += 1
        if v["is_open"]:
            o["open_lines"] += 1
            o["open_exposure_usd"] += v["open_exposure_usd"]
            if v["ageing_bucket"] == "90+":
                o["lines_90_plus"] += 1
                o["exposure_90_plus_usd"] += v["open_exposure_usd"]
            if (v.get("sla") or {}).get("breached"):
                o["sla_breaches"] += 1
            if cu:
                cu["open_lines"] += 1
                cu["open_exposure_usd"] += v["open_exposure_usd"]
                cu["max_age"] = max(cu["max_age"], v["ageing_days"])
    for o in out.values():
        o["open_exposure_usd"] = round(o["open_exposure_usd"], 2)
        o["exposure_90_plus_usd"] = round(o["exposure_90_plus_usd"], 2)
        for c in o["customers"]:
            c["open_exposure_usd"] = round(c["open_exposure_usd"], 2)
        o["customers"].sort(key=lambda c: -c["open_exposure_usd"])
    rank = {"lakebase": 0, "warehouse": 1, "synthetic": 2}
    if rank.get(cust.source, 2) > rank.get(meta.get("source") or "synthetic", 2):
        meta = {**meta, "source": cust.source}
    if cust.degraded_reason:
        meta = {**meta, "degraded_reason": "; ".join(x for x in (meta.get("degraded_reason"), cust.degraded_reason) if x)}
    return {**meta, "countries": sorted(out.values(), key=lambda o: -o["open_exposure_usd"])}
