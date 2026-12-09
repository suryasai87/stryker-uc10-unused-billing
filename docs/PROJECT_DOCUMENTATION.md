# Unused Billing & LTC Flip Tracking - project documentation

Stryker Use-Case-10 ("Swati Gupta EDT Delivery"). Built and deployed on 2026-12-09 in workspace
`fevm-serverless-stable-bico5u`. All data is synthetic and fictional (customers, people, orders, invoices); SKUs only
follow Stryker-style numbering.

- App: https://stryker-uc10-unused-billing-7474646946702553.aws.databricksapps.com
- Genie space: https://fevm-serverless-stable-bico5u.cloud.databricks.com/genie/rooms/01f1f3ab9715100baa101a8465711d0d

## 1. What the requirement asked for, and where it lives

| Requirement | Implementation |
|---|---|
| Identify unused billing lines; billed vs used qty | `gold_unused_billing_line` (billed/used/unused qty and value, USD); worklist + line detail |
| Flag lines flipped to LTC | `ltc_flip_flag` / `ltc_flip_date` from the LTC agreement lines (system of record); in-app "Flip to LTC" (controlled manual update) |
| Ageing buckets 0-30 / 31-60 / 61-90 / 90+ | `ageing_days`, `ageing_bucket` (gold, Genie) and live in the app (days since invoice) |
| Priority from value, ageing bucket, customer type | `rules.score_line` - explainable points per factor; P1..P4 |
| Finance Lead review / confirmation | Priority review page: confirm / override (reason mandatory), bulk confirm; `priority_decision` history |
| Automated reminders + escalation past the timeline | rules in `notification_rule`, sweep every 15 min + on demand; `notification_outbox`; Teams / SMTP adapters or SIMULATED |
| Monitor at line, customer, country level | worklist, line detail, Country view (country + customer roll-ups), dashboard |
| SO / invoice references, comment history | line detail trace (JDE F4211 lines, credit orders, F03B11 invoice + credit memos, F41021 consignment stock, LTC lines); threaded comments (legacy Power Apps comments merged read-only) |
| Controlled manual updates | allow-listed fields (used qty, credit reference, LTC flip), reason mandatory, bounds checked; exposure drops >= USD 5,000 need Finance Lead approval |
| Approval workflow for write-offs and reclassifications | maker-checker routing by USD thresholds (Finance / Finance Lead / + Country Manager), one pending request per line |
| Complete change history | append-only `change_history` (every status, owner, priority, comment, approval, manual update, policy, rule, role change) |
| Role-based access: CS, Finance, Sales, Country Managers | roles in Lakebase, country scope enforced server-side on every read, write and Genie answer; Finance Lead and Admin added |
| Genie natural-language interface | Genie space over the gold tables + an in-app Ask Genie page; both sample questions answered |
| Consolidate the listed sources incl. JDE | 11 bronze tables: Customer Master, flagging workbooks, Sales Order History, LTC agreements + lines, Power Apps comments, JDE F4101 / F4211 / F41021 / F03B11, Treasury FX |
| Management visibility, actionable insights | dashboard KPIs, charts (bucket, country x bucket, customer type, LTC flip trend, SLA breaches by owner) and 11 rule-based insights that deep-link to the filtered worklist |

## 2. Architecture

```
JDE F4211 / F41021 / F03B11 / F4101 ─┐
Excel flagging workbooks ────────────┤                       ┌─> Genie space (gold tables + comments + instructions)
Power Apps comments ─────────────────┼─> bronze ─> silver ─> gold ─┤
Customer Master / LTC agreements ────┤   (UC Delta, serverless job / warehouse)    └─> Lakebase srv_* serving cache
Sales Order History / Treasury FX ───┘                                                     │
                                                                                            v
             users (CS, Finance, Finance Lead, Sales, Country Managers) <── FastAPI + React app ──> Lakebase app state
                                                                             │   (workflow, approvals, history, outbox)
                                                                             └──> publishes live state to gold_line_workflow_status
```

- **Monolith**: FastAPI `app/app.py` serves `/api/*` and the built React bundle (`/assets` + SPA catch-all registered
  after every API route). Binds `DATABRICKS_APP_PORT`.
