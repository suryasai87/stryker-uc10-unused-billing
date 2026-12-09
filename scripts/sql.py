"""Run one SQL statement on the warehouse and print a compact table:  python scripts/sql.py "SELECT ..." """
import os
import sys

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementState

w = WorkspaceClient(profile=os.environ.get("UC10_PROFILE", "fevm-serverless-stable-bico5u"))
stmt = sys.argv[1].replace("{S}", "serverless_stable_bico5u_catalog.stryker_uc10_unused_billing")
r = w.statement_execution.execute_statement(warehouse_id=os.environ.get("UC10_WAREHOUSE_ID", "caa78c73ee203340"),
                                            statement=stmt, wait_timeout="50s")
while r.status.state in (StatementState.PENDING, StatementState.RUNNING):
    r = w.statement_execution.get_statement(r.statement_id)
if r.status.state != StatementState.SUCCEEDED:
    sys.exit(f"FAILED: {r.status.error.message if r.status.error else r.status.state}")
cols = [c.name for c in r.manifest.schema.columns]
rows = r.result.data_array or [] if r.result else []
widths = [max(len(str(c)), *(len(str(x[i])) for x in rows)) if rows else len(c) for i, c in enumerate(cols)]
print(" | ".join(c.ljust(wd) for c, wd in zip(cols, widths)))
print("-+-".join("-" * wd for wd in widths))
for x in rows:
    print(" | ".join(str(v).ljust(wd) for v, wd in zip(x, widths)))
print(f"({len(rows)} rows)")
