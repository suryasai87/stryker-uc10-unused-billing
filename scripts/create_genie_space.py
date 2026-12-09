"""Create (or update in place) the Genie space `stryker-uc10-unused-billing - Unused Billing & LTC Flips`.

* every example SQL is executed on the warehouse first (a failing example aborts: Genie learns from them);
* table descriptions = the UC table comments; per-column configs from genie_spec.COLUMN_CONFIGS;
* idempotent: an existing space with the same title (created by this script) is updated, never duplicated;
* writes the space id to .uc10_deploy.json for scripts/deploy.sh.

    .venv/bin/python scripts/create_genie_space.py
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from databricks.sdk import WorkspaceClient  # noqa: E402
from databricks.sdk.service.sql import StatementState  # noqa: E402

from backend.genie_spec import (COLUMN_CONFIGS, GENIE_TABLES, INSTRUCTIONS, SAMPLE_QUESTIONS, SPACE_DESCRIPTION,  # noqa: E402
                                SPACE_TITLE, example_sqls)

PROFILE = os.environ.get("UC10_PROFILE", "fevm-serverless-stable-bico5u")
CATALOG = os.environ.get("UC10_CATALOG", "serverless_stable_bico5u_catalog")
SCHEMA = os.environ.get("UC10_SCHEMA", "stryker_uc10_unused_billing")
WAREHOUSE = os.environ.get("UC10_WAREHOUSE_ID", "caa78c73ee203340")
STATE = ROOT / ".uc10_deploy.json"


def hid(seed: str) -> str:
    return hashlib.md5(seed.encode()).hexdigest()  # stable 32-hex ids -> idempotent updates


def run_sql(w: WorkspaceClient, sql: str) -> int:
    r = w.statement_execution.execute_statement(warehouse_id=WAREHOUSE, statement=sql, wait_timeout="50s")
    while r.status.state in (StatementState.PENDING, StatementState.RUNNING):
        r = w.statement_execution.get_statement(r.statement_id)
    if r.status.state != StatementState.SUCCEEDED:
        raise SystemExit(f"example SQL failed: {r.status.error.message if r.status.error else r.status.state}\n{sql}")
    return len((r.result.data_array or []) if r.result else [])


def main() -> None:
    w = WorkspaceClient(profile=PROFILE)
    fq = f"`{CATALOG}`.`{SCHEMA}`"
    examples = example_sqls(fq)
    for q, sql in examples:
        n = run_sql(w, sql)
        print(f"verified ({n} rows): {q}")
        if n == 0 and "gold_line_workflow_status" not in sql:  # the app publishes that table after its first start
            raise SystemExit(f"example returns no rows - fix the data or the SQL: {q}")
    tables = []
    for t in sorted(GENIE_TABLES):
        info = w.tables.get(f"{CATALOG}.{SCHEMA}.{t}")
        entry = {"identifier": f"{CATALOG}.{SCHEMA}.{t}", "description": [info.comment or t]}
        if t in COLUMN_CONFIGS:
            entry["column_configs"] = sorted(COLUMN_CONFIGS[t], key=lambda c: c["column_name"])
        tables.append(entry)
    space = {
        "version": 2,
        "config": {"sample_questions": sorted([{"id": hid("sq:" + q), "question": [q]} for q in SAMPLE_QUESTIONS],
                                              key=lambda x: x["id"])},
        "data_sources": {"tables": sorted(tables, key=lambda x: x["identifier"])},
        "instructions": {
            "text_instructions": [{"id": hid("ti:main"), "content": INSTRUCTIONS}],
            "example_question_sqls": sorted([{"id": hid("ex:" + q), "question": [q], "sql": [sql]} for q, sql in examples],
                                            key=lambda x: x["id"]),
            "join_specs": [{"id": hid("join:wf"),
                            "left": {"identifier": f"{CATALOG}.{SCHEMA}.gold_line_workflow_status", "alias": "gold_line_workflow_status"},
                            "right": {"identifier": f"{CATALOG}.{SCHEMA}.gold_unused_billing_line", "alias": "gold_unused_billing_line"},
                            "sql": ["`gold_line_workflow_status`.`line_id` = `gold_unused_billing_line`.`line_id`",
                                    "--rt=FROM_RELATIONSHIP_TYPE_ONE_TO_ONE--"]}],
        },
    }
    serialized = json.dumps(space)
    me = w.current_user.me().user_name
    parent = f"/Workspace/Users/{me}/stryker-uc10-unused-billing"
    w.workspace.mkdirs(parent)
    existing = None
    page = None
    while True:
        res = w.api_client.do("GET", "/api/2.0/genie/spaces", query={"page_size": 100, **({"page_token": page} if page else {})})
        for sp in res.get("spaces", []) or []:
            if sp.get("title") == SPACE_TITLE:
                existing = sp["space_id"]
        page = res.get("next_page_token")
        if not page or existing:
            break
    body = {"title": SPACE_TITLE, "description": SPACE_DESCRIPTION, "warehouse_id": WAREHOUSE,
            "serialized_space": serialized}
    if existing:
        w.api_client.do("PATCH", f"/api/2.0/genie/spaces/{existing}", body={k: v for k, v in body.items() if k != "title"})
        space_id = existing
        print(f"updated Genie space {space_id}")
    else:
        res = w.api_client.do("POST", "/api/2.0/genie/spaces", body={**body, "parent_path": parent})
        space_id = res["space_id"]
        print(f"created Genie space {space_id}")
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    state["genie_space_id"] = space_id
    STATE.write_text(json.dumps(state, indent=1))
    print(f"{w.config.host.rstrip('/')}/genie/rooms/{space_id}")


if __name__ == "__main__":
    main()
