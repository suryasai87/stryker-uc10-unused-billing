"""Local bootstrap of the UC medallion through the SQL warehouse (same statements as the serverless build job).

    uv run --python 3.11 --with databricks-sdk==0.173.0 python scripts/bootstrap_uc.py [--reseed]
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "app" / "backend"))

from databricks.sdk import WorkspaceClient  # noqa: E402

import build  # noqa: E402

PROFILE = os.environ.get("UC10_PROFILE", "fevm-serverless-stable-bico5u")
CATALOG = os.environ.get("UC10_CATALOG", "serverless_stable_bico5u_catalog")
SCHEMA = os.environ.get("UC10_SCHEMA", "stryker_uc10_unused_billing")
WAREHOUSE = os.environ.get("UC10_WAREHOUSE_ID", "caa78c73ee203340")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--reseed", action="store_true", help="rebuild bronze from the generator even if it exists")
    a = ap.parse_args()
    w = WorkspaceClient(profile=PROFILE)
    build.build(build.WarehouseRunner(w, WAREHOUSE), CATALOG, SCHEMA, reseed=a.reseed)
