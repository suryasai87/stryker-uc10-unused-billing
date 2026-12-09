"""Notification service: rules -> outbox -> adapters (Teams webhook, SMTP e-mail) or SIMULATED.

Reminders and escalations are computed by the sweep from real timestamps: each open line's SLA due date (flag date +
SLA days of the priority in force), the age of pending approvals and of unreviewed priority recommendations. Each
message has an idempotency key (rule + entity [+ level/day]), so re-running the sweep never duplicates. Adapters are
used only when configured (TEAMS_WEBHOOK_URL / SMTP_HOST); otherwise the message is recorded as SIMULATED and shown
on the Notifications page.
"""
from __future__ import annotations

import json
import logging
import os
import smtplib
import threading
import urllib.request
from datetime import datetime, timezone
from email.message import EmailMessage

from . import lakebase, store
from .identity import ROLE_LABEL, Identity

log = logging.getLogger("uc10.notifications")

DEFAULT_RULES = [
    ("R-SLA-REMIND", "SLA reminder", "Open line past its SLA due date (flag date + SLA days of its priority)",
     "REMINDER", "LINE", 1, 0, ["OWNER", "FINANCE"], ["EMAIL"]),
    ("R-SLA-ESC1", "SLA escalation to Country Manager", "Open line 7+ days past its SLA due date",
     "ESCALATION", "LINE", 2, 7, ["COUNTRY_MANAGER", "OWNER"], ["EMAIL", "TEAMS"]),
    ("R-SLA-ESC2", "SLA escalation to Finance Lead", "Open line 21+ days past its SLA due date",
     "ESCALATION", "LINE", 3, 21, ["FINANCE_LEAD", "COUNTRY_MANAGER"], ["EMAIL", "TEAMS"]),
    ("R-PRIO-REVIEW", "Priority review reminder", "Daily digest of open lines whose recommended priority the Finance "
     "Lead has not reviewed within the review SLA (days since flagged)", "REMINDER", "PRIORITY_REVIEW", 1, 3,
     ["FINANCE_LEAD"], ["EMAIL"]),
    ("R-APPR-REMIND", "Approval reminder", "Approval request pending for 2+ days", "REMINDER", "APPROVAL", 1, 2,
     ["APPROVER"], ["EMAIL"]),
    ("R-APPR-ESC", "Approval escalation", "Approval request pending for 5+ days", "ESCALATION", "APPROVAL", 2, 5,
     ["FINANCE_LEAD", "COUNTRY_MANAGER"], ["EMAIL", "TEAMS"]),
]

ROLE_MAILBOX = {"FINANCE": "Finance team mailbox", "FINANCE_LEAD": "Finance Lead", "COUNTRY_MANAGER": "Country Manager",
                "CUSTOMER_SERVICE": "Customer Service team mailbox", "SALES": "Sales team mailbox"}


def seed_rules(conn) -> int:
    n = 0
    for rid, name, desc, kind, entity, level, thr, rec, ch in DEFAULT_RULES:
        n += conn.execute("INSERT INTO notification_rule (rule_id, name, description, kind, entity, level, threshold_days,"
                          " recipients, channels, updated_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'seed') "
                          "ON CONFLICT (rule_id) DO NOTHING", (rid, name, desc, kind, entity, level, thr, rec, ch)).rowcount
    return n


def role_recipients(conn, role: str, country: str | None, named: str | None = None) -> list[str]:
    """App users holding the role (country-scoped roles must cover the country) + the role mailbox / named person."""
    out: list[str] = []
    if named:
        out.append(f"{named} ({ROLE_LABEL.get(role, role)})")
    try:
        for r in conn.execute("SELECT email, countries FROM app_user_role WHERE role = %s ORDER BY email", (role,)).fetchall():
            cs = list(r["countries"] or [])
            if not cs or not country or country in cs:
                out.append(r["email"])
    except Exception:  # noqa: BLE001
        pass
    label = ROLE_MAILBOX.get(role, role)
    if role == "COUNTRY_MANAGER" and country:
        label = f"Country Manager {country}"
    if not named:
        out.append(f"{label} <role:{role}{'/' + country if country and role == 'COUNTRY_MANAGER' else ''}>")
    return list(dict.fromkeys(out))


