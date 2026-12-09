"""Lakebase (Postgres) access: one psycopg 3 pool on the shared stryker-demo production branch.

* Host: resolved at runtime from the endpoint (GET /api/2.0/postgres/<endpoint> -> status.hosts.host); PGHOST (set by
  the app's postgres resource) is the fallback.
* Password: a short-lived OAuth credential (POST /api/2.0/postgres/credentials) minted per physical connection from a
  cache refreshed 5 minutes before expiry; pool max_lifetime 3000 s keeps every connection under the 1 h token TTL.
* User: PGUSER -> DATABRICKS_CLIENT_ID (the app SP on Apps) -> the CLI user locally.
* search_path = <app schema>, public. check=ConnectionPool.check_connection survives scale-to-zero.
* A small breaker: after a failed connect the store is reported down for 20 s, so reads fall back fast.
"""
from __future__ import annotations

import logging
import os
import shutil
import socket
import subprocess
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from .config import get_settings, workspace_client
from .errors import StoreUnavailable

log = logging.getLogger("uc10.lakebase")

_lock = threading.RLock()
_pool: ConnectionPool | None = None
_host: str | None = None
_hostaddr: str | None = None
_token: str | None = None
_token_exp = 0.0
_down_until = 0.0
_last_error = ""


def _resolve_host() -> str:
    global _host, _hostaddr
    if _host:
        return _host
    s = get_settings()
    try:
        res = workspace_client().api_client.do("GET", f"/api/2.0/postgres/{s.lakebase_endpoint}")
        _host = res["status"]["hosts"]["host"]
    except Exception:
        if os.environ.get("PGHOST"):
            _host = os.environ["PGHOST"]
        else:
            raise
    _hostaddr = _mac_hostaddr(_host)
    return _host


def _mac_hostaddr(host: str) -> str | None:
    """macOS resolvers can fail on Lakebase's long host names: pin hostaddr from dig (TLS still uses host for SNI)."""
    if get_settings().on_apps:
        return None
    try:
        socket.getaddrinfo(host, 5432)
        return None
    except OSError:
        pass
    dig = shutil.which("dig")
    if not dig:
        return None
    try:
        out = subprocess.run([dig, "+short", host], capture_output=True, text=True, timeout=5).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return None
    return next((x for x in out if x.count(".") == 3 and all(p.isdigit() for p in x.split("."))), None)


def _credential() -> str:
    global _token, _token_exp
    with _lock:
        if _token is None or time.time() > _token_exp - 300:
            res = workspace_client().api_client.do(
                "POST", "/api/2.0/postgres/credentials", body={"endpoint": get_settings().lakebase_endpoint})
            if not isinstance(res, dict) or not res.get("token"):
                raise StoreUnavailable("Lakebase did not return a database credential")
            _token = str(res["token"])
            exp = res.get("expiration_time")
            try:
                _token_exp = datetime.fromisoformat(str(exp).replace("Z", "+00:00")).timestamp()
            except (TypeError, ValueError):
                _token_exp = time.time() + 3300
        return _token


def pg_user() -> str:
    for var in ("PGUSER", "DATABRICKS_CLIENT_ID"):
        if os.environ.get(var):
            return os.environ[var]
    return workspace_client().current_user.me().user_name or ""


def _pool_obj() -> ConnectionPool:
    global _pool
    with _lock:
        if _pool is None:
            s = get_settings()
            parts: dict[str, Any] = {
                "host": _resolve_host(), "port": "5432", "dbname": s.lakebase_database, "user": pg_user(),
                "sslmode": "require", "connect_timeout": "8", "application_name": s.app_name[:60],
                "options": f"-c search_path={s.pg_schema},public",
            }
            if _hostaddr:
                parts["hostaddr"] = _hostaddr

            class _TokenConnection(psycopg.Connection):  # type: ignore[type-arg]
                @classmethod
                def connect(cls, conninfo: str = "", **kwargs: Any):  # type: ignore[override]
                    kwargs["password"] = _credential()
                    return super().connect(conninfo, **kwargs)

            _pool = ConnectionPool(psycopg.conninfo.make_conninfo(**parts), connection_class=_TokenConnection,
                                   kwargs={"autocommit": True, "row_factory": dict_row}, min_size=1, max_size=6,
                                   max_lifetime=3000, max_idle=300, timeout=10.0,
                                   check=ConnectionPool.check_connection, name="uc10", open=True, reconnect_timeout=60)
        return _pool


def available() -> bool:
    return time.time() >= _down_until


def last_error() -> str:
    return _last_error


def _trip(exc: Exception) -> None:
    global _down_until, _last_error
    _down_until = time.time() + 20
    _last_error = f"{type(exc).__name__}: {str(exc)[:200]}"
    log.warning("Lakebase unavailable: %s", _last_error)


@contextmanager
def connection() -> Iterator[psycopg.Connection]:
    if not available():
        raise StoreUnavailable(f"Lakebase is unavailable ({_last_error})")
    try:
        pool = _pool_obj()
    except Exception as exc:  # noqa: BLE001
        _trip(exc)
        raise StoreUnavailable(f"Lakebase is unavailable ({type(exc).__name__})") from exc
    try:
        with pool.connection(timeout=10.0) as conn:
            yield conn
    except (psycopg.OperationalError, PoolTimeout) as exc:
        _trip(exc)
        raise StoreUnavailable(f"Lakebase connection failed ({type(exc).__name__})") from exc


@contextmanager
def transaction() -> Iterator[psycopg.Connection]:
    """One explicit transaction (commit on success, rollback on any error)."""
    with connection() as conn:
        with conn.transaction():
            yield conn


def query(sql: str, params: Any = None) -> list[dict]:
    with connection() as conn:
        cur = conn.execute(sql, params)
        return list(cur.fetchall()) if cur.description else []


def execute(sql: str, params: Any = None) -> int:
    with connection() as conn:
        return conn.execute(sql, params).rowcount


def close() -> None:
    global _pool
    with _lock:
        pool, _pool = _pool, None
    if pool is not None:
        try:
            pool.close(timeout=2)
        except Exception:  # noqa: BLE001
            pass


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
