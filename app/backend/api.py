"""Every /api route. Reads return an envelope {source, as_of, degraded_reason, ...}; writes return the change or a typed
error (400/403/404/409/503). Identity and country scope are resolved per request (identity.from_request)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from . import (admin, approvals, data_model, genie, identity, insights, lakebase, notifications, platform_info,
               priority, publish, reader, store, warehouse, workflow)
from .config import get_settings
from .errors import Forbidden
from .identity import Identity

router = APIRouter(prefix="/api")


def current(request: Request) -> Identity:
    return identity.from_request(request)


def member(request: Request) -> Identity:
    ident = identity.from_request(request)
    identity.require_any_role(ident)
    return ident


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CommentIn(Strict):
    body: str = Field(min_length=1, max_length=4000)
    parent_id: str | None = None


class AssignIn(Strict):
    owner: str = Field(min_length=1, max_length=200)
    note: str | None = Field(default=None, max_length=500)


class BulkAssignIn(AssignIn):
    line_ids: list[str] = Field(min_length=1, max_length=100)


class StatusIn(Strict):
    status: str
    open_action: str | None = Field(default=None, max_length=300)
    note: str | None = Field(default=None, max_length=1000)
    expected_version: int | None = None


class ResolveIn(Strict):
    resolution: str
    reference: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=1000)
    expected_version: int | None = None


class FlipIn(Strict):
    agreement_id: str = Field(min_length=3, max_length=60)
    flip_date: str | None = None
    reference: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=1000)
    expected_version: int | None = None


class ManualIn(Strict):
    field: str
    new_value: Any
    reason: str | None = Field(default=None, max_length=1000)
    evidence: str | None = Field(default=None, max_length=300)
    expected_version: int | None = None


class ApprovalRequestIn(Strict):
    request_type: str
    reason: str | None = Field(default=None, max_length=1000)
    target: str | None = None
    expected_version: int | None = None


class DecisionIn(Strict):
    decision: str
    note: str | None = Field(default=None, max_length=1000)
    expected_version: int | None = None


class CancelIn(Strict):
    note: str | None = Field(default=None, max_length=1000)


class PriorityIn(Strict):
    decision: str
    priority: str | None = None
    reason: str | None = Field(default=None, max_length=1000)


class BulkConfirmIn(Strict):
    line_ids: list[str] = Field(min_length=1, max_length=100)


class AskIn(Strict):
    question: str = Field(min_length=3, max_length=500)
    conversation_id: str | None = None


class RuleIn(Strict):
    active: bool | None = None
    threshold_days: int | None = None
    channels: list[str] | None = None
    reason: str = Field(min_length=5, max_length=500)


class GrantIn(Strict):
    email: str
    role: str
    countries: list[str] | None = None
    display_name: str | None = None
    reason: str | None = Field(default=None, max_length=500)


class RevokeIn(Strict):
    email: str
    role: str
    reason: str | None = Field(default=None, max_length=500)


class PolicyIn(Strict):
    doc: dict
    reason: str
    expected_version: int | None = None


class BuildIn(Strict):
    reseed: bool = False


# ------------------------------------------------------------------------------------------------ health / me
@router.get("/health")
def health() -> dict:
    s = get_settings()
    lb_ok, lb_err = True, None
    try:
        lakebase.query("SELECT 1 AS ok")
    except Exception as exc:  # noqa: BLE001
        lb_ok, lb_err = False, str(getattr(exc, "detail", exc))[:200]
    return {"status": "ok", "app": s.app_name, "version": s.version, "lakebase": {"ok": lb_ok, "error": lb_err},
            "warehouse": {"configured": bool(s.warehouse_id), "breaker_open": not warehouse.available(),
                          "last_error": warehouse.last_error() or None},
            "genie_space_configured": bool(s.genie_space_id), "build_job_configured": bool(s.build_job_id),
            "publish": publish.status(), "startup": STARTUP}


STARTUP: dict = {"state": "pending"}


@router.get("/me")
def me(ident: Identity = Depends(current)) -> dict:
    return {**ident.public(), "personas": [
        {"key": "CUSTOMER_SERVICE", "label": "Customer Service"}, {"key": "FINANCE", "label": "Finance"},
        {"key": "FINANCE_LEAD", "label": "Finance Lead"}, {"key": "SALES", "label": "Sales"},
        {"key": "COUNTRY_MANAGER:CA", "label": "Country Manager - Canada"},
        {"key": "COUNTRY_MANAGER:US", "label": "Country Manager - United States"},
        {"key": "COUNTRY_MANAGER:GB,DE", "label": "Country Manager - UK & Germany"}] if ident.is_admin else []}


# ------------------------------------------------------------------------------------------------ lines
@router.get("/lines")
def lines(ident: Identity = Depends(member)) -> dict:
    vs, meta = workflow.views(ident)
    return {**meta, "lines": vs, "count": len(vs)}


@router.get("/lines/{line_id}")
def line(line_id: str, ident: Identity = Depends(member)) -> dict:
    return workflow.detail(ident, line_id)


@router.post("/lines/{line_id}/comments")
def comment(line_id: str, body: CommentIn, ident: Identity = Depends(member)) -> dict:
    return workflow.add_comment(ident, line_id, body.body, body.parent_id)


@router.post("/lines/{line_id}/assign")
def assign_one(line_id: str, body: AssignIn, ident: Identity = Depends(member)) -> dict:
    return workflow.assign(ident, [line_id], body.owner, body.note)


@router.post("/lines/bulk-assign")
def bulk_assign(body: BulkAssignIn, ident: Identity = Depends(member)) -> dict:
    return workflow.assign(ident, body.line_ids, body.owner, body.note)


@router.post("/lines/{line_id}/status")
def set_status(line_id: str, body: StatusIn, ident: Identity = Depends(member)) -> dict:
    return workflow.set_status(ident, line_id, body.status, body.open_action, body.note, body.expected_version)


@router.post("/lines/{line_id}/resolve")
def resolve(line_id: str, body: ResolveIn, ident: Identity = Depends(member)) -> dict:
    return workflow.resolve(ident, line_id, body.resolution, body.reference, body.note, body.expected_version)


@router.post("/lines/{line_id}/flip")
def flip(line_id: str, body: FlipIn, ident: Identity = Depends(member)) -> dict:
    return workflow.flip_to_ltc(ident, line_id, body.agreement_id, body.flip_date, body.reference, body.note,
                                body.expected_version)


@router.post("/lines/{line_id}/manual-update")
def manual(line_id: str, body: ManualIn, ident: Identity = Depends(member)) -> dict:
    return workflow.manual_update(ident, line_id, body.field, body.new_value, body.reason, body.evidence,
                                  body.expected_version)


@router.post("/lines/{line_id}/approval-request")
def approval_request(line_id: str, body: ApprovalRequestIn, ident: Identity = Depends(member)) -> dict:
    return approvals.request(ident, line_id, body.request_type, body.reason, body.target, body.expected_version)


@router.get("/directory")
def directory(ident: Identity = Depends(member)) -> dict:
    vs, meta = workflow.views(ident)
    people: dict[str, dict] = {}
    for v in vs:
        for name, role in ((v["owner"], "Customer Service"), (v["sales_rep"], "Sales"), (v["country_manager"], "Country Manager")):
            if name and "@" not in name:
                people.setdefault(name, {"name": name, "role": role, "countries": set()})["countries"].add(v["country_code"])
    users: list[dict] = []
    try:
        for r in lakebase.query("SELECT email, role, countries FROM app_user_role ORDER BY email"):
            users.append({"name": r["email"], "role": identity.ROLE_LABEL.get(r["role"], r["role"]),
                          "countries": list(r["countries"] or [])})
    except Exception:  # noqa: BLE001
        pass
    out = [{**p, "countries": sorted(p["countries"])} for p in people.values()] + users
    return {**meta, "people": sorted(out, key=lambda p: (p["role"], p["name"]))}


@router.get("/history")
def history(ident: Identity = Depends(member), limit: int = 100) -> dict:
    vs, meta = workflow.views(ident)
    visible = {v["line_id"] for v in vs}
    rows = []
    try:
        rows = [{**h, "at": h["at"].isoformat()} for h in lakebase.query(
            "SELECT * FROM change_history ORDER BY at DESC, id DESC LIMIT %s", (min(max(limit, 1), 300),))
            if h["line_id"] is None or h["line_id"] in visible]
    except Exception as exc:  # noqa: BLE001
        meta["degraded_reason"] = f"history unavailable ({type(exc).__name__})"
    return {**meta, "events": rows}


# ------------------------------------------------------------------------------------------------ dashboards
@router.get("/dashboard")
def dashboard(ident: Identity = Depends(member)) -> dict:
    return insights.dashboard(ident)


@router.get("/countries")
def countries(ident: Identity = Depends(member)) -> dict:
    return insights.countries(ident)


# ------------------------------------------------------------------------------------------------ priority
@router.get("/priority/review")
def priority_review(ident: Identity = Depends(member)) -> dict:
    return priority.review_queue(ident)


@router.post("/priority/{line_id}/decision")
def priority_decision(line_id: str, body: PriorityIn, ident: Identity = Depends(member)) -> dict:
    return priority.decide(ident, line_id, body.decision, body.priority, body.reason)


@router.post("/priority/bulk-confirm")
def priority_bulk(body: BulkConfirmIn, ident: Identity = Depends(member)) -> dict:
    return priority.bulk_confirm(ident, body.line_ids)


@router.post("/priority/recompute")
def priority_recompute(ident: Identity = Depends(member)) -> dict:
    ident.require("priority.recompute")
    return priority.recompute(ident.actor)


# ------------------------------------------------------------------------------------------------ approvals
@router.get("/approvals")
def approvals_list(status: str | None = None, ident: Identity = Depends(member)) -> dict:
    return approvals.listing(ident, status if status in ("PENDING", "APPROVED", "REJECTED", "CANCELLED") else None)


@router.post("/approvals/{request_id}/decision")
def approvals_decide(request_id: int, body: DecisionIn, ident: Identity = Depends(member)) -> dict:
    return approvals.decide(ident, request_id, body.decision, body.note, body.expected_version)


@router.post("/approvals/{request_id}/cancel")
def approvals_cancel(request_id: int, body: CancelIn, ident: Identity = Depends(member)) -> dict:
    return approvals.cancel(ident, request_id, body.note)


# ------------------------------------------------------------------------------------------------ notifications
@router.get("/notifications")
def notifications_list(ident: Identity = Depends(member)) -> dict:
    try:
        return {"source": "lakebase", "as_of": None, "degraded_reason": None, **notifications.listing(ident)}
    except Exception as exc:  # noqa: BLE001
        return {"source": "synthetic", "as_of": None, "degraded_reason": f"outbox unavailable ({type(exc).__name__})",
                "messages": [], "rules": [], "adapters": {"teams": notifications.teams_configured(),
                                                          "smtp": notifications.smtp_configured()}}


@router.post("/notifications/sweep")
def notifications_sweep(ident: Identity = Depends(member)) -> dict:
    ident.require("notify.sweep")
    return notifications.sweep()


@router.post("/notifications/rules/{rule_id}")
def notifications_rule(rule_id: str, body: RuleIn, ident: Identity = Depends(member)) -> dict:
    return notifications.update_rule(ident, rule_id, body.active, body.threshold_days, body.channels, body.reason)


# ------------------------------------------------------------------------------------------------ genie
@router.get("/genie/space")
def genie_space(ident: Identity = Depends(member)) -> dict:
    return {"source": "lakebase", **genie.space_info(), "scope": ident.countries}


@router.post("/genie/ask")
def genie_ask(body: AskIn, ident: Identity = Depends(member)) -> dict:
    return genie.ask(ident, body.question, body.conversation_id)


@router.get("/genie/turns/{turn_id}")
def genie_turn(turn_id: int, ident: Identity = Depends(member)) -> dict:
    return genie.poll(ident, turn_id)


@router.get("/genie/turns")
def genie_turns(ident: Identity = Depends(member)) -> dict:
    try:
        return {"source": "lakebase", "turns": genie.history(ident)}
    except Exception as exc:  # noqa: BLE001
        return {"source": "synthetic", "turns": [], "degraded_reason": f"history unavailable ({type(exc).__name__})"}


# ------------------------------------------------------------------------------------------------ platform / data model
@router.get("/data-model")
def data_model_ep(ident: Identity = Depends(member), fresh: bool = False) -> dict:
    return data_model.payload(fresh=fresh)


@router.get("/platform/resources")
def platform_resources(ident: Identity = Depends(current)) -> dict:
    src = "lakebase" if lakebase.available() else ("warehouse" if warehouse.available() else "synthetic")
    return {"source": src, **platform_info.resources()}


# ------------------------------------------------------------------------------------------------ admin
def _admin(ident: Identity) -> Identity:
    if not ident.can("admin"):
        raise Forbidden("admins only", code="admin_only")
    return ident


@router.get("/admin/users")
def admin_users(ident: Identity = Depends(member)) -> dict:
    _admin(ident)
    return {"source": "lakebase", **admin.listing()}


@router.post("/admin/grants")
def admin_grant(body: GrantIn, ident: Identity = Depends(member)) -> dict:
    return admin.grant(_admin(ident), body.email, body.role, body.countries, body.reason, body.display_name)


@router.post("/admin/revoke")
def admin_revoke(body: RevokeIn, ident: Identity = Depends(member)) -> dict:
    return admin.revoke(_admin(ident), body.email, body.role, body.reason)


@router.get("/admin/policy")
def admin_policy(ident: Identity = Depends(member)) -> dict:
    ver, pol = store.active_policy(fresh=True)
    try:
        versions = priority.policy_versions()
        src = "lakebase"
    except Exception:  # noqa: BLE001
        versions, src = [], "synthetic"
    return {"source": src, "active_version": ver, "policy": pol, "versions": versions, "can_edit": ident.can("admin")}


@router.post("/admin/policy")
def admin_policy_update(body: PolicyIn, ident: Identity = Depends(member)) -> dict:
    return priority.update_policy(_admin(ident), body.doc, body.reason, body.expected_version)


@router.post("/admin/refresh-cache")
def admin_refresh(ident: Identity = Depends(member)) -> dict:
    _admin(ident)
    res = reader.refresh_serving_cache()
    from . import seed

    seeded = seed.seed_if_empty()
    data_model.payload(fresh=True)
    publish.schedule()
    return {"refreshed": res, "seed": seeded}


@router.post("/admin/publish")
def admin_publish(ident: Identity = Depends(member)) -> dict:
    _admin(ident)
    return publish.publish_now()


@router.post("/admin/build")
def admin_build(body: BuildIn, ident: Identity = Depends(member)) -> dict:
    _admin(ident)
    return platform_info.run_build(body.reseed)


@router.get("/admin/build/{run_id}")
def admin_build_status(run_id: int, ident: Identity = Depends(member)) -> dict:
    _admin(ident)
    return platform_info.run_status(run_id)


@router.get("/admin/status")
def admin_status(ident: Identity = Depends(member)) -> dict:
    _admin(ident)
    try:
        counts = reader.serving_cache_counts()
    except Exception:  # noqa: BLE001
        counts = {}
    return {"source": "lakebase" if counts else "synthetic", "serving_cache": counts, "publish": publish.status(),
            "build_runs": platform_info.recent_runs(), "startup": STARTUP,
            "adapters": {"teams": notifications.teams_configured(), "smtp": notifications.smtp_configured()}}