def enqueue(conn, *, kind: str, dedupe_key: str, recipients: list[str], subject: str, body: str,
            line_id: str | None = None, entity_id: str | None = None, country_code: str | None = None,
            rule_id: str | None = None, channels: list[str] | None = None) -> int | None:
    row = conn.execute(
        "INSERT INTO notification_outbox (rule_id, dedupe_key, kind, channels, recipients, subject, body, line_id,"
        " entity_id, country_code) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (dedupe_key) DO NOTHING RETURNING id",
        (rule_id, dedupe_key, kind, channels or ["EMAIL"], recipients, subject[:300], body[:4000], line_id, entity_id,
         country_code)).fetchone()
    if row:
        _kick_delivery()
    return row["id"] if row else None


# ------------------------------------------------------------------------------------------------ adapters
def teams_configured() -> bool:
    return bool(os.environ.get("TEAMS_WEBHOOK_URL"))


def smtp_configured() -> bool:
    return bool(os.environ.get("SMTP_HOST"))


def _send_teams(msg: dict) -> None:
    card = {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": {
        "type": "AdaptiveCard", "version": "1.4", "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "body": [{"type": "TextBlock", "size": "Medium", "weight": "Bolder", "text": msg["subject"], "wrap": True},
                 {"type": "TextBlock", "text": msg["body"], "wrap": True},
                 {"type": "FactSet", "facts": [{"title": "Kind", "value": msg["kind"]},
                                               {"title": "Line", "value": msg.get("line_id") or "-"},
                                               {"title": "To", "value": ", ".join(msg["recipients"])[:300]}]}]}}]}
    req = urllib.request.Request(os.environ["TEAMS_WEBHOOK_URL"], data=json.dumps(card).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310 - configured webhook URL
        if r.status >= 300:
            raise RuntimeError(f"Teams webhook answered {r.status}")


def _send_email(msg: dict) -> None:
    to = [r for r in msg["recipients"] if "@" in r and "<role:" not in r]
    if not to:
        raise RuntimeError("no e-mail addresses among the recipients")
    em = EmailMessage()
    em["Subject"], em["From"], em["To"] = msg["subject"], os.environ.get("SMTP_FROM", "unused-billing@localhost"), ", ".join(to)
    em.set_content(msg["body"])
    with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "587")), timeout=10) as s:
        if os.environ.get("SMTP_STARTTLS", "true").lower() != "false":
            s.starttls()
        if os.environ.get("SMTP_USER"):
            s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
        s.send_message(em)


def deliver_pending(limit: int = 50) -> dict:
    counts = {"SENT": 0, "SIMULATED": 0, "FAILED": 0}
    with lakebase.connection() as conn:
        rows = conn.execute("SELECT * FROM notification_outbox WHERE status IN ('QUEUED','FAILED') AND attempts < 3 "
                            "ORDER BY id LIMIT %s", (limit,)).fetchall()
        for m in rows:
            sent, simulated, errors = [], [], []
            for ch in m["channels"]:
                configured = teams_configured() if ch == "TEAMS" else smtp_configured()
                if not configured:
                    simulated.append(ch)
                    continue
                try:
                    (_send_teams if ch == "TEAMS" else _send_email)(m)
                    sent.append(ch)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{ch}: {type(exc).__name__}: {str(exc)[:120]}")
            status = "FAILED" if errors else ("SENT" if sent else "SIMULATED")
            conn.execute("UPDATE notification_outbox SET status = %s, attempts = attempts + 1, error = %s, "
                         "sent_at = CASE WHEN %s IN ('SENT','SIMULATED') THEN now() ELSE sent_at END WHERE id = %s",
                         (status, "; ".join(errors) or None, status, m["id"]))
            counts[status] += 1
    return counts


def _kick_delivery() -> None:
    def run() -> None:
        try:
            deliver_pending()
        except Exception:  # noqa: BLE001
            log.info("delivery pass failed", exc_info=True)

    threading.Timer(1.0, run).start()


# ------------------------------------------------------------------------------------------------ the sweep
def select_rule(rules: list[dict], age_days: float) -> dict | None:
    """The highest-level active rule whose threshold the age (days past SLA / days pending) has reached."""
    ok = [r for r in rules if r.get("active", True) and age_days >= int(r["threshold_days"])]
    return max(ok, key=lambda r: int(r["level"])) if ok else None


