"""In-app access administration: role grants with country scope, audit of every grant/revoke, last-admin guard."""
from __future__ import annotations

import re

from . import identity, lakebase, store
from .errors import BadRequest, Conflict, NotFound
from .identity import COUNTRIES, Identity, bootstrap_admins
from .pg_model import ROLES

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def ensure_bootstrap_admins() -> int:
    """Record the deploy-time admins as ADMIN grants (audited once) so they show up and the last-admin guard works."""
    n = 0
    with lakebase.transaction() as conn:
        for email in sorted(bootstrap_admins()):
            row = conn.execute("INSERT INTO app_user_role (email, role, countries, granted_by) VALUES (%s,'ADMIN','{}','bootstrap')"
                               " ON CONFLICT (email, role) DO NOTHING RETURNING id", (email,)).fetchone()
            if row:
                conn.execute("INSERT INTO role_audit (actor, action, email, role, reason) VALUES "
                             "('bootstrap','BOOTSTRAP',%s,'ADMIN','deploy-time admin (BOOTSTRAP_ADMINS / app creator)')", (email,))
                n += 1
    identity.invalidate()
    return n


def listing() -> dict:
    grants = lakebase.query("SELECT * FROM app_user_role ORDER BY email, role")
    audit = lakebase.query("SELECT * FROM role_audit ORDER BY at DESC, id DESC LIMIT 50")
    users: dict[str, dict] = {}
    for g in grants:
        u = users.setdefault(g["email"], {"email": g["email"], "display_name": g["display_name"], "grants": []})
        u["grants"].append({"id": g["id"], "role": g["role"], "countries": list(g["countries"] or []),
                            "granted_by": g["granted_by"], "granted_at": g["granted_at"].isoformat()})
    return {"users": list(users.values()), "audit": [{**a, "at": a["at"].isoformat(), "countries": list(a["countries"] or [])}
                                                     for a in audit],
            "roles": list(ROLES), "countries": list(COUNTRIES), "bootstrap_admins": sorted(bootstrap_admins())}


def grant(ident: Identity, email: str, role: str, countries: list[str] | None, reason: str | None,
          display_name: str | None = None) -> dict:
    ident.require("admin")
    email = (email or "").strip().lower()
    if not _EMAIL.match(email):
        raise BadRequest("a valid e-mail is required")
    if role not in ROLES:
        raise BadRequest(f"role must be one of {ROLES}")
    cs = sorted({c.upper() for c in (countries or [])})
    if set(cs) - set(COUNTRIES):
        raise BadRequest(f"countries must be among {COUNTRIES}")
    if role == "COUNTRY_MANAGER" and not cs:
        raise BadRequest("a Country Manager needs at least one country", code="country_required")
    if role == "ADMIN" and cs:
        raise BadRequest("admins are not country-scoped")
    with lakebase.transaction() as conn:
        row = conn.execute(
            "INSERT INTO app_user_role (email, role, countries, display_name, granted_by) VALUES (%s,%s,%s,%s,%s) "
            "ON CONFLICT (email, role) DO UPDATE SET countries = EXCLUDED.countries, display_name = coalesce(EXCLUDED.display_name, app_user_role.display_name), "
            "granted_by = EXCLUDED.granted_by, granted_at = now() RETURNING id",
            (email, role, cs, display_name, ident.actor)).fetchone()
        conn.execute("INSERT INTO role_audit (actor, action, email, role, countries, reason) VALUES (%s,'GRANT',%s,%s,%s,%s)",
                     (ident.actor, email, role, cs, reason))
        store.history(conn, ident.actor, ident.primary_role, "role", email, "role_grant", field=role, new=cs or "all",
                      reason=reason)
    identity.invalidate(email)
    return {"id": row["id"], "email": email, "role": role, "countries": cs}


def revoke(ident: Identity, email: str, role: str, reason: str | None) -> dict:
    ident.require("admin")
    email = (email or "").strip().lower()
    with lakebase.transaction() as conn:
        row = conn.execute("SELECT * FROM app_user_role WHERE email = %s AND role = %s FOR UPDATE", (email, role)).fetchone()
        if row is None:
            raise NotFound(f"{email} does not hold {role}")
        if role == "ADMIN":
            n = conn.execute("SELECT count(*) AS n FROM app_user_role WHERE role = 'ADMIN'").fetchone()["n"]
            if n <= 1:
                raise Conflict("cannot revoke the last admin", code="last_admin")
        conn.execute("DELETE FROM app_user_role WHERE id = %s", (row["id"],))
        conn.execute("INSERT INTO role_audit (actor, action, email, role, countries, reason) VALUES (%s,'REVOKE',%s,%s,%s,%s)",
                     (ident.actor, email, role, list(row["countries"] or []), reason))
        store.history(conn, ident.actor, ident.primary_role, "role", email, "role_revoke", field=role, reason=reason)
    identity.invalidate(email)
    return {"email": email, "role": role, "revoked": True}
