# Created resources (stryker-uc10-unused-billing)

Everything below was created by this build in workspace `fevm-serverless-stable-bico5u` (id 7474646946702553).
Nothing else was created, modified or deleted. Host: https://fevm-serverless-stable-bico5u.cloud.databricks.com

| Type | Name / id | Link / location |
|---|---|---|
| Databricks App | `stryker-uc10-unused-billing` (SP client id `1ab90d85-e4c2-4afc-bc72-7e3047f11d24`) | https://stryker-uc10-unused-billing-7474646946702553.aws.databricksapps.com · workspace `/apps/stryker-uc10-unused-billing` |
| Job (serverless, schedule PAUSED) | `stryker-uc10-unused-billing-build` (id `902808293218984`) | `/jobs/902808293218984` |
| Genie space | `stryker-uc10-unused-billing - Unused Billing & LTC Flips` (id `01f1f3ab9715100baa101a8465711d0d`) | `/genie/rooms/01f1f3ab9715100baa101a8465711d0d` (file in `/Workspace/Users/<deployer>/stryker-uc10-unused-billing/`) |
| UC schema | `serverless_stable_bico5u_catalog.stryker_uc10_unused_billing` (24 tables: 11 bronze, 8 silver, 5 gold) | `/explore/data/serverless_stable_bico5u_catalog/stryker_uc10_unused_billing` |
| Lakebase Postgres schema | `stryker_uc10_unused_billing` in `databricks_postgres` on `projects/stryker-demo/branches/production` (20 tables, owned by the app SP) | `/lakebase/projects/stryker-demo` |
| Lakebase role | `dbrx-apps-1ab90d85-e4c2-4afc-bc72-7e3047f11d24` (LAKEBASE_OAUTH_V1, auto-created by the app's `postgres` resource) | branch `production` roles |
| Bundle deployment | `stryker_uc10_unused_billing` target `demo` | `/Workspace/Users/<deployer>/.bundle/stryker_uc10_unused_billing/demo` |
| Workspace folder | `stryker-uc10-unused-billing` (holds the Genie space file) | `/Workspace/Users/<deployer>/stryker-uc10-unused-billing` |

## Grants made (to the app SP only)

- `USE CATALOG` on `serverless_stable_bico5u_catalog`
- `USE SCHEMA, SELECT` on `serverless_stable_bico5u_catalog.stryker_uc10_unused_billing`
- `MODIFY` on table `...stryker_uc10_unused_billing.gold_line_workflow_status` (the app publishes its live workflow state there)
- App resources (granted by the platform on deploy): SQL warehouse `caa78c73ee203340` CAN_USE, Lakebase branch
  `CAN_CONNECT_AND_CREATE`, Genie space CAN_RUN, build job CAN_MANAGE_RUN.

## Teardown (only what is listed here)

```bash
P=fevm-serverless-stable-bico5u
databricks bundle destroy -t demo --profile $P --var genie_space_id=01f1f3ab9715100baa101a8465711d0d   # app + job
databricks genie trash-space 01f1f3ab9715100baa101a8465711d0d --profile $P
# UC schema (yours only):  DROP SCHEMA serverless_stable_bico5u_catalog.stryker_uc10_unused_billing CASCADE
# Postgres schema (yours only, as databricks_superuser): DROP SCHEMA stryker_uc10_unused_billing CASCADE
```
