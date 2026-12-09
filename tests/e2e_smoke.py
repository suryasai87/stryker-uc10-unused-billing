"""Playwright smoke + end-to-end workflow against the DEPLOYED app (real SSO via the OAuth bearer).

    uv run --no-project --python 3.11 --with playwright --index-url https://pypi-proxy.dev.databricks.com/simple/ \
        python tests/e2e_smoke.py

* every page renders (heading + source pill), no console errors / page errors from the app, screenshots in
  docs/screenshots/;
* Ask Genie: both required sample questions answered with non-empty rows + SQL;
* workflow 1 (maker-checker): as Customer Service request a write-off -> as Finance approve -> line WRITTEN_OFF and
  the change history carries the request, the approval and the status change (checked through the API);
* workflow 2: as Finance Lead confirm a recommended priority -> decision visible in the line's history;
* workflow 3: post a threaded comment on a line.
Exit code 0 only when every check passes.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "docs" / "screenshots"
SHOTS.mkdir(parents=True, exist_ok=True)
APP = sys.argv[1] if len(sys.argv) > 1 else "https://stryker-uc10-unused-billing-7474646946702553.aws.databricksapps.com"
HOST = urlparse(APP).netloc
TOKEN = json.loads(subprocess.check_output(["databricks", "auth", "token", "--profile",
                                            "fevm-serverless-stable-bico5u-oauth", "-o", "json"]))["access_token"]
AUTH = {"Authorization": f"Bearer {TOKEN}"}
HIDE_TOASTS = 'div[aria-live="polite"]{display:none!important}'
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")


def api(page, path: str, view_as: str | None = None) -> dict:
    h = dict(AUTH)
    if view_as:
        h["X-View-As"] = view_as
    r = page.request.get(APP + path, headers=h)
    return r.json()


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        ctx = browser.new_context(viewport={"width": 1600, "height": 1000})

        def add_bearer(route):
            if urlparse(route.request.url).netloc == HOST:
                route.continue_(headers={**route.request.headers, **AUTH})
            else:
                route.continue_()

        ctx.route("**/*", add_bearer)
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

        def on_console(msg):
            if msg.type == "error":
                loc = (msg.location or {}).get("url", "")
                if not loc or urlparse(loc).netloc == HOST:
                    errors.append(f"console: {msg.text[:200]}")

        page.on("console", on_console)

        def set_view_as(value: str) -> None:
            page.evaluate("v => { if (v) localStorage.setItem('uc10.viewAs', v); else localStorage.removeItem('uc10.viewAs'); }", value)

        page.goto(APP + "/", wait_until="domcontentloaded")
        set_view_as("")
        pages = [("01-how-it-works", "/", "How It Works"), ("02-dashboard", "/dashboard", "Management dashboard"),
                 ("03-worklist", "/lines", "Unused billing lines"), ("04-line-detail", "/lines/UB-26-0003", "UB-26-0003"),
                 ("05-priority-review", "/priority", "Priority review"), ("06-approvals", "/approvals", "Approvals"),
                 ("07-country-view", "/countries", "Country view"), ("08-country-canada", "/countries/CA", "Canada"),
                 ("09-ask-genie", "/genie", "Ask Genie"), ("10-notifications", "/notifications", "Notifications"),
                 ("11-data-model", "/data-model", "Data model"), ("12-admin", "/admin", "Admin & roles")]
        for shot, path, heading in pages:
            n0 = len(errors)
            page.goto(APP + path, wait_until="domcontentloaded")
            try:
                page.get_by_role("heading", level=1).filter(has_text=heading).first.wait_for(timeout=30000)
                page.get_by_test_id("source-pill").first.wait_for(timeout=30000)
                page.wait_for_function("() => [...document.querySelectorAll('[data-testid=source-pill]')].every(e => e.dataset.source !== 'loading')", timeout=45000)
                page.wait_for_timeout(1800)
                src = page.get_by_test_id("source-pill").first.get_attribute("data-source")
                page.screenshot(path=str(SHOTS / f"{shot}.png"), style=HIDE_TOASTS)
                check(f"page {path}", src != "synthetic" and len(errors) == n0, f"source={src} errors={errors[n0:]}")
            except Exception as exc:  # noqa: BLE001
                page.screenshot(path=str(SHOTS / f"{shot}-FAILED.png"))
                check(f"page {path}", False, f"{type(exc).__name__}: {str(exc)[:200]}")

        # ---- data model levels + export
        page.goto(APP + "/data-model", wait_until="domcontentloaded")
        page.get_by_test_id("erd-canvas").wait_for(timeout=30000)
        for lvl in ("Domains", "Entities", "Columns"):
            page.get_by_role("radio", name=lvl).click()
            page.wait_for_selector(f'[data-testid="erd-canvas"][data-level="{ {"Domains": "domain", "Entities": "entity", "Columns": "column"}[lvl] }"]', timeout=20000)
            page.wait_for_timeout(900)
        page.screenshot(path=str(SHOTS / "11b-data-model-columns.png"))
        page.get_by_test_id("erd-export-svg").click()
        page.get_by_test_id("erd-export-status").wait_for(timeout=20000)
        check("data model 4 levels + SVG export", "Downloaded" in page.get_by_test_id("erd-export-status").inner_text())

        # ---- Ask Genie: the two required questions through the UI
        page.goto(APP + "/genie", wait_until="domcontentloaded")
        page.get_by_label("Question").wait_for(timeout=30000)
        page.wait_for_timeout(2500)  # persisted turns load first
        for q in ("Which lines are older than 90 days in Canada?", "How many lines were flipped to LTC last month?"):
            turns = page.get_by_test_id("genie-turns").locator("section")
            before = turns.count()
            page.get_by_label("Question").fill(q)
            page.get_by_role("button", name="Ask").click()
            page.wait_for_function(f"document.querySelectorAll('[data-testid=genie-turns] > section').length > {before}", timeout=60000)
            card = turns.first  # newest first
            card.get_by_test_id("genie-answer").wait_for(timeout=180000)
            rows = card.get_by_test_id("genie-rows").locator("tbody tr").count()
            sql = card.get_by_test_id("genie-sql").text_content() if card.get_by_test_id("genie-sql").count() else ""
            check(f"genie UI: {q}", rows > 0 and "gold_unused_billing_line" in (sql or "") and q in card.inner_text(),
                  f"rows={rows} sql={(sql or '')[:90]}")
        page.screenshot(path=str(SHOTS / "09b-ask-genie-answers.png"), style=HIDE_TOASTS)

        # ---- workflow 1: CS requests a write-off, Finance approves (maker-checker)
        lines = api(page, "/api/lines")["lines"]
        cand = next(l for l in lines if l["status"] == "IN_PROGRESS" and not l["pending_approval"]
                    and 0 < l["unused_value_usd"] < 5000)
        lid = cand["line_id"]
        set_view_as("CUSTOMER_SERVICE")
        page.goto(APP + f"/lines/{lid}", wait_until="domcontentloaded")
        page.get_by_role("button", name="Request write-off").click()
        page.locator('textarea[name="reason"]').fill("Opened in theatre and not used; sterility broken so it cannot be returned (e2e)")
        page.get_by_role("button", name="Submit for approval").click()
        page.get_by_text("Write-off submitted for approval").wait_for(timeout=30000)
        v = api(page, f"/api/lines/{lid}")
        req = next(a for a in v["approvals"] if a["status"] == "PENDING")
        check("CS write-off request -> PENDING_APPROVAL", v["line"]["status"] == "PENDING_APPROVAL" and req["steps"] == ["FINANCE"],
              f"{lid} request #{req['id']} steps={req['steps']}")
        set_view_as("FINANCE")
        page.goto(APP + "/approvals", wait_until="domcontentloaded")
        card = page.get_by_test_id("approvals-list").locator("section").filter(has_text=f"#{req['id']} ").first
        card.get_by_role("button", name="Approve step 1").click()
        page.locator('textarea[name="note"]').fill("Approved - below materiality (e2e)")
        page.get_by_role("button", name="Confirm").click()
        page.get_by_text(f"Request #{req['id']} approved").wait_for(timeout=30000)
        page.screenshot(path=str(SHOTS / "13-approval-decided.png"), style=HIDE_TOASTS)
        set_view_as("")
        v = api(page, f"/api/lines/{lid}")
        acts = [h["action"] for h in v["history"]]
        check("Finance approval -> WRITTEN_OFF + history", v["line"]["status"] == "WRITTEN_OFF"
              and {"approval_requested", "approval_approve", "status"} <= set(acts), f"{lid} history={acts[:6]}")

        # ---- workflow 2: Finance Lead confirms a recommended priority
        set_view_as("FINANCE_LEAD")
        rv = api(page, "/api/priority/review", "FINANCE_LEAD")
        target = next(l for l in rv["lines"] if l["priority"]["review"] == "PENDING_REVIEW")
        page.goto(APP + f"/lines/{target['line_id']}", wait_until="domcontentloaded")
        page.get_by_role("button", name=f"Confirm {target['priority']['recommended']}").click()
        page.get_by_text(f"{target['line_id']}: {target['priority']['recommended']} confirmed").wait_for(timeout=30000)
        v = api(page, f"/api/lines/{target['line_id']}")
        check("Finance Lead confirms priority", v["line"]["priority"]["review"] == "CONFIRMED"
              and any(h["action"] == "priority_confirmed" for h in v["history"]), target["line_id"])

        # ---- workflow 3: threaded comment
        set_view_as("SALES")
        page.goto(APP + f"/lines/{target['line_id']}", wait_until="domcontentloaded")
        page.get_by_label("New comment").fill("Rep visited the hospital: units are on the shelf, customer prefers an LTC flip (e2e)")
        page.get_by_role("button", name="Post comment").click()
        page.get_by_text("customer prefers an LTC flip (e2e)").first.wait_for(timeout=30000)
        page.screenshot(path=str(SHOTS / "14-line-comment.png"), style=HIDE_TOASTS)
        check("Sales posts a comment", True)

        # ---- country scope through the UI
        set_view_as("COUNTRY_MANAGER:CA")
        page.goto(APP + "/lines", wait_until="domcontentloaded")
        page.get_by_test_id("lines-table").wait_for(timeout=30000)
        countries = set(page.locator('[data-testid="lines-table"] tbody tr td:nth-child(3) div.text-ui-xs').all_inner_texts())
        page.screenshot(path=str(SHOTS / "15-country-manager-canada.png"), style=HIDE_TOASTS)
        check("Country Manager CA sees only CA", bool(countries) and all(c.startswith("CA") for c in countries), str(sorted(countries))[:120])
        set_view_as("")
        check("no console / page errors from the app", not errors, "; ".join(errors[:5]))
        browser.close()
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
