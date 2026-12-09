"""App-state helpers on Lakebase: active policy, the workflow overlays, and the change-history writer."""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any

from . import lakebase
from .rules import DEFAULT_POLICY, merged_policy

log = logging.getLogger("uc10.store")

_policy_cache: tuple[float, int, dict] | None = None
_lock = threading.Lock()


def active_policy(fresh: bool = False) -> tuple[int, dict]:
    """(version, merged policy). Version 0 = built-in default (Lakebase unavailable or not seeded yet)."""
    global _policy_cache
    with _lock:
        if not fresh and _policy_cache and time.time() - _policy_cache[0] < 10:
            return _policy_cache[1], _policy_cache[2]
    try:
        rows = lakebase.query("SELECT version, doc FROM policy_version WHERE active LIMIT 1")
        ver, doc = (rows[0]["version"], merged_policy(rows[0]["doc"])) if rows else (0, merged_policy(DEFAULT_POLICY))
    except Exception:  # noqa: BLE001
        ver, doc = 0, merged_policy(DEFAULT_POLICY)
    with _lock:
        _policy_cache = (time.time(), ver, doc)
    return ver, doc


def invalidate_policy() -> None:
    global _policy_cache
    with _lock:
        _policy_cache = None


_ov_cache: tuple[float, dict] | None = None
OVERLAY_TTL_S = 3.0


def invalidate_overlays() -> None:
    global _ov_cache
    with _lock:
        _ov_cache = None


def overlays() -> dict[str, Any]:
    """Everything the line view needs from Lakebase (5 queries, cached 3 s; writes invalidate). On failure: empty
    overlays + ok=False."""
    global _ov_cache
    with _lock:
        if _ov_cache and time.time() - _ov_cache[0] < OVERLAY_TTL_S:
            return _ov_cache[1]
    res = _load_overlays()
    if res["ok"]:
        with _lock:
            _ov_cache = (time.time(), res)
    return res


def _load_overlays() -> dict[str, Any]:
    try:
        with lakebase.connection() as conn:
            states = {r["line_id"]: r for r in conn.execute("SELECT * FROM line_state").fetchall()}
            recs = {r["line_id"]: r for r in conn.execute("SELECT * FROM priority_recommendation").fetchall()}
            decisions = {r["line_id"]: r for r in conn.execute(
                "SELECT DISTINCT ON (line_id) * FROM priority_decision ORDER BY line_id, decided_at DESC, id DESC").fetchall()}
            comments = {r["line_id"]: r for r in conn.execute(
                "SELECT line_id, count(*) AS n, max(created_at) AS last_at FROM line_comment GROUP BY line_id").fetchall()}
            pending = {r["line_id"]: r for r in conn.execute(
                "SELECT * FROM approval_request WHERE status = 'PENDING'").fetchall()}
        return {"ok": True, "states": states, "recs": recs, "decisions": decisions, "comments": comments,
                "pending": pending, "error": None}
    except Exception as exc:  # noqa: BLE001 - reads never fail
        log.warning("overlay read failed: %s", exc)
        return {"ok": False, "states": {}, "recs": {}, "decisions": {}, "comments": {}, "pending": {},
                "error": f"{type(exc).__name__}: {str(exc)[:160]}"}


def history(conn, actor: str, actor_role: str, entity_type: str, entity_id: str, action: str, *,
            line_id: str | None = None, field: str | None = None, old: Any = None, new: Any = None,
            reason: str | None = None) -> None:
    def s(v: Any) -> str | None:
        if v is None:
            return None
        return v if isinstance(v, str) else json.dumps(v, default=str)

    conn.execute(
        "INSERT INTO change_history (actor, actor_role, entity_type, entity_id, line_id, action, field, old_value,"
        " new_value, reason) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (actor, actor_role, entity_type, str(entity_id), line_id, action, field, s(old), s(new), reason))
