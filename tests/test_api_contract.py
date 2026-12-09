"""API contract with fakes: every read answers 200 (labelled synthetic) when Lakebase AND the warehouse are down;
writes fail loudly; identity, roles, View-as and country scope are enforced server-side."""
import pytest
from fastapi.testclient import TestClient

from backend import identity, lakebase, reader, store, warehouse
from backend.errors import StoreUnavailable

ADMIN = {"X-Forwarded-Email": "admin@example.com"}


def _down(*a, **k):
    raise StoreUnavailable("store down (test fake)")


class _DownCM:
    def __enter__(self):
        raise StoreUnavailable("store down (test fake)")

    def __exit__(self, *a):
        return False


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(lakebase, "query", _down)
    monkeypatch.setattr(lakebase, "execute", _down)
    monkeypatch.setattr(lakebase, "connection", lambda: _DownCM())
    monkeypatch.setattr(lakebase, "transaction", lambda: _DownCM())
    monkeypatch.setattr(warehouse, "run", _down)
    monkeypatch.setattr(identity, "_app_creator", lambda: "")
    reader.invalidate()
    store.invalidate_overlays()
    store.invalidate_policy()
    identity.invalidate()
    import app as app_module

    return TestClient(app_module.app)


READS = ["/api/lines", "/api/dashboard", "/api/countries", "/api/priority/review", "/api/approvals",
         "/api/notifications", "/api/data-model", "/api/genie/turns", "/api/history", "/api/directory",
         "/api/platform/resources", "/api/health", "/api/me", "/api/genie/space", "/api/admin/policy"]


@pytest.mark.parametrize("path", READS)
def test_reads_never_500_and_say_they_are_degraded(client, path):
    r = client.get(path, headers=ADMIN)
    assert r.status_code == 200, r.text
    body = r.json()
    if "source" in body and path not in ("/api/genie/space", "/api/platform/resources", "/api/health", "/api/me"):
        assert body["source"] == "synthetic", (path, body.get("source"))


def test_lines_come_from_the_labelled_snapshot(client):
    body = client.get("/api/lines", headers=ADMIN).json()
    assert body["count"] == 64 and body["source"] == "synthetic" and body["degraded_reason"]
    assert body["workflow_state"] == "unavailable"


def test_line_detail_renders_from_uc_snapshot(client):
    r = client.get("/api/lines/UB-26-0001", headers=ADMIN)
    assert r.status_code == 200 and r.json()["line"]["line_id"] == "UB-26-0001"
    assert r.json()["trace"]["so_lines"]


@pytest.mark.parametrize("method,path,body", [
    ("post", "/api/lines/UB-26-0001/comments", {"body": "hello"}),
    ("post", "/api/lines/UB-26-0001/status", {"status": "IN_PROGRESS"}),
    ("post", "/api/lines/UB-26-0001/resolve", {"resolution": "CREDIT_ISSUED", "note": "credit memo posted"}),
    ("post", "/api/lines/UB-26-0001/approval-request", {"request_type": "WRITE_OFF", "reason": "scrapped in theatre"}),
    ("post", "/api/approvals/1/decision", {"decision": "APPROVE"}),
    ("post", "/api/priority/UB-26-0001/decision", {"decision": "CONFIRM"}),
    ("post", "/api/admin/grants", {"email": "cs@example.com", "role": "CUSTOMER_SERVICE"}),
    ("post", "/api/genie/ask", {"question": "How many lines were flipped to LTC last month?"}),
])
def test_writes_fail_loudly_when_the_store_is_down(client, method, path, body):
    r = getattr(client, method)(path, json=body, headers=ADMIN)
    assert r.status_code == 503, (path, r.status_code, r.text)
    assert r.json()["code"] in ("store_unavailable", "genie_not_configured")


def test_validation_rejects_unknown_fields(client):
    r = client.post("/api/lines/UB-26-0001/comments", json={"body": "x", "author": "someone else"}, headers=ADMIN)
    assert r.status_code == 400 and r.json()["code"] == "validation"


def test_user_without_role_gets_403_on_data_but_can_see_who_they_are(client):
    who = {"X-Forwarded-Email": "nobody@example.com"}
    assert client.get("/api/lines", headers=who).status_code == 403
    me = client.get("/api/me", headers=who).json()
    assert me["roles"] == [] and me["is_admin"] is False


def test_view_as_is_ignored_for_non_admins(client):
    r = client.get("/api/lines", headers={"X-Forwarded-Email": "nobody@example.com", "X-View-As": "FINANCE_LEAD"})
    assert r.status_code == 403


def test_view_as_country_manager_is_scoped_server_side(client):
    h = {**ADMIN, "X-View-As": "COUNTRY_MANAGER:CA"}
    lines = client.get("/api/lines", headers=h).json()["lines"]
    assert lines and {l["country_code"] for l in lines} == {"CA"}
    us_line = next(l["line_id"] for l in client.get("/api/lines", headers=ADMIN).json()["lines"] if l["country_code"] == "US")
    assert client.get(f"/api/lines/{us_line}", headers=h).status_code == 404
    me = client.get("/api/me", headers=h).json()
    assert me["view_as"] == "COUNTRY_MANAGER" and me["countries"] == ["CA"] and me["actor"].endswith("(as COUNTRY_MANAGER)")


def test_persona_cannot_reach_admin_endpoints(client):
    assert client.get("/api/admin/users", headers={**ADMIN, "X-View-As": "FINANCE"}).status_code == 403


def test_sales_persona_cannot_approve_or_decide_priority(client):
    h = {**ADMIN, "X-View-As": "SALES"}
    assert client.post("/api/priority/UB-26-0001/decision", json={"decision": "CONFIRM"}, headers=h).status_code == 403
    assert client.post("/api/approvals/1/decision", json={"decision": "APPROVE"}, headers=h).status_code == 403


def test_missing_identity_on_apps_is_rejected(client, monkeypatch):
    from backend import config

    monkeypatch.setenv("DATABRICKS_APP_PORT", "8000")
    config.get_settings.cache_clear()
    try:
        assert client.get("/api/lines").status_code == 403
    finally:
        monkeypatch.delenv("DATABRICKS_APP_PORT")
        config.get_settings.cache_clear()


def test_unknown_api_route_is_404_json(client):
    r = client.get("/api/nope", headers=ADMIN)
    assert r.status_code == 404 and r.json()["code"] == "not_found"
