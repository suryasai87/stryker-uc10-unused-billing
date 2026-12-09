"""Pure domain logic: the live line view, maker-checker eligibility, notification rule selection, identity."""
from datetime import date

import pytest

from backend.approvals import _can_decide
from backend.identity import Identity, parse_view_as
from backend.errors import BadRequest
from backend.notifications import select_rule
from backend.rules import DEFAULT_POLICY
from backend.workflow import build_view

G = {"line_id": "UB-1", "status": "OPEN", "billed_qty": 4, "used_qty": 1, "unit_price": 1000.0, "usd_rate": 1.0,
     "invoice_date": "2026-08-01", "customer_type": "Strategic Key Account", "country_code": "CA",
     "flagged_date": "2026-08-05", "owner": "Marie Tremblay", "open_action": "Call", "dq_flags": None}


def view(st=None, dec=None, today=date(2026, 12, 9)):
    return build_view(G, st, None, dec, None, (0, None), DEFAULT_POLICY, 1, today)


def test_view_computes_unused_exposure_ageing_and_priority():
    v = view()
    assert v["unused_qty"] == 3 and v["unused_value_usd"] == 3000 and v["open_exposure_usd"] == 3000
    assert v["ageing_days"] == 130 and v["ageing_bucket"] == "90+"
    assert v["priority"]["recommended"] == "P2" and v["priority"]["score"] == 70 and v["priority"]["review"] == "PENDING_REVIEW"
    assert v["sla"]["breached"] and v["sla"]["due_date"] == "2026-08-25"


def test_overlay_status_and_used_qty_override_win():
    v = view(st={"status": "RESOLVED", "used_qty_override": 4, "flagged_date": date(2026, 8, 5), "version": 3})
    assert v["status"] == "RESOLVED" and not v["is_open"] and v["open_exposure_usd"] == 0
    assert v["unused_qty"] == 0 and v["used_qty_overridden"] and v["priority"] is None and v["version"] == 3


def test_confirmed_priority_is_in_force_and_drift_detected():
    dec = {"final_priority": "P3", "decision": "OVERRIDDEN", "decided_by": "FL", "decided_at": None, "reason": "r",
           "recommended_priority": "P1"}
    p = view(dec=dec)["priority"]
    assert p["effective"] == "P3" and p["review"] == "OVERRIDDEN" and p["drift"] is True
    assert view(dec=dec)["sla"]["sla_days"] == DEFAULT_POLICY["sla_days"]["P3"]


def _req(**kw):
    base = {"status": "PENDING", "steps": ["FINANCE_LEAD", "COUNTRY_MANAGER"], "current_step": 0, "decisions": [],
            "payload": {"maker_key": "maker@example.com", "country_code": "CA"}}
    base.update(kw)
    return base


def test_maker_cannot_approve_own_request():
    maker = Identity("maker@example.com", {"FINANCE_LEAD"})
    assert "maker-checker" in _can_decide(maker, _req(), {"country_code": "CA"})
    assert _can_decide(Identity("fl@example.com", {"FINANCE_LEAD"}), _req(), {"country_code": "CA"}) is None


def test_step_role_and_country_scope_are_enforced():
    step2 = _req(current_step=1, decisions=[{"by_key": "fl@example.com"}])
    assert "Country Manager" in _can_decide(Identity("fin@example.com", {"FINANCE"}), step2, {"country_code": "CA"})
    assert "Country Manager of CA" in _can_decide(Identity("cm@example.com", {"COUNTRY_MANAGER"}, ["US"]), step2, {"country_code": "CA"})
    assert _can_decide(Identity("cm@example.com", {"COUNTRY_MANAGER"}, ["CA"]), step2, {"country_code": "CA"}) is None
    assert "earlier step" in _can_decide(Identity("fl@example.com", {"ADMIN"}), step2, {"country_code": "CA"})


def test_view_as_personas_are_distinct_identities_for_maker_checker():
    a = Identity("admin@example.com", {"CUSTOMER_SERVICE"}, view_as="CUSTOMER_SERVICE")
    b = Identity("admin@example.com", {"FINANCE_LEAD"}, view_as="FINANCE_LEAD")
    assert a.sod_key != b.sod_key and Identity("admin@example.com").sod_key == "admin@example.com"


def test_parse_view_as():
    assert parse_view_as("COUNTRY_MANAGER:CA,US") == ("COUNTRY_MANAGER", ["CA", "US"])
    assert parse_view_as("COUNTRY_MANAGER") == ("COUNTRY_MANAGER", ["CA"])
    assert parse_view_as("") is None
    with pytest.raises(BadRequest):
        parse_view_as("CEO")
    with pytest.raises(BadRequest):
        parse_view_as("COUNTRY_MANAGER:XX")


def test_select_rule_picks_highest_level_reached():
    rules = [{"rule_id": "R1", "level": 1, "threshold_days": 0, "active": True},
             {"rule_id": "R2", "level": 2, "threshold_days": 7, "active": True},
             {"rule_id": "R3", "level": 3, "threshold_days": 21, "active": False}]
    assert select_rule(rules, 3)["rule_id"] == "R1"
    assert select_rule(rules, 8)["rule_id"] == "R2"
    assert select_rule(rules, 30)["rule_id"] == "R2"   # R3 is paused
    assert select_rule(rules, -1) is None
