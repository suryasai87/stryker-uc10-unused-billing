"""Publish the live workflow state (Lakebase) to UC gold_line_workflow_status so Genie answers current-status questions.

Debounced: a workflow write calls schedule(); a background thread publishes once 8 s after the last change. The
statement is one INSERT OVERWRITE of <= 100 rows through the warehouse (the app SP holds MODIFY on that table only).
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone

from . import warehouse
from .config import get_settings
from .uc_model import lit

log = logging.getLogger("uc10.publish")

_state = {"dirty": False, "last_change": 0.0, "last_publish": None, "last_error": None, "rows": None, "running": False}
_lock = threading.Lock()
DEBOUNCE_S = 8.0


def _v(x) -> str:
    if x is None:
        return "NULL"
    if isinstance(x, bool):
        return "TRUE" if x else "FALSE"
    if isinstance(x, (int, float)):
        return repr(x)
    return lit(x)


def publish_now() -> dict:
    from .identity import Identity
    from .workflow import views

    lines, meta = views(Identity(email="uc-publisher", roles={"ADMIN"}, is_admin=True))
    if meta.get("workflow_state") != "lakebase":
        raise RuntimeError("workflow state unavailable - not publishing build-time status over the live table")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    rows = []
    for v in lines:
        p, s = v.get("priority") or {}, v.get("sla") or {}
        last = v.get("updated_at") or v.get("flagged_date")
        rows.append("(" + ", ".join([
            _v(v["line_id"]), _v(v["country_code"]), f"CAST({_v(v['customer_number'])} AS BIGINT)", _v(v["status"]),
            _v(v["is_open"]), _v(v["owner"]), _v(v["open_action"]), _v(p.get("recommended")),
            f"CAST({_v(p.get('score'))} AS INT)", _v(p.get("confirmed")), _v(p.get("review")),
            f"CAST({_v(s.get('due_date'))} AS DATE)", f"CAST({_v(s.get('breached'))} AS BOOLEAN)",
            f"CAST({_v(v['used_qty'])} AS INT)", f"CAST({_v(float(v['open_exposure_usd']))} AS DOUBLE)",
            f"CAST({_v(str(last)[:19].replace('T', ' ') if last else None)} AS TIMESTAMP)", f"TIMESTAMP'{now}'"]) + ")")
    if not rows:
        return {"rows": 0}
    table = get_settings().table("gold_line_workflow_status")
    warehouse.run(f"INSERT OVERWRITE {table} VALUES\n" + ",\n".join(rows), timeout_s=120)
    with _lock:
        _state.update(last_publish=datetime.now(timezone.utc).isoformat(), last_error=None, rows=len(rows))
    log.info("published %d workflow rows to %s", len(rows), table)
    return {"rows": len(rows), "table": table}


def _worker() -> None:
    while True:
        time.sleep(1.0)
        with _lock:
            due = _state["dirty"] and time.time() - _state["last_change"] >= DEBOUNCE_S
            if due:
                _state["dirty"] = False
        if due:
            try:
                publish_now()
            except Exception as exc:  # noqa: BLE001 - analytics lag, never a user-facing failure
                with _lock:
                    _state["last_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
                log.warning("publish failed: %s", exc)


def schedule() -> None:
    with _lock:
        _state["dirty"] = True
        _state["last_change"] = time.time()
        if not _state["running"]:
            _state["running"] = True
            threading.Thread(target=_worker, name="uc10-publish", daemon=True).start()


def status() -> dict:
    with _lock:
        return {k: v for k, v in _state.items() if k != "running"}