def _system() -> Identity:
    return Identity(email="notification-sweep", roles={"ADMIN"}, is_admin=True)


def sweep() -> dict:
    """Evaluate every active rule against live state; enqueue what fires (idempotent)."""
    from . import workflow

    now = datetime.now(timezone.utc)
    today = workflow.today()
    lines, _ = workflow.views(_system())
    _, policy = store.active_policy()
    review_sla = int(policy.get("review_sla_days", 3))
    fired = {"LINE": 0, "PRIORITY_REVIEW": 0, "APPROVAL": 0}
    with lakebase.transaction() as conn:
        rules = conn.execute("SELECT * FROM notification_rule WHERE active ORDER BY entity, level DESC").fetchall()
        line_rules = [r for r in rules if r["entity"] == "LINE"]
        for v in lines:
            s = v.get("sla")
            if not v["is_open"] or not s or not s["breached"]:
                continue
            past = int(s["days_past_due"])
            rule = select_rule(line_rules, past)
            if rule is None:
                continue
            rec: list[str] = []
            for role in rule["recipients"]:
                if role == "OWNER":
                    rec.append(f"{v['owner']} (owner)")
                elif role == "COUNTRY_MANAGER":
                    rec += role_recipients(conn, role, v["country_code"], named=v.get("country_manager"))
                else:
                    rec += role_recipients(conn, role, v["country_code"])
            pr = v["priority"]["effective"] if v.get("priority") else "-"
            subject = (f"{'Escalation L' + str(rule['level'] - 1) if rule['kind'] == 'ESCALATION' else 'Reminder'}: "
                       f"{v['line_id']} {pr} is {past} day(s) past SLA - USD {v['unused_value_usd']:,.0f} at {v['customer_name']}")
            body = (f"Unused billing line {v['line_id']} (SO {v['so_number']} {v['so_type']} line {v['so_line_number']}, "
                    f"invoice {v['invoice_number']}) for {v['customer_name']} ({v['customer_type']}, {v['country_code']}) "
                    f"is unresolved. Status {v['status']}, owner {v['owner']}, open action: {v['open_action'] or '-'}. "
                    f"Priority {pr}, SLA {s['sla_days']} days from flag date {v['flagged_date']} -> due {s['due_date']}, "
                    f"now {past} day(s) overdue; invoice age {v['ageing_days']} days ({v['ageing_bucket']}). "
                    f"Unused {v['unused_qty']} x {v['sku']} = {v['unused_value']:,.2f} {v['currency_code']}.")
            if enqueue(conn, kind=rule["kind"], dedupe_key=f"{rule['rule_id']}:{v['line_id']}", recipients=list(dict.fromkeys(rec)),
                       subject=subject, body=body, line_id=v["line_id"], country_code=v["country_code"],
                       rule_id=rule["rule_id"], channels=list(rule["channels"])):
                fired["LINE"] += 1
        # priority review digest (one per day)
        rv = next((r for r in rules if r["entity"] == "PRIORITY_REVIEW"), None)
        if rv:
            thr = max(int(rv["threshold_days"]), review_sla)
            pending = [v for v in lines if v["is_open"] and v.get("priority") and v["priority"]["review"] == "PENDING_REVIEW"
                       and (today - workflow._d(v["flagged_date"])).days > thr]
            if pending:
                pending.sort(key=lambda v: -v["priority"]["score"])
                body = (f"{len(pending)} open line(s) have a recommended priority not reviewed within {thr} days of being "
                        f"flagged:\n" + "\n".join(f"- {v['line_id']} {v['priority']['recommended']} (score "
                                                  f"{v['priority']['score']}) {v['customer_name']} {v['country_code']} "
                                                  f"USD {v['unused_value_usd']:,.0f}" for v in pending[:15]))
                if enqueue(conn, kind="DIGEST", dedupe_key=f"{rv['rule_id']}:{today.isoformat()}",
                           recipients=role_recipients(conn, "FINANCE_LEAD", None),
                           subject=f"Priority review: {len(pending)} recommendation(s) awaiting the Finance Lead",
                           body=body, rule_id=rv["rule_id"], channels=list(rv["channels"])):
                    fired["PRIORITY_REVIEW"] += 1
        # approvals
        appr_rules = [r for r in rules if r["entity"] == "APPROVAL"]
        by_line = {v["line_id"]: v for v in lines}
        for a in conn.execute("SELECT * FROM approval_request WHERE status = 'PENDING'").fetchall():
            age = (now - a["requested_at"]).total_seconds() / 86400
            rule = select_rule(appr_rules, age)
            if rule is None:
                continue
            v = by_line.get(a["line_id"], {})
            step_role = a["steps"][a["current_step"]]
            rec = []
            for role in rule["recipients"]:
                rr = step_role if role == "APPROVER" else role
                rec += role_recipients(conn, rr, v.get("country_code"),
                                       named=v.get("country_manager") if rr == "COUNTRY_MANAGER" else None)
            if enqueue(conn, kind=rule["kind"], dedupe_key=f"{rule['rule_id']}:{a['id']}:{a['current_step']}",
                       recipients=list(dict.fromkeys(rec)),
                       subject=f"{'Escalation' if rule['kind'] == 'ESCALATION' else 'Reminder'}: approval #{a['id']} "
                               f"({a['request_type'].replace('_', ' ').lower()}, USD {float(a['amount_usd']):,.0f}) pending {age:.0f} days",
                       body=f"Approval request #{a['id']} for {a['line_id']} ({v.get('customer_name', '')}, "
                            f"{v.get('country_code', '')}) awaits {ROLE_LABEL.get(step_role, step_role)} (step "
                            f"{a['current_step'] + 1} of {len(a['steps'])}) since {a['requested_at']:%Y-%m-%d}. "
                            f"Requested by {a['requested_by']}: {a['reason']}",
                       line_id=a["line_id"], entity_id=str(a["id"]), country_code=v.get("country_code"),
                       rule_id=rule["rule_id"], channels=list(rule["channels"])):
                fired["APPROVAL"] += 1
    delivered = deliver_pending()
    return {"fired": fired, "delivered": delivered, "at": now.isoformat(),
            "adapters": {"teams": teams_configured(), "smtp": smtp_configured()}}


