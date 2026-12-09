"""Serverless job task `build_medallion` of stryker-uc10-unused-billing-build: bronze -> silver -> gold via spark.sql.

    --root <bundle files path> --catalog <c> --schema <s> [--reseed true|false]
Exits non-zero only on failure (a Python task's sys.exit(0) counts as FAILED).
"""
import argparse
import os
import sys

ap = argparse.ArgumentParser()
ap.add_argument("--root", required=True)
ap.add_argument("--catalog", required=True)
ap.add_argument("--schema", required=True)
ap.add_argument("--reseed", default="false")
args, _ = ap.parse_known_args()
root = args.root.replace("/Workspace", "/Workspace", 1)
os.environ["UC10_ROOT"] = root
sys.path.insert(0, os.path.join(root, "pipeline"))
sys.path.insert(0, os.path.join(root, "app", "backend"))

from pyspark.sql import SparkSession  # noqa: E402

import build  # noqa: E402

spark = SparkSession.builder.getOrCreate()
result = build.build(build.SparkRunner(spark), args.catalog, args.schema, reseed=args.reseed.lower() == "true")
print(f"build finished: {result['statements']} statements in {result['seconds']} s")