- **Read choke point** (`backend/reader.py`): every analytical dataset is read Lakebase serving cache -> SQL warehouse
  (UC) -> the labelled synthetic snapshot (`backend/snapshot/snapshot.json`). Reads never 500 (an unexpected GET error
  answers 200 with a labelled synthetic envelope); writes fail loudly (400 / 403 / 404 / 409 / 503). Every page shows a
  source pill (green Lakebase, blue warehouse, amber Synthetic).
- **Lakebase**: shared project `stryker-demo`, branch `production`, database `databricks_postgres`, schema
  `stryker_uc10_unused_billing`. The app SP runs idempotent migrations on startup (it owns the schema), then
  seed-if-empty. psycopg 3 pool (`max_lifetime=3000`, `check_connection`), OAuth credential minted per connection.
- **Workflow writes**: one transaction each, `SELECT ... FOR UPDATE` on the line, optimistic `expected_version`
  (409 when stale), change-history rows in the same transaction. Partial UNIQUE indexes enforce one active policy and
  one pending approval per line; the app verifies they exist at startup.
- **UC publish**: after any workflow change a debounced publisher writes the live state (status, owner, priorities,
  SLA, live used qty and exposure) to `gold_line_workflow_status` via the warehouse so Genie answers current-status
  questions.
- **Job** `stryker-uc10-unused-billing-build` (serverless, environment 3, schedule PAUSED): rebuilds silver and gold
  (bronze only if missing or `reseed=true`); Admin -> "Rebuild medallion" triggers it from the app.
- **Deploy**: Declarative Automation Bundle `databricks.yml` (inline app config + 4 app resources + the job).

### Identity, roles and scope

- Identity = `X-Forwarded-Email`. Roles live in `app_user_role` (with optional country scope). Bootstrap admins come
  from `BOOTSTRAP_ADMINS` (bundle variable `${workspace.current_user.userName}` - the deployer) plus the app creator;
  no e-mail is hard-coded. Admins grant / revoke roles in the app (audited in `role_audit`, last-admin guard).
- **View as** (admins only, header `X-View-As`): act as Customer Service, Finance, Finance Lead, Sales or a Country
  Manager (CA / US / GB+DE). Recorded as `<email> (as ROLE)`.
- Permission matrix (`identity.PERMISSIONS`):

| Action | CS | Finance | Finance Lead | Sales | Country Mgr | Admin |
|---|---|---|---|---|---|---|
| read lines (country scope applies) | Y | Y | Y | Y | own countries | Y |
| comment | Y | Y | Y | Y | Y | Y |
| assign / bulk assign | Y | | Y | | Y | Y |
| update status | Y | Y | Y | | Y | Y |
| resolve | Y | Y | Y | | | Y |
| flip to LTC | Y | | Y | | | Y |
| manual update | Y | Y | Y | | | Y |
| request write-off / reclass | Y | Y | Y | | Y | Y |
| decide an approval step | | step FINANCE | FINANCE + FINANCE_LEAD steps | | COUNTRY_MANAGER step (own country) | any step |
| confirm / override priority | | | Y | | | Y |
| run notification sweep | | | Y | | | Y |
| admin (roles, policy, ops) | | | | | | Y |

### Ask Genie

- Conversation API through the app SP (`genie_space` app resource CAN_RUN). Turns are persisted in `genie_turn`
  and resumed by polling (survives a reload).
- Known trap handled: when Genie's result `data_array` is empty but SQL is present, the app re-runs the SQL on the
  warehouse after a read-only guard (single SELECT / WITH, no DDL / DML, only this app's gold tables, no table
  functions) and labels the rows "Genie SQL re-run on the SQL warehouse". In this workspace Genie returned rows to the
  SP directly ("rows from Genie"); the re-run path is used for every country-scoped user.
