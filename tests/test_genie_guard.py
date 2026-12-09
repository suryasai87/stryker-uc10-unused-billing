import pytest

from backend.errors import BadRequest
from backend.genie import guard, scope_sql

T = "`serverless_stable_bico5u_catalog`.`stryker_uc10_unused_billing`.`gold_unused_billing_line`"
W = "serverless_stable_bico5u_catalog.stryker_uc10_unused_billing.gold_line_workflow_status"


def test_accepts_genie_style_selects():
    guard(f"SELECT line_id FROM {T} WHERE country_code = 'CA' AND ageing_days > 90 ORDER BY ageing_days DESC")
    guard(f"WITH x AS (SELECT * FROM {T}) SELECT count(*) FROM x")
    guard(f"SELECT EXTRACT(MONTH FROM ltc_flip_date) m, count(*) FROM {T} GROUP BY 1;")
    guard(f"SELECT w.line_id FROM {W} w JOIN {T} l ON l.line_id = w.line_id")


@pytest.mark.parametrize("sql", [
    f"DROP TABLE {T}",
    f"SELECT 1 FROM {T}; DELETE FROM {T}",
    f"INSERT INTO {T} SELECT * FROM {T}",
    "SELECT * FROM system.access.audit",
    "SELECT * FROM serverless_stable_bico5u_catalog.stryker_uc06_tender_planning.gold_x",
    "SELECT * FROM read_files('/Volumes/x')",
    f"UPDATE {T} SET status = 'OPEN'",
    "SELECT * FROM some_bare_table",
])
def test_rejects_anything_else(sql):
    with pytest.raises(BadRequest):
        guard(sql)


def test_keywords_inside_string_literals_are_fine():
    guard(f"SELECT line_id FROM {T} WHERE reason_text = 'please delete; drop it'")


def test_scope_rewrite_wraps_every_gold_reference():
    sql = f"SELECT l.line_id FROM {T} l JOIN {W} AS w ON w.line_id = l.line_id WHERE l.is_open"
    out = scope_sql(sql, ["CA"])
    assert out.count("WHERE country_code IN ('CA')") == 2
    assert ") AS l JOIN" in out and ") AS w ON" in out
    guard(out)


def test_scope_rewrite_without_alias_keeps_table_name_as_alias():
    out = scope_sql(f"SELECT count(*) FROM {T} WHERE ltc_flip_flag GROUP BY country_code", ["CA", "US"])
    assert "WHERE country_code IN ('CA', 'US')) AS gold_unused_billing_line WHERE ltc_flip_flag" in out


def test_no_scope_means_no_rewrite():
    sql = f"SELECT * FROM {T}"
    assert scope_sql(sql, []) == sql
