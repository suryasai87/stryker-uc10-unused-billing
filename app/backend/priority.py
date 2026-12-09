"""Priority recommendations (rule engine in rules.score_line) + Finance Lead review, and the governed policy editor."""
from __future__ import annotations

import json

from . import lakebase, publish, store, workflow
from .errors import BadRequest, Conflict, NotFound
from .identity import Identity
from .rules import merged_policy, score_line, validate_policy


def _system() -> Identity:
    return Identity(email="priority-engine", roles={"ADMIN"}, is_admin=True)


def recompute(actor: str = "priority-engine") -> dict:
    """Score every open line with the active policy and upsert its recommendation (explanation included)."""
    ver, policy = store.active_policy(fresh=True)
    lines, _ = workflow.views(_system())
    n = 0
    changed = 0
    with lakebase.transaction() as conn:
        open_ids = []
        for v in lines:
            if not v["is_open"]:
                continue
            open_ids.append(v["line_id"])
            s = score_line(v, policy)
            row = conn.execute(
                "INSERT INTO priority_recommendation (line_id, policy_version, score, priority, factors, computed_at) "
                "VALUES (%s,%s,%s,%s,%s::jsonb, now()) ON CONFLICT (line_id) DO UPDATE SET policy_version = EXCLUDED.policy_version,"
                " score = EXCLUDED.score, priority = EXCLUDED.priority, factors = EXCLUDED.factors,"
                " computed_at = CASE WHEN priority_recommendation.priority IS DISTINCT FROM EXCLUDED.priority"
                " OR priority_recommendation.score IS DISTINCT FROM EXCLUDED.score THEN now() ELSE priority_recommendation.computed_at END"
                " RETURNING (xmax = 0) AS inserted",
                (v["line_id"], ver, s["score"], s["priority"], json.dumps(s["factors"]))).fetchone()
            n += 1
            changed += 1 if row and row["inserted"] else 0
        if open_ids:
            conn.execute("DELETE FROM priority_recommendation WHERE NOT (line_id = ANY(%s))", (open_ids,))
    return {"scored": n, "new": changed, "policy_version": ver, "by": actor}


def review_queue(ident: Identity) -> dict:
    lines, meta = workflow.views(ident)
    open_ = [v for v in lines if v["is_open"] and v.get("priority")]
    pending = [v for v in open_ if v["priority"]["review"] == "PENDING_REVIEW"]
    drift = [v for v in open_ if v["priority"]["drift"]]
    ver, policy = store.active_policy()
    dist = {p: {"recommended": 0, "effective": 0} for p in ("P1", "P2", "P3", "P4")}
    for v in open_:
        dist[v["priority"]["recommended"]]["recommended"] += 1
        dist[v["priority"]["effective"]]["effective"] += 1
    return {**meta, "lines": open_, "pending": len(pending), "drift": len(drift), "distribution": dist,
            "policy_version": ver, "policy": policy, "can_decide": ident.can("priority.decide")}


def decide(ident: Identity, line_id: str, decision: str, priority: str | None, reason: str | None) -> dict:
    ident.require("priority.decide")
    if decision not in ("CONFIRM", "OVERRIDE"):
        raise BadRequest("decision must be CONFIRM or OVERRIDE")
    v = workflow.require_open_visible(ident, line_id)
    p = v["priority"]
    final = p["recommended"] if decision == "CONFIRM" else (priority or "")
    if final not in ("P1", "P2", "P3", "P4"):
        raise BadRequest("priority must be P1..P4")
    if decision == "OVERRIDE":
        reason = workflow._need_reason(reason, "override reason", 10)
        if final == p["recommended"]:
            raise BadRequest("an override must change the priority - use Confirm instead")
    ver, _ = store.active_policy()
    with lakebase.transaction() as conn:
        workflow.lock_line(conn, line_id, None)
        row = conn.execute(
            "INSERT INTO priority_decision (line_id, recommended_priority, recommended_score, decision, final_priority,"
            " reason, policy_version, decided_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id, decided_at",
            (line_id, p["recommended"], p["score"], "CONFIRMED" if decision == "CONFIRM" else "OVERRIDDEN", final,
             reason, ver, ident.actor)).fetchone()
        store.history(conn, ident.actor, ident.primary_role, "priority", line_id,
                      "priority_confirmed" if decision == "CONFIRM" else "priority_overridden", line_id=line_id,
                      field="priority", old=p["confirmed"] or f"recommended {p['recommended']}", new=final,
                      reason=reason or f"score {p['score']}: {p['explanation']}")
        workflow.update_line(conn, line_id, ident.actor)
    publish.schedule()
    return {"id": row["id"], "line_id": line_id, "final_priority": final, "decision": decision}


def bulk_confirm(ident: Identity, line_ids: list[str]) -> dict:
    ident.require("priority.decide")
    if not line_ids or len(line_ids) > 100:
        raise BadRequest("select 1-100 lines")
    done = [decide(ident, lid, "CONFIRM", None, None)["line_id"] for lid in line_ids]
    return {"confirmed": done}


# ------------------------------------------------------------------------------------------------ governed policy
def policy_versions() -> list[dict]:
    return [{**r, "created_at": r["created_at"].isoformat()} for r in
            lakebase.query("SELECT version, doc, active, reason, created_by, created_at FROM policy_version ORDER BY version DESC")]


def update_policy(ident: Identity, doc: dict, reason: str | None, expected_version: int | None) -> dict:
    ident.require("admin")
    reason = workflow._need_reason(reason, "reason for the policy change", 10)
    errs = validate_policy(doc)
    if errs:
        raise BadRequest("; ".join(errs), code="invalid_policy")
    merged = merged_policy(doc)
    with lakebase.transaction() as conn:
        cur = conn.execute("SELECT version, doc FROM policy_version WHERE active FOR UPDATE").fetchone()
        if cur and expected_version is not None and int(expected_version) != int(cur["version"]):
            raise Conflict(f"policy changed (now v{cur['version']}) - reload", code="stale_version")
        new_ver = int(conn.execute("SELECT coalesce(max(version), 0) + 1 AS v FROM policy_version").fetchone()["v"])
        conn.execute("UPDATE policy_version SET active = false WHERE active")
        conn.execute("INSERT INTO policy_version (version, doc, active, reason, created_by) VALUES (%s,%s::jsonb,true,%s,%s)",
                     (new_ver, json.dumps(merged), reason, ident.actor))
        store.history(conn, ident.actor, ident.primary_role, "policy", str(new_ver), "policy_update",
                      old=cur["doc"] if cur else None, new=merged, reason=reason)
    store.invalidate_policy()
    res = recompute(ident.actor)
    publish.schedule()
    return {"version": new_ver, "recomputed": res}


def policy_get(version: int) -> dict:
    rows = lakebase.query("SELECT * FROM policy_version WHERE version = %s", (version,))
    if not rows:
        raise NotFound(f"policy v{version} not found")
    return rows[0]
