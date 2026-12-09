"""Ask Genie: the Conversation API through the app service principal, with the SP's empty-result trap handled.

Genie often returns an EMPTY data_array to an app SP even though it generated correct SQL. So when SQL is present and
Genie's rows are empty, the app re-runs that SQL itself on the warehouse - after a read-only guard (single SELECT/WITH,
no DDL/DML, only this app's gold tables). For a country-scoped user (Country Manager) the SQL is ALWAYS re-run with
every gold table wrapped in a country filter, and Genie's prose answer is withheld (it was computed unscoped).
Turns are persisted in Lakebase (genie_turn) so a page reload resumes polling.
"""
from __future__ import annotations

import json
import logging
import re

from . import lakebase, warehouse
from .config import get_settings, workspace_client, workspace_host
from .errors import BadRequest, NotFound, StoreUnavailable
from .genie_spec import GENIE_TABLES, SAMPLE_QUESTIONS, SPACE_TITLE
from .identity import Identity

log = logging.getLogger("uc10.genie")

TERMINAL = {"COMPLETED", "FAILED", "CANCELLED", "QUERY_RESULT_EXPIRED"}
MAX_ROWS = 200

_FORBIDDEN = re.compile(r"\b(insert|update|delete|merge|drop|alter|create|grant|revoke|truncate|copy|call|optimize|"
                        r"vacuum|refresh|msck|repair|load|set|use|reset|cache|uncache|put|remove|execute|declare)\b", re.I)
_KEYWORDS = {"where", "group", "order", "limit", "join", "left", "right", "inner", "full", "cross", "on", "union",
             "having", "window", "qualify", "lateral", "natural", "semi", "anti", "outer", "using", "intersect",
             "except", "cluster", "distribute", "sort", "tablesample", "pivot", "unpivot", "offset", "minus"}
_REF = re.compile(r"(?P<kw>\b(?:from|join)\s+)(?P<ref>`?[\w-]+`?\.`?[\w-]+`?\.`?[\w-]+`?)"
                  r"(?P<alias>\s+(?:as\s+)?(?P<name>[A-Za-z_]\w*))?", re.I)


_FUNC_FROM = re.compile(r"\b(?:extract|trim|substring|position|overlay)\s*\([^()]*$", re.I)


def _strip_strings(sql: str) -> str:
    return re.sub(r"'(?:[^'\\]|\\.)*'", "''", re.sub(r'"(?:[^"\\]|\\.)*"', '""', sql))


def _strip_comments(sql: str) -> str:
    return re.sub(r"/\*.*?\*/", " ", re.sub(r"--[^\n]*", " ", sql), flags=re.S)


def _norm(ref: str) -> str:
    return ref.replace("`", "").lower()


def allowed_tables() -> dict[str, str]:
    s = get_settings()
    return {f"{s.catalog}.{s.schema}.{t}".lower(): t for t in GENIE_TABLES}


def guard(sql: str) -> str:
    """Raise BadRequest unless `sql` is one read-only SELECT over this app's gold tables. Returns the cleaned SQL."""
    body = _strip_comments(sql).strip().rstrip(";").strip()
    bare = _strip_strings(body)
    if ";" in bare:
        raise BadRequest("only a single statement may be executed", code="sql_rejected")
    if not re.match(r"^\s*(select|with)\b", bare, re.I):
        raise BadRequest("only SELECT / WITH queries may be executed", code="sql_rejected")
    m = _FORBIDDEN.search(bare)
    if m:
        raise BadRequest(f"statement contains '{m.group(1)}'", code="sql_rejected")
    ctes = {c.lower() for c in re.findall(r"(?:\bwith\b|,)\s*([A-Za-z_]\w*)\s+as\s*\(", bare, re.I)}
    allowed = allowed_tables()
    for kw_ref in re.finditer(r"\b(?:from|join)\s+([`\w.\-]+)(\s*\()?", bare, re.I):
        ref, call = kw_ref.group(1), kw_ref.group(2)
        if _FUNC_FROM.search(bare[:kw_ref.start()]):
            continue  # EXTRACT(MONTH FROM col), TRIM(BOTH FROM col) ...: a column, not a table
        if call:
            raise BadRequest(f"table function {ref} is not allowed", code="sql_rejected")
        n = _norm(ref)
        if n in allowed or ("." not in n and n in ctes):
            continue
        raise BadRequest(f"table {ref} is outside this app's gold tables", code="sql_rejected")
    return body


