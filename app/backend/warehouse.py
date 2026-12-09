"""SQL warehouse access (Statement Execution API as the app SP): typed rows, a breaker and a short TTL cache."""
from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime
from typing import Any

from .config import get_settings, workspace_client
from .errors import StoreUnavailable

log = logging.getLogger("uc10.warehouse")

_down_until = 0.0
_last_error = ""
_cache: dict[str, tuple[float, list[dict]]] = {}
_cache_lock = threading.Lock()


def available() -> bool:
    return time.time() >= _down_until and bool(get_settings().warehouse_id)


def last_error() -> str:
    return _last_error


def _convert(v: str | None, type_name: str) -> Any:
    if v is None:
        return None
    t = (type_name or "").upper()
    try:
        if t in ("INT", "BIGINT", "SHORT", "LONG", "BYTE", "INTEGER", "SMALLINT", "TINYINT"):
            return int(v)
        if t in ("DOUBLE", "FLOAT", "DECIMAL"):
            return float(v)
        if t == "BOOLEAN":
            return v.lower() == "true"
        if t == "DATE":
            return date.fromisoformat(v[:10]).isoformat()
        if t == "TIMESTAMP" or t == "TIMESTAMP_NTZ":
            return datetime.fromisoformat(v.replace("Z", "+00:00").replace(" ", "T")).isoformat()
    except (ValueError, TypeError):
        return v
    return v


def run(statement: str, timeout_s: float = 45.0, row_limit: int | None = None) -> tuple[list[str], list[dict]]:
    """Execute one statement; returns (column names, rows as dicts). Raises StoreUnavailable on any failure."""
    global _down_until, _last_error
    s = get_settings()
    if not s.warehouse_id:
        raise StoreUnavailable("no SQL warehouse configured", code="not_configured")
    if time.time() < _down_until:
        raise StoreUnavailable(f"SQL warehouse unavailable ({_last_error})")
    from databricks.sdk.service.sql import Disposition, Format, StatementState

    try:
        w = workspace_client()
        kw: dict[str, Any] = {"warehouse_id": s.warehouse_id, "statement": statement, "wait_timeout": "30s",
                              "disposition": Disposition.INLINE, "format": Format.JSON_ARRAY}
        if row_limit:
            kw["row_limit"] = row_limit
        r = w.statement_execution.execute_statement(**kw)
        deadline = time.time() + timeout_s
        while r.status.state in (StatementState.PENDING, StatementState.RUNNING):
            if time.time() > deadline:
                try:
                    w.statement_execution.cancel_execution(r.statement_id)
                except Exception:  # noqa: BLE001
                    pass
                raise StoreUnavailable("SQL warehouse statement timed out", code="timeout")
            time.sleep(1.0)
            r = w.statement_execution.get_statement(r.statement_id)
        if r.status.state != StatementState.SUCCEEDED:
            msg = r.status.error.message if r.status.error else str(r.status.state)
            raise StoreUnavailable(f"statement failed: {msg[:400]}", code="sql_error")
        cols = [(c.name, c.type_name.value if c.type_name else "STRING") for c in (r.manifest.schema.columns or [])]
        data = (r.result.data_array or []) if r.result else []
        rows = [{n: _convert(v, t) for (n, t), v in zip(cols, row)} for row in data]
        return [n for n, _ in cols], rows
    except StoreUnavailable as exc:
        if exc.code not in ("sql_error",):
            _down_until, _last_error = time.time() + 15, exc.detail
        raise
    except Exception as exc:  # noqa: BLE001
        _down_until, _last_error = time.time() + 15, f"{type(exc).__name__}: {str(exc)[:200]}"
        log.warning("warehouse error: %s", _last_error)
        raise StoreUnavailable(f"SQL warehouse unavailable ({type(exc).__name__})") from exc


def cached(statement: str, ttl_s: float = 300.0) -> list[dict]:
    now = time.time()
    with _cache_lock:
        hit = _cache.get(statement)
        if hit and now - hit[0] < ttl_s:
            return hit[1]
    _, rows = run(statement)
    with _cache_lock:
        _cache[statement] = (now, rows)
    return rows


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()
