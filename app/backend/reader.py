"""THE read choke point: every analytical dataset the UI shows comes through `dataset(name)`.

Order: Lakebase serving cache (srv_*) -> SQL warehouse (UC table) -> the labelled synthetic snapshot shipped with the
app. A read therefore never fails; the caller gets `source` ("lakebase" | "warehouse" | "synthetic") and, when
degraded, the reason - the UI shows it as the source pill on every page.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import lakebase, warehouse
from .config import get_settings
from .pg_model import SRV_SOURCES

log = logging.getLogger("uc10.reader")

DATASETS = {name.removeprefix("srv_"): (name, uc, pk) for name, (uc, pk) in SRV_SOURCES.items()}
SNAPSHOT_FILE = Path(__file__).resolve().parent / "snapshot" / "snapshot.json"

_mem: dict[str, tuple[float, "Result"]] = {}
_mem_lock = threading.Lock()
MEM_TTL_S = 20.0


@dataclass
class Result:
    rows: list[dict]
    source: str
    as_of: str | None = None
    degraded_reason: str | None = None
    notes: list[str] = field(default_factory=list)

    def meta(self) -> dict:
        return {"source": self.source, "as_of": self.as_of, "degraded_reason": self.degraded_reason}


_snapshot: dict | None = None


def _load_snapshot() -> dict:
    global _snapshot
    if _snapshot is None:
        try:
            _snapshot = json.loads(SNAPSHOT_FILE.read_text())
        except (OSError, ValueError):
            _snapshot = {"datasets": {}, "as_of": None}
    return _snapshot


def _from_lakebase(name: str) -> Result | None:
    table, _, _ = DATASETS[name]
    rows = lakebase.query(f"SELECT row, refreshed_at FROM {table}")
    if not rows:
        return None
    as_of = max(r["refreshed_at"] for r in rows).isoformat()
    return Result([r["row"] for r in rows], "lakebase", as_of)


def _from_warehouse(name: str) -> Result:
    _, uc, _ = DATASETS[name]
    _, rows = warehouse.run(f"SELECT * FROM {get_settings().table(uc)}")
    return Result(rows, "warehouse", time.strftime("%Y-%m-%dT%H:%M:%S"))


def dataset(name: str, fresh: bool = False) -> Result:
    if name not in DATASETS:
        raise KeyError(name)
    now = time.time()
    if not fresh:
        with _mem_lock:
            hit = _mem.get(name)
            if hit and now - hit[0] < MEM_TTL_S:
                return hit[1]
    reasons: list[str] = []
    res: Result | None = None
    try:
        res = _from_lakebase(name)
        if res is None:
            reasons.append("Lakebase serving cache is empty")
    except Exception as exc:  # noqa: BLE001 - the choke point never raises
        reasons.append(f"Lakebase: {type(exc).__name__}: {str(exc)[:160]}")
    if res is None:
        try:
            res = _from_warehouse(name)
            res.degraded_reason = "; ".join(reasons) or None
        except Exception as exc:  # noqa: BLE001
            reasons.append(f"warehouse: {type(exc).__name__}: {str(exc)[:160]}")
    if res is None:
        snap = _load_snapshot()
        res = Result(list(snap.get("datasets", {}).get(name, [])), "synthetic", snap.get("as_of"),
                     "; ".join(reasons) + " - showing the labelled synthetic snapshot shipped with the app")
    with _mem_lock:
        _mem[name] = (now, res)
    return res


def invalidate() -> None:
    with _mem_lock:
        _mem.clear()


def combine_sources(*results: Result) -> dict:
    """Worst source wins (synthetic < warehouse < lakebase) so the pill never overstates freshness."""
    rank = {"lakebase": 0, "warehouse": 1, "synthetic": 2}
    worst = max(results, key=lambda r: rank.get(r.source, 2))
    reasons = [r.degraded_reason for r in results if r.degraded_reason]
    return {"source": worst.source, "as_of": worst.as_of, "degraded_reason": "; ".join(dict.fromkeys(reasons)) or None}


def refresh_serving_cache() -> dict:
    """Copy every UC dataset (<= 100 rows each) into its Lakebase srv_* table in one transaction per table."""
    out: dict[str, int] = {}
    for name, (table, uc, pk) in DATASETS.items():
        _, rows = warehouse.run(f"SELECT * FROM {get_settings().table(uc)}")
        with lakebase.transaction() as conn:
            conn.execute(f"DELETE FROM {table}")
            with conn.cursor() as cur:
                cur.executemany(f"INSERT INTO {table} (pk, row, refreshed_at) VALUES (%s, %s::jsonb, now())",
                                [(str(r[pk]), json.dumps(r, default=str)) for r in rows])
        out[table] = len(rows)
    invalidate()
    log.info("serving cache refreshed: %s", out)
    return out


def serving_cache_counts() -> dict[str, int]:
    out = {}
    for name, (table, _, _) in DATASETS.items():
        out[table] = int(lakebase.query(f"SELECT count(*) AS n FROM {table}")[0]["n"])
    return out