def scope_sql(sql: str, countries: list[str]) -> str:
    """Wrap every gold-table reference in a country filter (all Genie tables carry country_code)."""
    if not countries:
        return sql
    allowed = allowed_tables()
    in_list = ", ".join("'" + c.replace("'", "") + "'" for c in countries)

    def rep(m: re.Match) -> str:
        n = _norm(m.group("ref"))
        if n not in allowed:
            return m.group(0)
        name = m.group("name")
        alias = name if (name and name.lower() not in _KEYWORDS) else allowed[n]
        tail = "" if (name and name.lower() not in _KEYWORDS) else (m.group("alias") or "")
        return f"{m.group('kw')}(SELECT * FROM {m.group('ref')} WHERE country_code IN ({in_list})) AS {alias}{tail}"

    return _REF.sub(rep, sql)


# --------------------------------------------------------------------------------------------- Genie REST
def _api(method: str, path: str, body: dict | None = None) -> dict:
    res = workspace_client().api_client.do(method, path, body=body)
    return res if isinstance(res, dict) else {}


def space_info() -> dict:
    s = get_settings()
    host = workspace_host()
    info = {"configured": bool(s.genie_space_id), "space_id": s.genie_space_id or None, "title": SPACE_TITLE,
            "sample_questions": SAMPLE_QUESTIONS, "tables": [s.table(t).replace("`", "") for t in GENIE_TABLES],
            "url": f"{host}/genie/rooms/{s.genie_space_id}" if host and s.genie_space_id else None}
    if s.genie_space_id:
        try:
            sp = _api("GET", f"/api/2.0/genie/spaces/{s.genie_space_id}")
            info["title"] = sp.get("title") or info["title"]
            info["description"] = sp.get("description")
            info["reachable"] = True
        except Exception as exc:  # noqa: BLE001
            info["reachable"] = False
            info["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
    return info


def _public(t: dict) -> dict:
    s = get_settings()
    host = workspace_host()
    out = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in t.items()}
    out["space_url"] = f"{host}/genie/rooms/{t['space_id']}" if host else None
    return out


def ask(ident: Identity, question: str, conversation_id: str | None = None) -> dict:
    q = (question or "").strip()
    if not 3 <= len(q) <= 500:
        raise BadRequest("ask a question of 3-500 characters")
    s = get_settings()
    if not s.genie_space_id:
        raise StoreUnavailable("Genie space is not configured for this deployment", code="genie_not_configured")
    scope = list(ident.countries)
    content = q if not scope else f"{q} (Only consider country_code {', '.join(scope)}.)"
    try:
        if conversation_id:
            res = _api("POST", f"/api/2.0/genie/spaces/{s.genie_space_id}/conversations/{conversation_id}/messages",
                       {"content": content})
            conv, msg = conversation_id, res.get("id") or res.get("message_id")
        else:
            res = _api("POST", f"/api/2.0/genie/spaces/{s.genie_space_id}/start-conversation", {"content": content})
            conv, msg = res.get("conversation_id"), res.get("message_id")
    except Exception as exc:  # noqa: BLE001
        raise StoreUnavailable(f"Genie did not accept the question ({type(exc).__name__}: {str(exc)[:200]})",
                               code="genie_unavailable") from exc
    if not conv or not msg:
        raise StoreUnavailable("Genie returned no conversation / message id", code="genie_unavailable")
    rows = lakebase.query(
        "INSERT INTO genie_turn (actor, scope_countries, question, space_id, conversation_id, message_id, status)"
        " VALUES (%s,%s,%s,%s,%s,%s,'SUBMITTED') RETURNING *", (ident.email, scope, q, s.genie_space_id, conv, msg))
    return _public(rows[0])


