from datetime import date

import pytest

from backend.rules import (DEFAULT_POLICY, ageing_bucket, approval_steps, merged_policy, score_line, sla,
                           validate_policy)


@pytest.mark.parametrize("days,bucket", [(0, "0-30"), (30, "0-30"), (31, "31-60"), (60, "31-60"), (61, "61-90"),
                                         (90, "61-90"), (91, "90+"), (400, "90+")])
def test_ageing_bucket_edges(days, bucket):
    assert ageing_bucket(days) == bucket


def test_high_value_long_outstanding_strategic_key_account_is_p1():
    s = score_line({"unused_value_usd": 35000, "ageing_bucket": "90+", "customer_type": "Strategic Key Account"}, DEFAULT_POLICY)
    assert s["priority"] == "P1" and s["score"] == 30 + 35 + 25
    assert [f["points"] for f in s["factors"]] == [30, 35, 25]
    assert "Strategic Key Account" in s["explanation"]


def test_small_recent_standard_line_is_p4():
    s = score_line({"unused_value_usd": 400, "ageing_bucket": "0-30", "customer_type": "Standard"}, DEFAULT_POLICY)
    assert s["priority"] == "P4" and s["score"] == 15


def test_each_factor_moves_the_score_monotonically():
    base = {"unused_value_usd": 3000, "ageing_bucket": "31-60", "customer_type": "Key Account"}
    s0 = score_line(base, DEFAULT_POLICY)["score"]
    assert score_line({**base, "unused_value_usd": 30000}, DEFAULT_POLICY)["score"] > s0
    assert score_line({**base, "ageing_bucket": "90+"}, DEFAULT_POLICY)["score"] > s0
    assert score_line({**base, "customer_type": "Strategic Key Account"}, DEFAULT_POLICY)["score"] > s0


def test_policy_validation_rejects_bad_documents():
    assert validate_policy({}) == []
    assert validate_policy({"approval": {"finance_max_usd": 30000, "finance_lead_max_usd": 25000}})
    assert validate_policy({"priority_bands": [[75, "P1"], [55, "P2"], [35, "P3"]]})
    assert validate_policy({"value_bands_usd": [[1000, 10], [5000, 20], [0, 5]]})
    assert validate_policy({"sla_days": {"P1": 0, "P2": 20, "P3": 30, "P4": 45}})
    assert validate_policy({"customer_type_points": {"Strategic Key Account": 60, "Key Account": 15, "Standard": 5}})


def test_merged_policy_keeps_defaults_for_partial_docs():
    p = merged_policy({"sla_days": {"P1": 5}})
    assert p["sla_days"] == {"P1": 5, "P2": 20, "P3": 30, "P4": 45}
    assert p["approval"] == DEFAULT_POLICY["approval"]


def test_sla_from_flag_date_and_priority():
    s = sla(date(2026, 11, 1), "P1", DEFAULT_POLICY, date(2026, 11, 20), True)
    assert s["due_date"] == "2026-11-11" and s["breached"] and s["days_past_due"] == 9
    s = sla(date(2026, 11, 1), "P4", DEFAULT_POLICY, date(2026, 11, 20), True)
    assert not s["breached"] and s["days_to_due"] == 26
    assert not sla(date(2026, 1, 1), "P1", DEFAULT_POLICY, date(2026, 11, 20), False)["breached"]


@pytest.mark.parametrize("rtype,amount,steps", [
    ("WRITE_OFF", 4999.99, ["FINANCE"]),
    ("WRITE_OFF", 5000, ["FINANCE_LEAD"]),
    ("WRITE_OFF", 24999, ["FINANCE_LEAD"]),
    ("WRITE_OFF", 25000, ["FINANCE_LEAD", "COUNTRY_MANAGER"]),
    ("RECLASSIFICATION", 100, ["FINANCE_LEAD"]),
    ("RECLASSIFICATION", 40000, ["FINANCE_LEAD", "COUNTRY_MANAGER"]),
    ("MANUAL_ADJUSTMENT", 9000, ["FINANCE_LEAD"]),
])
def test_approval_routing_thresholds(rtype, amount, steps):
    assert approval_steps(rtype, amount, DEFAULT_POLICY) == steps