def listing(ident: Identity, limit: int = 100) -> dict:
    rows = lakebase.query("SELECT * FROM notification_outbox ORDER BY created_at DESC, id DESC LIMIT %s", (limit,))
    out = []
    for r in rows:
        if r["country_code"] and not ident.sees(r["country_code"]):
            continue
        if not r["country_code"] and ident.countries and not ident.can("priority.decide"):
            continue
        out.append({**r, "created_at": r["created_at"].isoformat(), "sent_at": r["sent_at"].isoformat() if r["sent_at"] else None})
    rules = [{**r, "updated_at": r["updated_at"].isoformat()} for r in
             lakebase.query("SELECT * FROM notification_rule ORDER BY entity, level")]
    return {"messages": out, "rules": rules, "adapters": {"teams": teams_configured(), "smtp": smtp_configured()}}


def update_rule(ident: Identity, rule_id: str, active: bool | None, threshold_days: int | None,
                channels: list[str] | None, reason: str) -> dict:
    from .errors import BadRequest, NotFound

    ident.require("admin")
    if threshold_days is not None and not 0 <= int(threshold_days) <= 365:
        raise BadRequest("threshold_days must be 0..365")
    if channels is not None and (not channels or set(channels) - {"EMAIL", "TEAMS"}):
        raise BadRequest("channels must be EMAIL and/or TEAMS")
    with lakebase.transaction() as conn:
        r = conn.execute("SELECT * FROM notification_rule WHERE rule_id = %s FOR UPDATE", (rule_id,)).fetchone()
        if r is None:
            raise NotFound(f"rule {rule_id} not found")
        new = {"active": r["active"] if active is None else bool(active),
               "threshold_days": r["threshold_days"] if threshold_days is None else int(threshold_days),
               "channels": list(r["channels"]) if channels is None else channels}
        conn.execute("UPDATE notification_rule SET active = %s, threshold_days = %s, channels = %s, updated_by = %s,"
                     " updated_at = now() WHERE rule_id = %s",
                     (new["active"], new["threshold_days"], new["channels"], ident.actor, rule_id))
        store.history(conn, ident.actor, ident.primary_role, "rule", rule_id, "rule_update",
                      old={k: (list(r[k]) if k == "channels" else r[k]) for k in new}, new=new, reason=reason)
    return {"rule_id": rule_id, **new}