def _rows_from_result(res: dict) -> tuple[list[str], list[dict]]:
    sr = res.get("statement_response") or res
    cols = [(c.get("name"), c.get("type_name") or "STRING")
            for c in ((sr.get("manifest") or {}).get("schema") or {}).get("columns") or []]
    data = ((sr.get("result") or {}).get("data_array")) or []
    return [c for c, _ in cols], [{n: warehouse._convert(v, t) for (n, t), v in zip(cols, r)} for r in data[:MAX_ROWS]]


def rerun(sql: str, countries: list[str]) -> tuple[str, list[str], list[dict]]:
    clean = guard(sql)
    executed = scope_sql(clean, countries)
    if countries:
        guard(executed)
    cols, rows = warehouse.run(executed, timeout_s=50, row_limit=MAX_ROWS)
    return executed, cols, rows[:MAX_ROWS]


def poll(ident: Identity, turn_id: int) -> dict:
    rows = lakebase.query("SELECT * FROM genie_turn WHERE id = %s AND actor = %s", (turn_id, ident.email))
    if not rows:
        raise NotFound(f"Genie turn {turn_id} not found")
    t = rows[0]
    if t["status"] in TERMINAL:
        return _public(t)
    path = f"/api/2.0/genie/spaces/{t['space_id']}/conversations/{t['conversation_id']}/messages/{t['message_id']}"
    try:
        msg = _api("GET", path)
    except Exception as exc:  # noqa: BLE001 - a transient poll failure is not terminal
        return {**_public(t), "poll_error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    status = msg.get("status") or "SUBMITTED"
    if status not in TERMINAL:
        lakebase.execute("UPDATE genie_turn SET status = 'RUNNING' WHERE id = %s", (turn_id,))
        return {**_public({**t, "status": "RUNNING"}), "genie_status": status}
    upd: dict = {"status": "COMPLETED" if status == "COMPLETED" else "FAILED"}
    if status != "COMPLETED":
        err = msg.get("error") or {}
        upd["error"] = (err.get("error") if isinstance(err, dict) else str(err)) or status
    text, sql, att_id, desc = None, None, None, None
    for a in msg.get("attachments") or []:
        if a.get("text") and a["text"].get("content"):
            text = a["text"]["content"]          # Genie's prose answer (the last text attachment wins)
        if a.get("query") and not sql:
            sql = a["query"].get("query")
            att_id = a.get("attachment_id") or a.get("id")
            desc = a["query"].get("description")
    if not text and desc:
        text = f"Genie's interpretation: {desc}"
    scope = list(t["scope_countries"] or [])
    upd["answer_text"] = text if not scope else (
        f"Answer computed within your country scope ({', '.join(scope)}): the rows below come from Genie's SQL "
        f"re-run with a country filter.")
    upd["sql"] = sql
    if status == "COMPLETED" and sql:
        cols, data, source, executed = [], [], "none", None
        if not scope and att_id:
            try:
                cols, data = _rows_from_result(_api("GET", f"{path}/attachments/{att_id}/query-result"))
                source = "genie" if data else "none"
            except Exception as exc:  # noqa: BLE001
                log.info("Genie query-result unavailable: %s", exc)
        if not data:
            try:
                executed, cols, data = rerun(sql, scope)
                source = "warehouse"
            except Exception as exc:  # noqa: BLE001
                upd["error"] = f"re-running Genie's SQL failed: {getattr(exc, 'detail', None) or exc}"[:500]
        upd.update(columns=json.dumps(cols), rows=json.dumps(data, default=str), row_count=len(data), source=source,
                   executed_sql=executed or sql)
    elif status == "COMPLETED":
        upd.update(source="none", row_count=0)
    sets = ", ".join(f"{k} = %s" + ("::jsonb" if k in ("columns", "rows") else "") for k in upd)
    rows = lakebase.query(f"UPDATE genie_turn SET {sets}, completed_at = now() WHERE id = %s RETURNING *",
                          (*upd.values(), turn_id))
    return _public(rows[0])


def history(ident: Identity, limit: int = 20) -> list[dict]:
    return [_public(t) for t in lakebase.query(
        "SELECT * FROM genie_turn WHERE actor = %s ORDER BY created_at DESC LIMIT %s", (ident.email, limit))]