- Country-scoped users: every gold-table reference in Genie's SQL is wrapped in `(SELECT * FROM t WHERE country_code
  IN (...)) AS alias`, re-run, and Genie's own prose answer is withheld (it was computed unscoped).
- The page shows the answer, the rows, the SQL (copy button) and where the rows came from, plus a deep link to open
  the space in Databricks.

## 3. Data model

### Unity Catalog `serverless_stable_bico5u_catalog.stryker_uc10_unused_billing` (row counts 2026-12-09)

| Layer | Table | Rows | Notes |
|---|---|---|---|
| bronze | bronze_customer_master | 30 | customer type (SKA / KA / Standard), country, CS owner, rep, country manager |
| bronze | bronze_ref_fx_rates | 6 | Treasury month-end FX to USD |
| bronze | bronze_unused_billing_lines | 66 | the flagging workbooks as pasted (2 duplicate rows, 2 qty mismatches, 2 stale statuses, 1 unconfirmed LTC flag) |
| bronze | bronze_sales_order_history | 87 | order headers: case date, surgeon, PO, channel, rep |
| bronze | bronze_ltc_consignment_agreements | 13 | Active / Pending Signature / Expired |
| bronze | bronze_ltc_agreement_lines | 41 | par lines + 15 flips (Aug 1, Sep 2, Oct 4, **Nov 6**, Dec 2) |
| bronze | bronze_business_comments | 70 | legacy Power Apps comments |
| bronze | bronze_jde_f4101_item_master | 28 | IM* aliases |
| bronze | bronze_jde_f4211_sales_order_detail | 98 | SD* aliases; SB bill-only, SK kit, SO standard, CO credit orders; Julian dates |
| bronze | bronze_jde_f41021_item_location | 40 | LI* aliases; consignment stock at `<AN8>.CONS` |
| bronze | bronze_jde_f03b11_customer_ledger | 82 | RP* aliases; RI invoices, RM credit memos, short-paid holds |
| silver | silver_customer / silver_item | 30 / 28 | conformed dimensions |
| silver | silver_so_line / silver_ar_document | 98 / 82 | decoded JDE; credits linked to the billed line |
| silver | silver_consignment_stock / silver_ltc_agreement_line | 40 / 41 | customer parsed from location; flip within term |
| silver | silver_unused_billing_line | 64 | deduplicated, matched to JDE (JDE qty wins), DQ flags |
| silver | silver_business_comment | 70 | comments mapped to the canonical line |
| gold | gold_unused_billing_line | 64 | the line fact (55 columns) |
| gold | gold_customer_exposure / gold_country_exposure | 30 / 6 | roll-ups by bucket |
| gold | gold_ltc_flip_monthly | 13 | flips per month and country |
| gold | gold_line_workflow_status | 64 | live workflow state published by the app |

Every table and column carries a COMMENT (JDE alias comments start with the alias, e.g. "SDDOCO - sales order number").

### Lakebase `stryker_uc10_unused_billing` (row counts 2026-12-09, after the e2e runs)

| Table | Rows | Purpose |
|---|---|---|
| srv_line, srv_customer, srv_so_line, srv_ar_document, srv_consignment_stock, srv_ltc_agreement_line, srv_business_comment | 64, 30, 98, 82, 40, 41, 70 | serving cache of the UC datasets |
| line_state | 64 | live workflow state per line (version-locked) |
| policy_version | 1 | governed priority / SLA / approval policy (versioned) |
| priority_recommendation | 38 | current recommendation per open line + explanation |
| priority_decision | 11 | Finance Lead confirmations / overrides |
| line_comment | 12 | threaded app comments |
| approval_request | 11 | maker-checker requests and decisions |
| manual_update | 2 | controlled manual updates |
| change_history | 52 | append-only history |
| notification_rule / notification_outbox | 6 / 35 | rules and messages (SIMULATED) |
| app_user_role / role_audit | 1 / 1 | grants and their audit |
| genie_turn | 13 | Ask-Genie questions, SQL, rows shown |

The ER explorer (Data model page) shows Architecture -> Domains -> Entities -> Columns with medallion + Lakebase
lanes, the source systems outside the boundary ("extract (read-only)", "write-back: no"), table drawers, 41 declared
logical relationships (validated by tests), and Export SVG / Download PNG.

## 4. Business rules

- **Ageing**: days since invoice date; buckets 0-30, 31-60, 61-90, 90+.
- **Status**: FLIPPED_TO_LTC when an LTC agreement line records the flip; RESOLVED when JDE posted a credit memo
  (authoritative over a stale workbook); otherwise the workbook status. Open = OPEN, IN_PROGRESS, PENDING_CREDIT,
  PENDING_APPROVAL.
- **Priority score (0-100)** = value points (unused USD >= 50k: 40, >= 20k: 30, >= 5k: 20, >= 1k: 10, else 5) +
  ageing points (0-30: 5, 31-60: 15, 61-90: 25, 90+: 35) + customer-type points (SKA 25, KA 15, Standard 5).
  P1 >= 75, P2 >= 55, P3 >= 35, else P4. High-value, long-outstanding SKA lines land in P1. Policy is versioned and
  editable by admins (validated); recommendations recompute on change. The Finance Lead's confirmed priority is in
  force; a later change of the recommendation is flagged as drift.
- **SLA**: due = flag date + SLA days of the priority in force (P1 10, P2 20, P3 30, P4 45).
- **Reminders / escalations** (rules evaluated on real timestamps, idempotent keys, highest reached level wins):
  R-SLA-REMIND (past due -> owner + Finance), R-SLA-ESC1 (7+ days past due -> Country Manager), R-SLA-ESC2 (21+ days ->
  Finance Lead + Country Manager), R-PRIO-REVIEW (daily digest of recommendations unreviewed 3+ days after flagging),
  R-APPR-REMIND (approval pending 2+ days -> approver), R-APPR-ESC (5+ days -> Finance Lead + Country Manager).
- **Approvals**: write-off < USD 5,000 -> Finance; < 25,000 -> Finance Lead; >= 25,000 -> Finance Lead then the
  Country Manager of the line's country. Reclassification -> Finance Lead (+ CM above 25k). Maker never decides; one
  identity never decides two steps; rejection needs a reason and restores the previous status.
- **Manual updates**: used qty 0..billed (raising used qty to billed auto-resolves as USAGE_CONFIRMED; an exposure
  drop >= USD 5,000 goes to the Finance Lead), credit reference; LTC flip only into an Active agreement of the
  customer, flip date between invoice date and today.
- **Insights**: aged-90 exposure and SKA share, worst country, SLA breaches by owner, LTC flip candidates (customer has
  an Active agreement), stale workbook statuses, flip exceptions (credit memo pending, stock missing in consignment,
  outside agreement term), no comment in 30+ days, short-paid invoices, overdue approvals, pending reviews, flip trend.

## 5. Redeploy

```bash
cd ~/code/stryker-uc10-unused-billing
scripts/deploy.sh               # UI build -> UC bootstrap (idempotent) -> Genie space (update in place) -> bundle deploy + run -> UC grants
scripts/deploy.sh --code-only   # UI build -> bundle deploy + run
.venv/bin/python scripts/bootstrap_uc.py --reseed   # regenerate bronze (then Admin -> Refresh Lakebase serving cache)
.venv/bin/python scripts/export_snapshot.py         # refresh the labelled synthetic fallback after a rebuild
```

Local run (after the app SP created the schema): `source scripts/local_env.sh; UC10_SKIP_STARTUP=1 .venv/bin/python app/app.py`.

## 6. Test results (2026-12-09)

| Suite | Result |
|---|---|
| pytest offline (`tests/`): rules, generator scenarios + limits, UC model comments / relationships, Genie SQL guard + scope rewrite, API contract with fakes (reads never 500, writes 503, roles, View-as, scope), domain logic, data-model coverage | **93 passed** |
| vitest (`frontend`): filters, How It Works, Dashboard, Worklist bulk assign, Line detail (trace, comment), Priority review, Approvals, Ask Genie (persisted + submit), ER adapter / levels / zoom / SVG+PNG export | **16 passed** |
| live checks on the deployed app (`tests/live_checks.py`): GET / + 18 API endpoints 200 with source lakebase/warehouse, CM scope, both Genie questions with rows, UC publish, build job triggered from the app (SUCCESS in 97 s) | **24/24** |
| Playwright on the deployed app (`tests/e2e_smoke.py`): 12 pages + ER levels/export, Genie (both questions via the UI), maker-checker write-off (CS -> Finance -> WRITTEN_OFF + history), Finance Lead priority confirm, Sales comment, CM-Canada scope, no console errors | **21/21** |

Genie answers on the deployed app (through the app SP):

- *Which lines are older than 90 days in Canada?* -> 6 rows (UB-26-0006 Halifax Harbour Health 187 d, UB-26-0005 Ottawa
  Rideau General 151 d, UB-26-0004 Calgary Foothills 133 d, UB-26-0003 Vancouver Coastal 118 d, UB-26-0002 Montreal
  Saint-Laurent 104 d, UB-26-0001 Toronto Lakeshore 96 d). SQL: `SELECT line_id, customer_name, country_code, ageing_days,
  ageing_bucket, unused_qty, unused_value_usd, status FROM ...gold_unused_billing_line WHERE country_code = 'CA' AND
  is_open = true AND ageing_days > 90 ORDER BY ageing_days DESC`.
- *How many lines were flipped to LTC last month?* -> `lines_flipped_to_ltc = 6` (USD 31,927.74). SQL: `SELECT count(*)
  ... WHERE ltc_flip_flag = true AND ltc_flip_date >= add_months(date_trunc('MONTH', current_date()), -1) AND
  ltc_flip_date < date_trunc('MONTH', current_date())`.

Screenshots: `docs/screenshots/01-how-it-works.png` ... `15-country-manager-canada.png`.

## 7. Found and fixed

| # | Found | Fix |
|---|---|---|
| 1 | First deploy: startup retried with "query has 3 placeholders but 4 parameters" (seeded reply comment) | fixed the INSERT; the failed transaction had rolled back, so the retry seeded cleanly |
| 2 | Genie answer showed the query *description* (a restatement) when it came before the text attachment | prefer Genie's text answer; the description is shown only as "Genie's interpretation" |
| 3 | SQL guard would reject `EXTRACT(MONTH FROM col)` as an unknown table | `FROM` inside EXTRACT / TRIM / SUBSTRING / POSITION / OVERLAY is skipped; test added |
| 4 | Genie (build-time gold) and the app (live) disagreed on exposure after manual updates | `gold_line_workflow_status` now also publishes live `used_qty` and `open_exposure_usd`; Genie instructions point to it |
| 5 | Source pill showed amber "Synthetic" while a page was still loading | neutral "checking source..." state; e2e waits for the real source |
| 6 | Worklist filter selects stretched to full width (`w-full` beat `w-40`) | separate `compactCls` for inline controls |
| 7 | How It Works edge labels clipped on short edges | labels only on long edges |
| 8 | Data: the 90+ strategic-account lines were low value so no P1 appeared; two flip exceptions fell on one line | generator forces high-value SKA 90+ lines; exceptions separated |
| 9 | e2e Genie race: the first question's state reset cleared the second question | the test waits for the new turn before asking again |
| 10 | Expected values in two unit tests were wrong (USD 3k at a 90+ SKA = 70 = P2, SLA 20 d) | tests corrected - the rule was right |

## 8. Decisions and deviations

- **TypeScript 7.1.0-beta** instead of 7.0.x: the npm proxy serves no 7.0.x build today (only 7.1.0-beta / 7.1.1-rc).
- **No LLM agent**: the only AI surface is Genie (read-only Q&A), so the agentic write boundary is not needed; Genie
  turns are persisted in Lakebase and resumed by polling (no Agent Bricks runtime). Priority is a deterministic,
  explainable rule rather than a model, so the Finance Lead can audit every point.
- **View-as and maker-checker**: when an admin acts through View-as, the persona (email + role) is the identity
  compared by maker-checker, so one presenter can walk maker -> checker. Real users are compared by e-mail. History
  records the persona explicitly.
- **Medallion as SQL statements** (job with `spark.sql`, or the warehouse for the local bootstrap) instead of an SDP
  pipeline: <= 100 rows per table, one reproducible statement list, triggerable from the app.
- **Legacy comments** stay read-only in UC (`silver_business_comment`, cached in Lakebase) and are merged into each
  line's thread; new comments are written only to Lakebase.
- **Notifications are SIMULATED**: no Teams webhook or SMTP server exists; set `TEAMS_WEBHOOK_URL` or `SMTP_HOST`
  (+ `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`) in the app env to deliver for real.
- **Seeded actors** are the fictional people of the source data (no e-mail addresses anywhere in seeds); seed
  timestamps are relative to the seed time so the SLA / approval rules fire on real ages.
- **Ageing in the app is live** (days since invoice today); gold ageing is as of the build date (job schedule defined
  daily, PAUSED per the demo rules). On the build day they are identical.
