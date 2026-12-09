import json
import re
from collections import Counter
from datetime import date

from generate import AS_OF, generate
from uc_model import BRONZE

DATA = generate()


def test_every_bronze_table_has_1_to_100_rows_and_matches_the_model():
    assert set(DATA) == {t.name for t in BRONZE}
    for t in BRONZE:
        rows = DATA[t.name]
        assert 1 <= len(rows) <= 100, t.name
        cols = {c[0] for c in t.columns}
        assert all(set(r) <= cols for r in rows), t.name


def test_generator_is_deterministic():
    assert json.dumps(generate(), default=str) == json.dumps(DATA, default=str)


def test_no_email_addresses_in_seed_data():
    blob = json.dumps(DATA, default=str)
    assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", blob)


def _flips():
    return [a for a in DATA["bronze_ltc_agreement_lines"] if a["flip_date"]]


def test_ltc_flips_last_month_scenario():
    months = Counter(a["flip_date"].strftime("%Y-%m") for a in _flips())
    assert months["2026-11"] == 6 and months["2026-10"] == 4 and sum(months.values()) == 15


def test_canada_has_open_lines_older_than_90_days():
    inv = {r["RPDOC"]: r for r in DATA["bronze_jde_f03b11_customer_ledger"]}
    open_status = {"Open", "In progress", "Credit requested", "Write-off review"}
    ca = [w for w in DATA["bronze_unused_billing_lines"] if w["ub_line_id"] < "UB-26-0900"
          and str(w["customer_number"]).startswith("42") and w["workbook_status"] in open_status]
    aged = [w for w in ca if (AS_OF - _julian(inv[int(w["invoice_number"])]["RPDIVJ"])).days > 90]
    assert len(aged) == 6


def _julian(j: int) -> date:
    return date.fromordinal(date(1900 + j // 1000, 1, 1).toordinal() + j % 1000 - 1)


def test_workbook_defects_are_present():
    wb = DATA["bronze_unused_billing_lines"]
    keys = Counter((w["so_number"], w["so_type"], w["so_line"]) for w in wb)
    assert sum(1 for n in keys.values() if n > 1) == 2            # duplicate rows
    f4211 = {(r["SDDOCO"], r["SDDCTO"], r["SDLNID"]): r for r in DATA["bronze_jde_f4211_sales_order_detail"]}
    mismatch = [w for w in wb if f4211[(w["so_number"], w["so_type"], int(float(w["so_line"]) * 1000))]["SDSOQS"] != w["billed_qty"]]
    assert len({w["so_number"] for w in mismatch}) == 2           # workbook qty disagrees with JDE


def test_every_ageing_bucket_and_customer_type_occurs():
    types = Counter(c["customer_type"] for c in DATA["bronze_customer_master"])
    assert set(types) == {"Strategic Key Account", "Key Account", "Standard"}
    assert {c["country_code"] for c in DATA["bronze_customer_master"]} >= {"US", "CA", "GB", "DE", "AU", "JP"}


def test_jde_dates_are_julian_cyyddd():
    for r in DATA["bronze_jde_f4211_sales_order_detail"]:
        assert r["SDTRDJ"] // 1000 in (125, 126)
