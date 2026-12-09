"""Build the Use-Case-10 medallion in Unity Catalog: bronze (synthetic sources) -> silver (conformed) -> gold.

One list of SQL statements, two runners:
  * WarehouseRunner - the SQL Statement Execution API on a SQL warehouse (local bootstrap: scripts/bootstrap_uc.py)
  * SparkRunner     - spark.sql inside the serverless job `stryker-uc10-unused-billing-build` (pipeline/job_build.py)

Bronze is rebuilt from pipeline/generate.py (deterministic, seed 1010) only when --reseed is given or a bronze table is
missing, so a rebuild never silently changes the sources. Silver and gold are always rebuilt. The app-owned
gold_line_workflow_status table is created once and only gets rows for lines it does not have yet.
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import date, datetime
from typing import Callable, Iterable

# the UC model lives inside the app (Databricks Apps ship only the app folder); the build imports the same file
_HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
for _p in (os.environ.get("UC10_ROOT", ""), os.path.join(_HERE, ".."), _HERE):
    if _p and os.path.isdir(os.path.join(_p, "app", "backend")):
        sys.path.insert(0, os.path.join(_p, "app", "backend"))
        sys.path.insert(0, os.path.join(_p, "pipeline"))
        break

from generate import generate
from uc_model import BRONZE, GOLD, SILVER, Table, lit

SCHEMA_COMMENT = ("Stryker Use-Case-10 - Unused Billing & LTC Flip Tracking: bronze sources (Customer Master, flagging "
                  "workbooks, Sales Order History, LTC agreements, Power Apps comments, JDE F4101/F4211/F41021/F03B11), "
                  "silver conformed tables and gold facts behind the stryker-uc10-unused-billing app and Genie space. "
                  "100% synthetic, fictional data.")


def sql_value(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, datetime):
        return f"TIMESTAMP'{v:%Y-%m-%d %H:%M:%S}'"
    if isinstance(v, date):
        return f"DATE'{v:%Y-%m-%d}'"
    return lit(v)


def insert_values(fq: str, table: Table, rows: list[dict], chunk: int = 50) -> list[str]:
    cols = [c[0] for c in table.columns]
    out = []
    for i in range(0, len(rows), chunk):
        values = ",\n".join("(" + ", ".join(_typed(sql_value(r.get(c)), t) for c, (_, t, _) in zip(cols, table.columns)) + ")"
                            for r in rows[i:i + chunk])
        out.append(f"INSERT INTO {fq} ({', '.join(f'`{c}`' for c in cols)}) VALUES\n{values}")
    return out


def _typed(v: str, t: str) -> str:
    # NULLs and numeric literals need a cast so the VALUES list unifies with the column type
    if v == "NULL" or t in ("INT", "BIGINT", "DOUBLE"):
        return f"CAST({v} AS {t})"
    return v


def bronze_statements(catalog: str, schema: str) -> list[str]:
    data = generate()
    s = f"`{catalog}`.`{schema}`"
    stmts: list[str] = []
    for t in BRONZE:
        rows = data[t.name]
        assert 1 <= len(rows) <= 100, f"{t.name}: {len(rows)} rows (limit 1..100)"
        missing = {c for r in rows for c in r} - {c[0] for c in t.columns}
        assert not missing, f"{t.name}: generator columns not in the model: {missing}"
        fq = f"{s}.`{t.name}`"
        stmts.append(t.ddl(fq))
        stmts.extend(insert_values(fq, t, rows))
    return stmts


def derived_statements(catalog: str, schema: str) -> list[str]:
    s = f"`{catalog}`.`{schema}`"
    stmts: list[str] = []
    for t in SILVER + GOLD:
        fq = f"{s}.`{t.name}`"
        select = t.select_sql.format(s=s)
        stmts.append(t.ddl(fq))
        cols = ", ".join(f"`{c[0]}`" for c in t.columns)
        if t.seed_only:
            stmts.append(f"INSERT INTO {fq} ({cols}) SELECT * FROM ({select}) AS src({cols}) "
                         f"WHERE src.`{t.primary_key[0]}` NOT IN (SELECT `{t.primary_key[0]}` FROM {fq})")
        else:
            stmts.append(f"INSERT INTO {fq} ({cols}) {select}")
    return stmts


def all_statements(catalog: str, schema: str, reseed: bool, existing: set[str]) -> list[str]:
    stmts = [f"CREATE SCHEMA IF NOT EXISTS `{catalog}`.`{schema}` COMMENT {lit(SCHEMA_COMMENT)}"]
    need_bronze = reseed or any(t.name not in existing for t in BRONZE)
    if need_bronze:
        stmts += bronze_statements(catalog, schema)
    stmts += derived_statements(catalog, schema)
    return stmts


def row_count_sql(catalog: str, schema: str) -> str:
    s = f"`{catalog}`.`{schema}`"
    return " UNION ALL ".join(f"SELECT '{t.name}' AS table_name, count(*) AS row_count FROM {s}.`{t.name}`"
                              for t in BRONZE + SILVER + GOLD)


# ----------------------------------------------------------------------------------------------------- runners
class WarehouseRunner:
    """Runs statements on a SQL warehouse through the Statement Execution API."""

    def __init__(self, w, warehouse_id: str):
        self.w, self.warehouse_id = w, warehouse_id

    def run(self, statement: str) -> list[list]:
        from databricks.sdk.service.sql import StatementState

        r = self.w.statement_execution.execute_statement(warehouse_id=self.warehouse_id, statement=statement,
                                                         wait_timeout="50s")
        while r.status.state in (StatementState.PENDING, StatementState.RUNNING):
            time.sleep(1.5)
            r = self.w.statement_execution.get_statement(r.statement_id)
        if r.status.state != StatementState.SUCCEEDED:
            err = r.status.error.message if r.status.error else r.status.state
            raise RuntimeError(f"statement failed: {err}\n--- {statement[:600]}")
        return (r.result.data_array or []) if r.result else []

    def tables(self, catalog: str, schema: str) -> set[str]:
        try:
            return {t.name for t in self.w.tables.list(catalog, schema)}
        except Exception:  # noqa: BLE001 - schema not created yet
            return set()


class SparkRunner:
    def __init__(self, spark):
        self.spark = spark

    def run(self, statement: str) -> list[list]:
        return [list(r) for r in self.spark.sql(statement).collect()]

    def tables(self, catalog: str, schema: str) -> set[str]:
        try:
            return {r.tableName for r in self.spark.sql(f"SHOW TABLES IN `{catalog}`.`{schema}`").collect()}
        except Exception:  # noqa: BLE001
            return set()


def build(runner, catalog: str, schema: str, reseed: bool = False, log: Callable[[str], None] = print) -> dict:
    started = time.time()
    existing = runner.tables(catalog, schema)
    stmts = all_statements(catalog, schema, reseed, existing)
    log(f"running {len(stmts)} statements on {catalog}.{schema} (reseed={reseed or not existing})")
    for i, st in enumerate(stmts, 1):
        head = " ".join(st.split()[:6])
        t0 = time.time()
        runner.run(st)
        log(f"  [{i:3d}/{len(stmts)}] {time.time() - t0:5.1f}s  {head[:110]}")
    counts = {r[0]: int(r[1]) for r in runner.run(row_count_sql(catalog, schema))}
    bad = {k: v for k, v in counts.items() if not 1 <= v <= 100}
    result = {"catalog": catalog, "schema": schema, "statements": len(stmts), "seconds": round(time.time() - started, 1),
              "row_counts": counts, "violations": bad}
    log(json.dumps(result, indent=1))
    if bad:
        raise RuntimeError(f"row-count limits violated: {bad}")
    return result


def iter_tables() -> Iterable[Table]:
    return iter(BRONZE + SILVER + GOLD)
