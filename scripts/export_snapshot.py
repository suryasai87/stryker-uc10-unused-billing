"""Export the UC datasets the app reads into app/backend/snapshot/snapshot.json - the LABELLED synthetic fallback the
read choke point serves only when both Lakebase and the warehouse are unavailable. Re-run after every rebuild."""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
os.environ.setdefault("UC10_PROFILE", "fevm-serverless-stable-bico5u")
os.environ.setdefault("UC10_WAREHOUSE_ID", "caa78c73ee203340")

from backend import warehouse  # noqa: E402
from backend.config import get_settings  # noqa: E402
from backend.reader import DATASETS, SNAPSHOT_FILE  # noqa: E402

out = {"as_of": time.strftime("%Y-%m-%dT%H:%M:%S"), "note": "Synthetic snapshot of the UC gold/silver datasets, used only "
       "when Lakebase and the SQL warehouse are both unreachable.", "datasets": {}}
for name, (_, uc, pk) in DATASETS.items():
    _, rows = warehouse.run(f"SELECT * FROM {get_settings().table(uc)} ORDER BY `{pk}`")
    out["datasets"][name] = rows
    print(f"{name:20s} {len(rows):4d} rows from {uc}")
SNAPSHOT_FILE.parent.mkdir(parents=True, exist_ok=True)
SNAPSHOT_FILE.write_text(json.dumps(out, indent=0, default=str))
print(f"wrote {SNAPSHOT_FILE} ({SNAPSHOT_FILE.stat().st_size // 1024} KB)")
