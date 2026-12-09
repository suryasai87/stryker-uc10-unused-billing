# Unused Billing & LTC Flip Tracking (Stryker Use-Case-10)

A Databricks App that replaces the manual Excel flagging workbooks and the Power Apps comment tracker with one
governed platform: every unused billing line is identified, aged (0-30 / 31-60 / 61-90 / 90+ days), given an
explainable priority that the Finance Lead confirms or overrides, worked by Customer Service, approved (write-offs,
reclassifications) through maker-checker, reminded / escalated past its SLA, and reported at line, customer and
country level - plus a Databricks Genie space for plain-English questions. 100% synthetic, fictional data.

- **App:** https://stryker-uc10-unused-billing-7474646946702553.aws.databricksapps.com
- **Genie space:** https://fevm-serverless-stable-bico5u.cloud.databricks.com/genie/rooms/01f1f3ab9715100baa101a8465711d0d
- **Full documentation:** [docs/PROJECT_DOCUMENTATION.md](docs/PROJECT_DOCUMENTATION.md) (architecture, data model,
  business rules, redeploy, test results, found-and-fixed)
- **Resources created:** [CREATED_RESOURCES.md](CREATED_RESOURCES.md)

## Layout

| Path | What |
|---|---|
| `pipeline/generate.py` | deterministic synthetic sources (seed 1010, <= 100 rows per table, scenarios built in) |
| `pipeline/build.py`, `pipeline/job_build.py` | bronze -> silver -> gold SQL; runs on the warehouse (bootstrap) or as the serverless job |
| `app/backend/uc_model.py` | every UC table with column types + COMMENTs (single source for DDL, Genie and the ER explorer) |
| `app/backend/pg_model.py` | the Lakebase schema (DDL + comments), migrated by the app SP on startup |
| `app/backend/*.py` | FastAPI backend: read choke point, workflow, approvals, priority, notifications, Genie, publish |
| `frontend/` | React 19 + Vite 8 + Tailwind v4 tokens UI, built into `app/static` |
| `databricks.yml` | bundle: app (inline config + resources) and the build job |
| `scripts/` | `deploy.sh`, `bootstrap_uc.py`, `create_genie_space.py`, `grant_app.py`, `export_snapshot.py`, `sql.py` |
| `tests/` | pytest (offline), `live_checks.py` (deployed app), `e2e_smoke.py` (Playwright on the deployed app) |

## Deploy

```bash
uv venv .venv --python 3.11 && VIRTUAL_ENV=.venv uv pip install --index-url https://pypi-proxy.dev.databricks.com/simple/ \
  -r app/requirements.txt pytest httpx
(cd frontend && npm install)
scripts/deploy.sh            # full: UI build, UC bootstrap, Genie space, bundle deploy + run, UC grants
scripts/deploy.sh --code-only  # code changes only
```

## Test

```bash
.venv/bin/python -m pytest -q tests                      # 93 offline tests
(cd frontend && npx vitest run)                          # 16 UI tests
.venv/bin/python tests/live_checks.py                    # 24 live checks on the deployed app
uv run --no-project --python 3.11 --with playwright --index-url https://pypi-proxy.dev.databricks.com/simple/ \
  python tests/e2e_smoke.py                              # 21 Playwright checks, screenshots in docs/screenshots/
```
