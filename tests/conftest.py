import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "app", ROOT / "pipeline", ROOT / "app" / "backend"):
    sys.path.insert(0, str(p))
os.environ.setdefault("UC10_SKIP_STARTUP", "1")
os.environ.setdefault("UC10_TODAY", "2026-12-09")
os.environ.setdefault("BOOTSTRAP_ADMINS", "admin@example.com")
os.environ.setdefault("UC10_WAREHOUSE_ID", "test-warehouse")
