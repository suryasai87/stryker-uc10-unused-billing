"""'Where it runs' deep links (built per request from DATABRICKS_HOST + env, never hard-coded) and job runs."""
from __future__ import annotations

import logging

from .config import get_settings, workspace_client, workspace_host
from .errors import BadRequest, StoreUnavailable

log = logging.getLogger("uc10.platform")


def resources() -> dict:
    s = get_settings()
    host = workspace_host()

    def url(path: str) -> str | None:
        return f"{host}{path}" if host else None

    groups = []
    try:
        groups.append({"title": "Databricks App", "items": [
            {"label": "App", "value": s.app_name, "url": url(f"/apps/{s.app_name}")}]})
        groups.append({"title": "Unity Catalog", "items": [
            {"label": "Catalog", "value": s.catalog, "url": url(f"/explore/data/{s.catalog}")},
            {"label": "Schema (bronze / silver / gold)", "value": f"{s.catalog}.{s.schema}",
             "url": url(f"/explore/data/{s.catalog}/{s.schema}")},
            {"label": "Gold fact", "value": "gold_unused_billing_line",
             "url": url(f"/explore/data/{s.catalog}/{s.schema}/gold_unused_billing_line")}]})
        lb = [{"label": "Project", "value": s.lakebase_project, "url": url(f"/lakebase/projects/{s.lakebase_project}")},
              {"label": "Branch · endpoint", "value": f"{s.lakebase_branch} · {s.lakebase_endpoint.split('/')[-1]}",
               "url": url(f"/lakebase/projects/{s.lakebase_project}/branches/{s.lakebase_branch}")},
              {"label": "Database · schema", "value": f"{s.lakebase_database} · {s.pg_schema}", "url": None}]
        groups.append({"title": "Lakebase", "items": lb if s.lakebase_project else []})
        jobs = []
        if s.build_job_id:
            jobs.append({"label": "Medallion build job", "value": f"{s.app_name}-build", "url": url(f"/jobs/{s.build_job_id}")})
        groups.append({"title": "Jobs", "items": jobs})
        genie = []
        if s.genie_space_id:
            genie.append({"label": "Genie space", "value": f"{s.app_name} - Unused Billing & LTC Flips",
                          "url": url(f"/genie/rooms/{s.genie_space_id}")})
        groups.append({"title": "Genie", "items": genie})
        comp = []
        if s.warehouse_id:
            comp.append({"label": "SQL warehouse", "value": s.warehouse_id, "url": url(f"/sql/warehouses/{s.warehouse_id}")})
        groups.append({"title": "Compute", "items": comp})
    except Exception:  # noqa: BLE001 - the panel never fails; a broken lookup just drops its group
        log.info("resource lookup failed", exc_info=True)
    return {"host": host or None, "groups": [g for g in groups if g["items"]],
            "note": "Links open in a new tab and use your own Databricks permissions."}


def run_build(reseed: bool = False) -> dict:
    s = get_settings()
    if not s.build_job_id:
        raise StoreUnavailable("the build job is not configured for this deployment", code="job_not_configured")
    try:
        params = {"reseed": "true" if reseed else "false"}
        run = workspace_client().jobs.run_now(job_id=int(s.build_job_id), job_parameters=params)
        return {"run_id": run.run_id, "url": f"{workspace_host()}/jobs/{s.build_job_id}/runs/{run.run_id}"}
    except Exception as exc:  # noqa: BLE001
        raise StoreUnavailable(f"could not start the build job ({type(exc).__name__}: {str(exc)[:200]})",
                               code="job_failed") from exc


def run_status(run_id: int) -> dict:
    s = get_settings()
    if run_id <= 0:
        raise BadRequest("bad run id")
    try:
        r = workspace_client().jobs.get_run(run_id=run_id)
    except Exception as exc:  # noqa: BLE001
        raise StoreUnavailable(f"run lookup failed ({type(exc).__name__})", code="job_failed") from exc
    st = r.state
    return {"run_id": run_id, "life_cycle_state": str(st.life_cycle_state.value) if st and st.life_cycle_state else None,
            "result_state": str(st.result_state.value) if st and st.result_state else None,
            "state_message": st.state_message if st else None,
            "url": f"{workspace_host()}/jobs/{s.build_job_id}/runs/{run_id}"}


def recent_runs(limit: int = 5) -> list[dict]:
    s = get_settings()
    if not s.build_job_id:
        return []
    try:
        out = []
        for r in workspace_client().jobs.list_runs(job_id=int(s.build_job_id), limit=limit):
            st = r.state
            out.append({"run_id": r.run_id, "start_time": r.start_time,
                        "life_cycle_state": str(st.life_cycle_state.value) if st and st.life_cycle_state else None,
                        "result_state": str(st.result_state.value) if st and st.result_state else None,
                        "url": f"{workspace_host()}/jobs/{s.build_job_id}/runs/{r.run_id}"})
            if len(out) >= limit:
                break
        return out
    except Exception:  # noqa: BLE001
        return []
