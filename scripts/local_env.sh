# source this for local runs against the live Lakebase schema (owned by the app SP; you are databricks_superuser)
export UC10_PROFILE=fevm-serverless-stable-bico5u
export UC10_WAREHOUSE_ID=caa78c73ee203340
export UC10_SKIP_MIGRATE=1
export UC10_GENIE_SPACE_ID=$(python3 -c "import json;print(json.load(open('.uc10_deploy.json'))['genie_space_id'])" 2>/dev/null)
export DATABRICKS_HOST=https://fevm-serverless-stable-bico5u.cloud.databricks.com
export BOOTSTRAP_ADMINS=$(databricks current-user me --profile fevm-serverless-stable-bico5u -o json | python3 -c "import json,sys;print(json.load(sys.stdin)['userName'])")
