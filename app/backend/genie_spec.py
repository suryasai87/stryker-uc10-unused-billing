"""Definition of the stryker-uc10-unused-billing Genie space (used by scripts/create_genie_space.py and the app).

Example SQL here is verified against the warehouse before the space is created (the script runs every statement).
Table / column descriptions come from the Unity Catalog COMMENTs written by the build (uc_model.py).
"""
from __future__ import annotations

SPACE_TITLE = "stryker-uc10-unused-billing - Unused Billing & LTC Flips"
SPACE_DESCRIPTION = ("Ask in plain English about unused billing lines (billed vs used quantity and value), ageing "
                     "buckets, financial exposure by customer and country, LTC (Long-Term Consignment) flips and the "
                     "live workflow status published by the Unused Billing & LTC Flip Tracking app. Synthetic data.")

GENIE_TABLES = ["gold_unused_billing_line", "gold_customer_exposure", "gold_country_exposure", "gold_ltc_flip_monthly",
                "gold_line_workflow_status"]

SAMPLE_QUESTIONS = [
    "Which lines are older than 90 days in Canada?",
    "How many lines were flipped to LTC last month?",
    "What is the open unused billing exposure by country and ageing bucket?",
    "Which strategic key accounts have the highest open exposure?",
    "Show LTC flips by month and country",
    "Which open lines are past their SLA and who owns them?",
]

INSTRUCTIONS = [
    "This space tracks unused billing: sales-order lines billed to hospitals where the billed quantity exceeds the used quantity. The main table is gold_unused_billing_line (one row per unused billing line).",
    "Ageing is the number of days since invoice_date (column ageing_days); ageing buckets in column ageing_bucket are exactly '0-30', '31-60', '61-90' and '90+'. 'Older than 90 days' means ageing_days > 90 (ageing_bucket = '90+').",
    "When a question is about ageing, overdue or outstanding lines, 'lines' means open (unresolved) lines: is_open = true, i.e. status OPEN, IN_PROGRESS, PENDING_CREDIT or PENDING_APPROVAL. Closed statuses are FLIPPED_TO_LTC, RESOLVED, WRITTEN_OFF, RECLASSIFIED.",
    "Countries are ISO codes in country_code: US = United States, CA = Canada, GB = United Kingdom, DE = Germany, AU = Australia, JP = Japan. Filter on country_code (for example Canada -> country_code = 'CA').",
    "'Last month' means the previous full calendar month relative to today: date >= add_months(date_trunc('MONTH', current_date()), -1) AND date < date_trunc('MONTH', current_date()). 'This month' starts at date_trunc('MONTH', current_date()).",
    "An LTC flip means the unused quantity of a billed line was converted into Long-Term Consignment stock kept at the customer under an LTC agreement, instead of being credited and returned. A line is flipped when ltc_flip_flag = true; ltc_flip_date is the date of the flip. Count flipped lines with count(*) on gold_unused_billing_line filtered on ltc_flip_date.",
    "Money: always use the USD columns (unused_value_usd, open_exposure_usd, billed_value_usd); open_exposure_usd is the unused value of unresolved lines and is 0 for closed lines. Customer types are 'Strategic Key Account', 'Key Account' and 'Standard'.",
    "For the CURRENT workflow status, owner, priority, SLA or live exposure of a line use gold_line_workflow_status (published live by the app: status, is_open, owner, confirmed_priority, sla_breached, used_qty, open_exposure_usd) joined to gold_unused_billing_line on line_id; gold_unused_billing_line holds the facts at build time. Priority P1 is the highest; confirmed_priority is the Finance Lead decision, recommended_priority the rule.",
    "When listing lines show line_id, customer_name, country_code, ageing_days, ageing_bucket, unused_qty, unused_value_usd and status, ordered by ageing_days descending.",
]


def example_sqls(fq: str) -> list[tuple[str, str]]:
    """(question, verified SQL) pairs; fq = fully qualified schema `catalog`.`schema`."""
    t = f"{fq}.gold_unused_billing_line"
    return [
        ("Which lines are older than 90 days in Canada?",
         f"SELECT line_id, customer_name, customer_type, country_code, ageing_days, ageing_bucket, unused_qty, "
         f"unused_value_usd, status FROM {t} WHERE country_code = 'CA' AND is_open AND ageing_days > 90 "
         f"ORDER BY ageing_days DESC"),
        ("How many lines were flipped to LTC last month?",
         f"SELECT count(*) AS lines_flipped_to_ltc, round(sum(unused_value_usd), 2) AS flipped_value_usd FROM {t} "
         f"WHERE ltc_flip_flag AND ltc_flip_date >= add_months(date_trunc('MONTH', current_date()), -1) "
         f"AND ltc_flip_date < date_trunc('MONTH', current_date())"),
        ("What is the open unused billing exposure by country and ageing bucket?",
         f"SELECT country_code, ageing_bucket, count(*) AS open_lines, round(sum(open_exposure_usd), 2) AS open_exposure_usd "
         f"FROM {t} WHERE is_open GROUP BY country_code, ageing_bucket, ageing_bucket_rank "
         f"ORDER BY country_code, ageing_bucket_rank"),
        ("Which open lines are past their SLA and who owns them?",
         f"SELECT w.line_id, l.customer_name, l.country_code, w.owner, w.status, w.confirmed_priority, "
         f"w.recommended_priority, w.sla_due_date, l.unused_value_usd FROM {fq}.gold_line_workflow_status w "
         f"JOIN {t} l ON l.line_id = w.line_id WHERE w.is_open AND w.sla_breached ORDER BY w.sla_due_date"),
    ]


COLUMN_CONFIGS = {
    "gold_unused_billing_line": [
        {"column_name": "country_code", "enable_entity_matching": True, "enable_format_assistance": True,
         "synonyms": ["country", "market"]},
        {"column_name": "country_name", "enable_entity_matching": True, "enable_format_assistance": True},
        {"column_name": "customer_type", "enable_entity_matching": True, "enable_format_assistance": True,
         "synonyms": ["segment", "account type", "key account"]},
        {"column_name": "ageing_bucket", "enable_entity_matching": True, "enable_format_assistance": True,
         "synonyms": ["aging bucket", "age band"]},
        {"column_name": "status", "enable_entity_matching": True, "enable_format_assistance": True},
        {"column_name": "customer_name", "enable_entity_matching": True, "synonyms": ["customer", "hospital", "account"]},
        {"column_name": "ltc_flip_flag", "synonyms": ["flipped to LTC", "LTC flip", "long-term consignment"]},
        {"column_name": "ageing_days", "synonyms": ["age", "days outstanding", "aging"]},
        {"column_name": "open_exposure_usd", "synonyms": ["exposure", "financial exposure", "outstanding value"]},
    ],
    "gold_line_workflow_status": [
        {"column_name": "status", "enable_entity_matching": True, "enable_format_assistance": True},
        {"column_name": "confirmed_priority", "enable_format_assistance": True, "synonyms": ["priority"]},
    ],
}
