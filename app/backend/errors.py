"""Typed errors. Writes fail loudly with these (400/403/404/409/503); reads never raise past the choke point."""
from __future__ import annotations


class AppError(Exception):
    status = 500
    code = "internal"

    def __init__(self, detail: str, code: str | None = None, extra: dict | None = None):
        super().__init__(detail)
        self.detail = detail
        if code:
            self.code = code
        self.extra = extra or {}

    def body(self) -> dict:
        return {"detail": self.detail, "code": self.code, **self.extra}


class BadRequest(AppError):
    status, code = 400, "bad_request"


class Forbidden(AppError):
    status, code = 403, "forbidden"


class NotFound(AppError):
    status, code = 404, "not_found"


class Conflict(AppError):
    status, code = 409, "conflict"


class StoreUnavailable(AppError):
    status, code = 503, "store_unavailable"
