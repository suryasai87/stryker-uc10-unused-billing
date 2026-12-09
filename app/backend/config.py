"""Runtime settings, all from the environment (set by the bundle on Databricks Apps; defaults are for local runs).

Nothing workspace-specific is hard-coded in the app: host, warehouse, Lakebase endpoint, Genie space and job ids come
from app resources (value_from) or env, and the bootstrap admins from BOOTSTRAP_ADMINS (deploy-time CLI user).
"""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from functools import lru_cache


def _env(name: str, default: str = "") -> str:
    v = os.environ.get(name, default)
    return default if v in ("", "none", "None") else v


@dataclass(frozen=True)
class Settings:
    app_name: str
    catalog: str
    schema: str
    warehouse_id: str
    lakebase_endpoint: str
    lakebase_database: str
    pg_schema: str
    genie_space_id: str
    build_job_id: str
    bootstrap_admins: tuple[str, ...]
    profile: str
    host: str
    on_apps: bool
    version: str = "1.0.0"

    @property
    def fq_schema(self) -> str:
        return f"`{self.catalog}`.`{self.schema}`"

    def table(self, name: str) -> str:
        return f"`{self.catalog}`.`{self.schema}`.`{name}`"

    @property
    def lakebase_project(self) -> str:
        parts = self.lakebase_endpoint.split("/")
        return parts[1] if len(parts) > 1 else ""

    @property
    def lakebase_branch(self) -> str:
        parts = self.lakebase_endpoint.split("/")
        return parts[3] if len(parts) > 3 else ""


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    on_apps = bool(os.environ.get("DATABRICKS_APP_NAME") or os.environ.get("DATABRICKS_APP_PORT"))
    host = _env("DATABRICKS_HOST")
    if host and not host.startswith("http"):
        host = "https://" + host
    admins = tuple(sorted({a.strip().lower() for a in _env("BOOTSTRAP_ADMINS").split(",") if "@" in a}))
    return Settings(
        app_name=_env("UC10_APP_NAME", "stryker-uc10-unused-billing"),
        catalog=_env("UC10_CATALOG", "serverless_stable_bico5u_catalog"),
        schema=_env("UC10_SCHEMA", "stryker_uc10_unused_billing"),
        warehouse_id=_env("UC10_WAREHOUSE_ID") or _env("DATABRICKS_WAREHOUSE_ID"),
        lakebase_endpoint=_env("UC10_LAKEBASE_ENDPOINT", "projects/stryker-demo/branches/production/endpoints/primary"),
        lakebase_database=_env("UC10_LAKEBASE_DATABASE", "databricks_postgres"),
        pg_schema=_env("UC10_PG_SCHEMA", "stryker_uc10_unused_billing"),
        genie_space_id=_env("UC10_GENIE_SPACE_ID"),
        build_job_id=_env("UC10_BUILD_JOB_ID"),
        bootstrap_admins=admins,
        profile="" if on_apps else _env("UC10_PROFILE"),
        host=host.rstrip("/"),
        on_apps=on_apps,
    )


_client = None
_client_lock = threading.Lock()


def workspace_client():
    """The app's WorkspaceClient: injected SP env auth on Apps; an explicit CLI profile locally."""
    global _client
    with _client_lock:
        if _client is None:
            from databricks.sdk import WorkspaceClient

            s = get_settings()
            _client = WorkspaceClient(profile=s.profile) if s.profile else WorkspaceClient()
        return _client


def workspace_host() -> str:
    s = get_settings()
    if s.host:
        return s.host
    try:
        h = workspace_client().config.host or ""
        return h.rstrip("/") if h.startswith("http") else ("https://" + h if h else "")
    except Exception:  # noqa: BLE001 - deep links simply disappear
        return ""
