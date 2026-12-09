"""Who is calling, which roles they hold, which countries they may see - enforced server-side on every request.

* Identity = the X-Forwarded-Email header Databricks Apps injects (locally: UC10_LOCAL_USER or the CLI user).
* Roles = grants in Lakebase app_user_role. Bootstrap admins (BOOTSTRAP_ADMINS, set at deploy time from the CLI's
  current user, plus the app's creator) are admins even before any grant exists - never a literal in code.
* View-as (admins only): header X-View-As "ROLE" or "COUNTRY_MANAGER:CA,US" makes the admin act as that persona;
  the actor is then recorded as "<email> (as ROLE)" and maker-checker compares that persona identity.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field

from fastapi import Request

from . import lakebase
from .config import get_settings, workspace_client
from .errors import BadRequest, Forbidden
from .pg_model import ROLES

log = logging.getLogger("uc10.identity")

COUNTRIES = ("US", "CA", "GB", "DE", "AU", "JP")
ROLE_LABEL = {"CUSTOMER_SERVICE": "Customer Service", "FINANCE": "Finance", "FINANCE_LEAD": "Finance Lead",
              "SALES": "Sales", "COUNTRY_MANAGER": "Country Manager", "ADMIN": "Admin"}

PERMISSIONS: dict[str, set[str]] = {
    "line.read": set(ROLES),
    "line.comment": set(ROLES),
    "line.assign": {"CUSTOMER_SERVICE", "FINANCE_LEAD", "COUNTRY_MANAGER", "ADMIN"},
    "line.status": {"CUSTOMER_SERVICE", "FINANCE", "FINANCE_LEAD", "COUNTRY_MANAGER", "ADMIN"},
    "line.resolve": {"CUSTOMER_SERVICE", "FINANCE", "FINANCE_LEAD", "ADMIN"},
    "line.flip": {"CUSTOMER_SERVICE", "FINANCE_LEAD", "ADMIN"},
    "line.manual_update": {"CUSTOMER_SERVICE", "FINANCE", "FINANCE_LEAD", "ADMIN"},
    "approval.request": {"CUSTOMER_SERVICE", "FINANCE", "FINANCE_LEAD", "COUNTRY_MANAGER", "ADMIN"},
    "approval.decide": {"FINANCE", "FINANCE_LEAD", "COUNTRY_MANAGER", "ADMIN"},
    "priority.decide": {"FINANCE_LEAD", "ADMIN"},
    "priority.recompute": {"FINANCE_LEAD", "ADMIN"},
    "notify.sweep": {"FINANCE_LEAD", "ADMIN"},
    "admin": {"ADMIN"},
}
ROLE_ORDER = ("ADMIN", "FINANCE_LEAD", "COUNTRY_MANAGER", "FINANCE", "CUSTOMER_SERVICE", "SALES")


@dataclass
class Identity:
    email: str
    roles: set[str] = field(default_factory=set)
    countries: list[str] = field(default_factory=list)   # [] = every country
    is_admin: bool = False                                # the real user is an admin (may use View-as / Admin)
    view_as: str | None = None
    bootstrap: bool = False

    @property
    def actor(self) -> str:
        return f"{self.email} (as {self.view_as})" if self.view_as else self.email

    @property
    def sod_key(self) -> str:
        """Identity compared by maker-checker: the persona when an admin demos through View-as."""
        return f"{self.email}|{self.view_as}" if self.view_as else self.email

    @property
    def primary_role(self) -> str:
        return next((r for r in ROLE_ORDER if r in self.roles), "NONE")

    def can(self, action: str) -> bool:
        return bool(self.roles & PERMISSIONS.get(action, set()))

    def require(self, action: str) -> None:
        if not self.can(action):
            raise Forbidden(f"{ROLE_LABEL.get(self.primary_role, 'Your role')} may not perform '{action}'",
                            code="forbidden_role")

    def sees(self, country: str | None) -> bool:
        return not self.countries or (country or "") in self.countries

    def public(self) -> dict:
        return {"email": self.email, "actor": self.actor, "roles": sorted(self.roles), "primary_role": self.primary_role,
                "role_label": ROLE_LABEL.get(self.primary_role, "No access"), "countries": self.countries,
                "is_admin": self.is_admin, "view_as": self.view_as, "bootstrap_admin": self.bootstrap,
                "permissions": sorted(a for a in PERMISSIONS if self.can(a))}


_creator: dict[str, str] = {}
_grant_cache: dict[str, tuple[float, list[dict]]] = {}
_lock = threading.Lock()


def _app_creator() -> str:
    s = get_settings()
    if "v" in _creator:
        return _creator["v"]
    val = ""
    if s.on_apps:
        try:
            val = (workspace_client().apps.get(s.app_name).creator or "").lower()
        except Exception:  # noqa: BLE001 - the SP may not be allowed to read its own app; BOOTSTRAP_ADMINS covers it
            val = ""
    _creator["v"] = val
    return val


def bootstrap_admins() -> set[str]:
    out = set(get_settings().bootstrap_admins)
    c = _app_creator()
    if c and "@" in c:
        out.add(c)
    return out


def local_user() -> str:
    if os.environ.get("UC10_LOCAL_USER"):
        return os.environ["UC10_LOCAL_USER"].lower()
    try:
        return (workspace_client().current_user.me().user_name or "").lower()
    except Exception:  # noqa: BLE001
        return ""


def grants_for(email: str) -> list[dict]:
    now = time.time()
    with _lock:
        hit = _grant_cache.get(email)
        if hit and now - hit[0] < 10:
            return hit[1]
    try:
        rows = lakebase.query("SELECT role, countries FROM app_user_role WHERE email = %s", (email,))
    except Exception:  # noqa: BLE001 - store down: fall back to bootstrap admins only
        rows = []
    with _lock:
        _grant_cache[email] = (now, rows)
    return rows


def invalidate(email: str | None = None) -> None:
    with _lock:
        if email:
            _grant_cache.pop(email, None)
        else:
            _grant_cache.clear()


def parse_view_as(raw: str | None) -> tuple[str, list[str]] | None:
    if not raw or raw.strip().lower() in ("", "none", "off"):
        return None
    role, _, cc = raw.strip().upper().partition(":")
    if role not in ROLES:
        raise BadRequest(f"unknown view-as role {role}")
    countries = [c for c in (x.strip() for x in cc.split(",")) if c]
    bad = [c for c in countries if c not in COUNTRIES]
    if bad:
        raise BadRequest(f"unknown countries {bad}")
    if role == "COUNTRY_MANAGER" and not countries:
        countries = ["CA"]
    return role, countries


def resolve(email: str, view_as_header: str | None = None) -> Identity:
    email = (email or "").strip().lower()
    boot = email in bootstrap_admins()
    roles: set[str] = set()
    countries: set[str] = set()
    scoped_all = False
    for g in grants_for(email):
        roles.add(g["role"])
        cs = list(g.get("countries") or [])
        if cs:
            countries.update(cs)
        else:
            scoped_all = True
    if boot:
        roles.add("ADMIN")
        scoped_all = True
    is_admin = "ADMIN" in roles
    ident = Identity(email=email, roles=roles, countries=[] if (scoped_all or not countries) else sorted(countries),
                     is_admin=is_admin, bootstrap=boot)
    va = parse_view_as(view_as_header)
    if va and is_admin:
        role, cs = va
        ident.view_as, ident.roles, ident.countries = role, {role}, cs
    return ident


def from_request(request: Request) -> Identity:
    email = request.headers.get("x-forwarded-email") or request.headers.get("x-forwarded-user") or ""
    if not email and not get_settings().on_apps:
        email = local_user()
    if not email or "@" not in email:
        raise Forbidden("no signed-in user (X-Forwarded-Email missing)", code="no_identity")
    return resolve(email, request.headers.get("x-view-as"))


def require_any_role(ident: Identity) -> None:
    if not ident.roles:
        raise Forbidden("You have no role in this app yet - ask an admin to grant one.", code="no_role")
