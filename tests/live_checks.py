"""Live checks against the DEPLOYED app with the OAuth bearer (the app proxy rejects PATs).

  * GET / -> 200 HTML; every /api endpoint the UI calls -> 200 with source != synthetic
  * both required Genie questions answered through the app with non-empty rows (+ SQL printed)
  * the workflow state the app publishes reaches UC gold_line_workflow_status (checked on the warehouse)
  * the medallion build job is triggered FROM the app (/api/admin/build) and finishes SUCCESS
    .venv/bin/python tests/live_checks.py [--skip-job]
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
APP = "https://stryker-uc10-unused-billing-7474646946702553.aws.databricksapps.com"
TOK = json.loads(subprocess.check_output(["databricks", "auth", "token", "--profile", "fevm-serverless-stable-bico5u-oauth",
                                          "-o", "json"]))["access_token"]
results: list[tuple[str, bool, str]] = []


def call(method: str, path: str, body=None, headers=None, raw=False):
    h = {"Authorization": f"Bearer {TOK}", "Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(APP + path, data=json.dumps(body).encode() if body is not None else None, headers=h, method=method)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            data = r.read()
            return r.status, (data.decode() if raw else json.loads(data)), time.time() - t0
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:300], time.time() - t0


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")


def main() -> int:
    st, html, dt = call("GET", "/", raw=True)
    check("GET / (SPA)", st == 200 and "<div id=\"root\">" in html, f"{st} {dt:.2f}s")
    st, lines, _ = call("GET", "/api/lines")
    first = lines["lines"][0]["line_id"]
    endpoints = ["/api/health", "/api/me", "/api/lines", f"/api/lines/{first}", "/api/dashboard", "/api/countries",
                 "/api/priority/review", "/api/approvals", "/api/notifications", "/api/genie/space", "/api/genie/turns",
                 "/api/data-model", "/api/platform/resources", "/api/directory", "/api/history", "/api/admin/users",
                 "/api/admin/policy", "/api/admin/status"]
    for ep in endpoints:
        st, body, dt = call("GET", ep)
        src = body.get("source") if isinstance(body, dict) else None
        ok = st == 200 and (src in (None, "lakebase", "warehouse"))
        extra = ""
        if ep == "/api/lines":
            extra = f"count={body['count']} workflow_state={body['workflow_state']}"
        elif ep == "/api/dashboard":
            extra = f"open_exposure={body['kpis']['open_exposure_usd']} flips_last_month={body['kpis']['ltc_flips_last_month']}"
        elif ep == "/api/data-model":
            extra = f"uc={body['uc_source']} lakebase={body['lakebase_source']}"
        check(f"GET {ep}", ok, f"{st} source={src} {dt:.2f}s {extra}")
    # persona scoping on the live app
    st, body, _ = call("GET", "/api/lines", headers={"X-View-As": "COUNTRY_MANAGER:CA"})
    check("Country Manager CA scope", st == 200 and {l["country_code"] for l in body["lines"]} == {"CA"}, f"{body['count']} lines")
    # Genie through the app
    for q in ("Which lines are older than 90 days in Canada?", "How many lines were flipped to LTC last month?"):
        st, t, _ = call("POST", "/api/genie/ask", {"question": q})
        t0 = time.time()
        while st == 200 and t["status"] not in ("COMPLETED", "FAILED", "CANCELLED") and time.time() - t0 < 180:
            time.sleep(3)
            st, t, _ = call("GET", f"/api/genie/turns/{t['id']}")
        ok = st == 200 and t["status"] == "COMPLETED" and (t["row_count"] or 0) > 0
        check(f"Genie: {q}", ok, f"source={t.get('source')} rows={t.get('row_count')} in {time.time() - t0:.0f}s")
        print("    SQL:", " ".join((t.get("sql") or "").split()))
        for r in (t.get("rows") or [])[:6]:
            print("    ", r)
    # publish reached UC
    from databricks.sdk import WorkspaceClient
    from databricks.sdk.service.sql import StatementState

    w = WorkspaceClient(profile="fevm-serverless-stable-bico5u")
    st, pub, _ = call("POST", "/api/admin/publish", {})
    r = w.statement_execution.execute_statement(
        warehouse_id="caa78c73ee203340", wait_timeout="50s",
        statement="SELECT status, count(*) n, max(published_at) p FROM serverless_stable_bico5u_catalog.stryker_uc10_unused_billing"
                  ".gold_line_workflow_status GROUP BY status ORDER BY status")
    while r.status.state in (StatementState.PENDING, StatementState.RUNNING):
        r = w.statement_execution.get_statement(r.statement_id)
    rows = r.result.data_array or []
    check("workflow state published to UC", st == 200 and any(x[0] == "WRITTEN_OFF" for x in rows),
          f"{pub} -> {[(x[0], x[1]) for x in rows]}")
    if "--skip-job" not in sys.argv:
        st, run, _ = call("POST", "/api/admin/build", {"reseed": False})
        rid = run.get("run_id") if isinstance(run, dict) else None
        t0, state = time.time(), {}
        while rid and time.time() - t0 < 900:
            time.sleep(15)
            _, state, _ = call("GET", f"/api/admin/build/{rid}")
            if state.get("life_cycle_state") in ("TERMINATED", "INTERNAL_ERROR", "SKIPPED"):
                break
        check("build job triggered from the app", state.get("result_state") == "SUCCESS",
              f"run {rid} {state.get('life_cycle_state')} {state.get('result_state')} in {time.time() - t0:.0f}s {state.get('url')}")
    failed = [x for x in results if not x[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} live checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
