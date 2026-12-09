#!/usr/bin/env bash
# Reproducible deploy of stryker-uc10-unused-billing (bundle: job + app). Usage: scripts/deploy.sh [--code-only]
#   1. build the React UI into app/static          4. bundle deploy (job + app config/resources)
#   2. UC medallion bootstrap if the schema is new  5. bundle run (deploy + start the app)
#   3. create / update the Genie space              6. UC grants for the app SP + Lakebase role check
set -euo pipefail
cd "$(dirname "$0")/.."
P=${UC10_PROFILE:-fevm-serverless-stable-bico5u}
PY=.venv/bin/python
CODE_ONLY=${1:-}
(cd frontend && npm run build)
if [[ "$CODE_ONLY" != "--code-only" ]]; then
  $PY scripts/bootstrap_uc.py
  $PY scripts/create_genie_space.py
fi
GENIE=$($PY -c "import json;print(json.load(open('.uc10_deploy.json'))['genie_space_id'])")
databricks bundle deploy -t demo --profile "$P" --var genie_space_id="$GENIE"
databricks bundle run uc10_app -t demo --profile "$P" --var genie_space_id="$GENIE"
[[ "$CODE_ONLY" == "--code-only" ]] || $PY scripts/grant_app.py
databricks apps get stryker-uc10-unused-billing --profile "$P" -o json | $PY -c "import json,sys; d=json.load(sys.stdin); print(d['url'], d['app_status']['state'], d['active_deployment']['status']['state'])"
