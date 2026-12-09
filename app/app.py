"""Unused Billing & LTC Flip Tracking (Stryker Use-Case-10) - FastAPI monolith served by Databricks Apps.

* /api/*   backend.api (reads never 5xx: an unexpected GET error answers 200 with a labelled synthetic envelope)
* /        the React build in ./static (/assets bundles, SPA catch-all registered AFTER every /api route)
* startup  background thread: Lakebase migrations as the app SP (it owns the schema) -> seed-if-empty -> priority
           recommendations -> publish the workflow state to UC -> notification sweep; the sweep repeats every 15 min.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from starlette.exceptions import HTTPException as StarletteHTTPException  # noqa: E402

from backend import api, lakebase  # noqa: E402
from backend.config import get_settings  # noqa: E402
from backend.errors import AppError  # noqa: E402

logging.basicConfig(level=os.environ.get("UC10_LOG_LEVEL", "INFO").upper(),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("uc10.app")
STATIC_DIR = APP_DIR / "static"
SWEEP_EVERY_S = 900


def _startup() -> None:
    from backend import notifications, publish, seed

    for delay in (0, 10, 30, 60, 120):
        time.sleep(delay)
        try:
            api.STARTUP.update(state="running", attempt_delay=delay)
            res = seed.startup()
            api.STARTUP.update(state="ok", result=res, at=time.strftime("%Y-%m-%dT%H:%M:%S"))
            log.info("startup ok: %s", res)
            break
        except Exception as exc:  # noqa: BLE001 - keep serving reads from the fallbacks and retry
            api.STARTUP.update(state="retrying", error=f"{type(exc).__name__}: {str(exc)[:300]}")
            log.warning("startup step failed (retrying): %s", exc, exc_info=True)
    else:
        return
    try:
        publish.publish_now()
    except Exception as exc:  # noqa: BLE001
        log.warning("initial publish failed: %s", exc)
    while True:
        try:
            api.STARTUP["last_sweep"] = notifications.sweep()
        except Exception as exc:  # noqa: BLE001
            log.warning("notification sweep failed: %s", exc)
        time.sleep(SWEEP_EVERY_S)


@asynccontextmanager
async def lifespan(_: FastAPI):
    if os.environ.get("UC10_SKIP_STARTUP", "").lower() not in ("1", "true"):
        threading.Thread(target=_startup, name="uc10-startup", daemon=True).start()
    yield
    lakebase.close()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="Unused Billing & LTC Flip Tracking", version=s.version, lifespan=lifespan,
                  docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")

    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(exc.body(), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        parts = []
        for e in exc.errors()[:5]:
            loc = ".".join(str(x) for x in e.get("loc", []) if x not in ("body", "query", "path"))
            parts.append(f"{loc}: {e.get('msg')}" if loc else str(e.get("msg")))
        return JSONResponse({"detail": "; ".join(parts) or "invalid request", "code": "validation"}, status_code=400)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse({"detail": str(exc.detail), "code": f"http_{exc.status_code}"}, status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        if request.method == "GET" and request.url.path.startswith("/api/"):
            return JSONResponse({"source": "synthetic", "as_of": None, "data": None,
                                 "degraded_reason": f"unexpected error ({type(exc).__name__})"}, status_code=200)
        return JSONResponse({"detail": f"unexpected error ({type(exc).__name__}: {str(exc)[:200]})", "code": "internal"},
                            status_code=500)

    @app.middleware("http")
    async def _invalidate_after_writes(request: Request, call_next):
        response = await call_next(request)
        if request.method != "GET" and request.url.path.startswith("/api/"):
            from backend import store

            store.invalidate_overlays()
        return response

    app.include_router(api.router)

    if (STATIC_DIR / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    def _api_404(rest: str) -> JSONResponse:
        return JSONResponse({"detail": f"no API route /api/{rest}", "code": "not_found"}, status_code=404)

    @app.get("/{full_path:path}", include_in_schema=False)
    def _spa(full_path: str):
        root = STATIC_DIR.resolve()
        if full_path:
            cand = (root / full_path).resolve()
            if cand.is_file() and root in cand.parents:
                return FileResponse(cand)
        index = root / "index.html"
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return HTMLResponse("<!doctype html><title>Unused Billing</title><h1>Unused Billing & LTC Flip Tracking</h1>"
                            "<p>The API is running (<a href='/api/health'>/api/health</a>); the UI build is missing.</p>")

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("DATABRICKS_APP_PORT") or os.environ.get("UC10_PORT") or "8000")
    uvicorn.run(app, host="0.0.0.0", port=port, workers=1, proxy_headers=True, forwarded_allow_ips="*",
                log_level=os.environ.get("UC10_LOG_LEVEL", "info").lower())
