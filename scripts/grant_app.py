"""Grant the app service principal exactly what it needs in Unity Catalog and verify its Lakebase OAuth role.

USE CATALOG on the catalog; USE SCHEMA + SELECT on the app schema; MODIFY on gold_line_workflow_status only (the
app publishes its workflow state there). Idempotent.
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from databricks.sdk import WorkspaceClient  # noqa: E402
from databricks.sdk.service.sql import StatementState  # noqa: E402

PROFILE = os.environ.get("UC10_PROFILE", "fevm-serverless-stable-bico5u")
APP = os.environ.get("UC10_APP_NAME", "stryker-uc10-unused-billing")
CATALOG = os.environ.get("UC10_CATALOG", "serverless_stable_bico5u_catalog")
SCHEMA = os.environ.get("UC10_SCHEMA", "stryker_uc10_unused_billing")
WAREHOUSE = os.environ.get("UC10_WAREHOUSE_ID", "caa78c73ee203340")
BRANCH = "projects/stryker-demo/branches/production"

w = WorkspaceClient(profile=PROFILE)
sp = w.apps.get(APP).service_principal_client_id
print(f"app SP client id: {sp}")
for st in (f"GRANT USE CATALOG ON CATALOG `{CATALOG}` TO `{sp}`",
           f"GRANT USE SCHEMA, SELECT ON SCHEMA `{CATALOG}`.`{SCHEMA}` TO `{sp}`",
           f"GRANT MODIFY ON TABLE `{CATALOG}`.`{SCHEMA}`.`gold_line_workflow_status` TO `{sp}`"):
    r = w.statement_execution.execute_statement(warehouse_id=WAREHOUSE, statement=st, wait_timeout="50s")
    while r.status.state in (StatementState.PENDING, StatementState.RUNNING):
        r = w.statement_execution.get_statement(r.statement_id)
    print(f"{r.status.state.value:9s} {st}")
    if r.status.state != StatementState.SUCCEEDED:
        sys.exit(r.status.error.message if r.status.error else "grant failed")
roles = w.api_client.do("GET", f"/api/2.0/postgres/{BRANCH}/roles").get("roles", [])
mine = [r for r in roles if (r.get("status") or {}).get("postgres_role") == sp or (r.get("spec") or {}).get("postgres_role") == sp]
print("Lakebase role:", json.dumps([{"name": r["name"], "auth": (r.get("status") or {}).get("auth_method")} for r in mine]) or "MISSING")
if not mine:
    res = w.api_client.do("POST", f"/api/2.0/postgres/{BRANCH}/roles", query={"role_id": "sp-uc10-unused-billing"},
                          body={"spec": {"identity_type": "SERVICE_PRINCIPAL", "postgres_role": sp, "auth_method": "LAKEBASE_OAUTH_V1"}})
    print("created Lakebase role:", res.get("name"))
