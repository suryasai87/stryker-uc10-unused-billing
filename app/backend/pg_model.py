"""Lakebase (Postgres) model of the app's operational state - DDL, comments and the startup migration.

The app's service principal runs these idempotent migrations on startup, so it creates and owns the schema.
Every table and column carries a COMMENT (the ER explorer reads them back from pg_catalog).
"""
from __future__ import annotations

from dataclasses import dataclass

ROLES = ("CUSTOMER_SERVICE", "FINANCE", "FINANCE_LEAD", "SALES", "COUNTRY_MANAGER", "ADMIN")
LINE_STATUSES = ("OPEN", "IN_PROGRESS", "PENDING_CREDIT", "PENDING_APPROVAL",
                 "FLIPPED_TO_LTC", "RESOLVED", "WRITTEN_OFF", "RECLASSIFIED")
OPEN_STATUSES = ("OPEN", "IN_PROGRESS", "PENDING_CREDIT", "PENDING_APPROVAL")


@dataclass(frozen=True)
class PgTable:
    name: str
    comment: str
    columns: list[tuple[str, str, str]]   # name, Postgres type + constraints, comment
    extra: tuple[str, ...] = ()           # table constraints
    indexes: tuple[str, ...] = ()         # CREATE INDEX statements ({s} = schema)
    domain: str = ""


def _srv(name: str, source: str, what: str) -> PgTable:
    return PgTable(
        f"srv_{name}", f"Serving cache of Unity Catalog {source} ({what}); refreshed from the warehouse at startup and "
        f"after a rebuild so reads are fast and survive a stopped warehouse. Payload = the UC row.",
        [("pk", "text PRIMARY KEY", f"Primary key of {source}"),
         ("row", "jsonb NOT NULL", f"The {source} row as JSON"),
         ("refreshed_at", "timestamptz NOT NULL DEFAULT now()", "When the row was copied from Unity Catalog")],
        domain="serving")


TABLES: list[PgTable] = [
    _srv("line", "gold_unused_billing_line", "one row per unused billing line"),
    _srv("customer", "silver_customer", "customer dimension"),
    _srv("so_line", "silver_so_line", "JDE F4211 order lines for the SO trace"),
    _srv("ar_document", "silver_ar_document", "JDE F03B11 invoices and credit memos"),
    _srv("consignment_stock", "silver_consignment_stock", "JDE F41021 consignment stock"),
    _srv("ltc_agreement_line", "silver_ltc_agreement_line", "LTC agreement lines and flips"),
    _srv("business_comment", "silver_business_comment", "legacy Power Apps comments, read-only history"),
    PgTable("app_user_role", "Role grants made inside the app (one row per user and role). Country Managers and any "
            "role with countries set see only those countries; enforced server-side on every read and write.",
            [("id", "bigserial PRIMARY KEY", "Grant id"),
             ("email", "text NOT NULL", "User e-mail (lower case) as forwarded by Databricks Apps"),
             ("role", "text NOT NULL", "CUSTOMER_SERVICE | FINANCE | FINANCE_LEAD | SALES | COUNTRY_MANAGER | ADMIN"),
             ("countries", "text[] NOT NULL DEFAULT '{}'", "Country scope (ISO codes); empty = all countries"),
             ("display_name", "text", "Display name"),
             ("granted_by", "text NOT NULL", "Who granted it ('bootstrap' for deploy-time admins)"),
             ("granted_at", "timestamptz NOT NULL DEFAULT now()", "When")],
            ("UNIQUE (email, role)",), domain="access"),
    PgTable("role_audit", "Audit of every role grant and revoke (including bootstrap admins).",
            [("id", "bigserial PRIMARY KEY", "Audit id"),
             ("at", "timestamptz NOT NULL DEFAULT now()", "When"),
             ("actor", "text NOT NULL", "Who made the change"),
             ("action", "text NOT NULL", "GRANT | REVOKE | BOOTSTRAP"),
             ("email", "text NOT NULL", "User affected"),
             ("role", "text NOT NULL", "Role"),
             ("countries", "text[] NOT NULL DEFAULT '{}'", "Country scope"),
             ("reason", "text", "Why")], domain="access"),
    PgTable("line_state", "Live workflow state of each unused billing line (the app is the system of record once "
            "seeded from gold). version is bumped on every change (optimistic concurrency).",
            [("line_id", "text PRIMARY KEY", "Unused billing line id (gold_unused_billing_line.line_id)"),
             ("status", "text NOT NULL", "OPEN | IN_PROGRESS | PENDING_CREDIT | PENDING_APPROVAL | FLIPPED_TO_LTC | RESOLVED | WRITTEN_OFF | RECLASSIFIED"),
             ("owner", "text", "Owner (person name or app user e-mail)"),
             ("open_action", "text", "Next open action"),
             ("flagged_date", "date NOT NULL", "Date flagged (SLA clock starts here)"),
             ("assigned_at", "timestamptz", "When the current owner was assigned"),
             ("resolution_type", "text", "CREDIT_ISSUED | USAGE_CONFIRMED | REBILLED | LTC_FLIP | WRITE_OFF | RECLASSIFICATION"),
             ("resolution_note", "text", "Resolution reference / note"),
             ("resolved_at", "timestamptz", "When the line was closed"),
             ("used_qty_override", "int", "Used quantity corrected by a controlled manual update (null = JDE / workbook value)"),
             ("ltc_flip_date", "date", "LTC flip recorded in the app (manual update when JDE / the agreement is not updated yet)"),
             ("ltc_agreement_id", "text", "Agreement the line was flipped into (app-recorded flips)"),
             ("credit_reference", "text", "Credit memo / RMA reference recorded manually"),
             ("version", "int NOT NULL DEFAULT 1", "Optimistic-concurrency version"),
             ("updated_at", "timestamptz NOT NULL DEFAULT now()", "Last change"),
             ("updated_by", "text", "Who made the last change")],
            ("CHECK (status IN ('OPEN','IN_PROGRESS','PENDING_CREDIT','PENDING_APPROVAL','FLIPPED_TO_LTC','RESOLVED','WRITTEN_OFF','RECLASSIFIED'))",),
            domain="workflow"),
    PgTable("policy_version", "Versioned, governed business rules: priority scoring weights and bands, SLA days per "
            "priority and approval thresholds. Exactly one active version; every edit creates a new version.",
            [("version", "int PRIMARY KEY", "Policy version"),
             ("doc", "jsonb NOT NULL", "Policy document (weights, bands, SLA days, approval thresholds)"),
             ("active", "boolean NOT NULL DEFAULT false", "The version in force"),
             ("reason", "text NOT NULL", "Why it changed"),
             ("created_by", "text NOT NULL", "Who"),
             ("created_at", "timestamptz NOT NULL DEFAULT now()", "When")],
            indexes=("CREATE UNIQUE INDEX IF NOT EXISTS policy_one_active ON {s}.policy_version ((active)) WHERE active",),
            domain="priority"),
    PgTable("priority_recommendation", "Current rule-based priority recommendation per open line with its explanation "
            "(points per factor). Recomputed on startup, after policy changes and on demand.",
            [("line_id", "text PRIMARY KEY", "Line"),
             ("policy_version", "int NOT NULL", "Policy used"),
             ("score", "int NOT NULL", "Score 0-100"),
             ("priority", "text NOT NULL", "P1 | P2 | P3 | P4"),
             ("factors", "jsonb NOT NULL", "Explanation: value, ageing and customer-type points"),
             ("computed_at", "timestamptz NOT NULL DEFAULT now()", "When")], domain="priority"),
    PgTable("priority_decision", "Finance Lead review history of recommended priorities (append-only): confirm or "
            "override with a reason. The latest row per line is the confirmed priority.",
            [("id", "bigserial PRIMARY KEY", "Decision id"),
             ("line_id", "text NOT NULL", "Line"),
             ("recommended_priority", "text NOT NULL", "What the rule recommended"),
             ("recommended_score", "int NOT NULL", "Its score"),
             ("decision", "text NOT NULL", "CONFIRMED | OVERRIDDEN"),
             ("final_priority", "text NOT NULL", "Priority in force after the review"),
             ("reason", "text", "Reason (mandatory for an override)"),
             ("policy_version", "int NOT NULL", "Policy version of the recommendation"),
             ("decided_by", "text NOT NULL", "Finance Lead"),
             ("decided_at", "timestamptz NOT NULL DEFAULT now()", "When")],
            indexes=("CREATE INDEX IF NOT EXISTS priority_decision_line ON {s}.priority_decision (line_id, decided_at DESC)",),
            domain="priority"),
    PgTable("line_comment", "Threaded business comments written in the app (replaces the Power Apps write-back; the "
            "legacy comments stay read-only in UC and are merged into each thread).",
            [("id", "bigserial PRIMARY KEY", "Comment id"),
             ("line_id", "text NOT NULL", "Line"),
             ("parent_id", "bigint", "Parent comment (reply threading)"),
             ("body", "text NOT NULL", "Comment"),
             ("author", "text NOT NULL", "Author e-mail or name"),
             ("author_role", "text NOT NULL", "Role the author acted in"),
             ("created_at", "timestamptz NOT NULL DEFAULT now()", "When")],
            indexes=("CREATE INDEX IF NOT EXISTS line_comment_line ON {s}.line_comment (line_id, created_at)",),
            domain="workflow"),
    PgTable("approval_request", "Maker-checker approvals for write-offs, reclassifications and large manual "
            "adjustments. Steps follow the USD thresholds of the active policy; the maker can never approve.",
            [("id", "bigserial PRIMARY KEY", "Request id"),
             ("line_id", "text NOT NULL", "Line"),
             ("request_type", "text NOT NULL", "WRITE_OFF | RECLASSIFICATION | MANUAL_ADJUSTMENT"),
             ("amount_usd", "numeric(14,2) NOT NULL", "USD value at stake"),
             ("payload", "jsonb NOT NULL DEFAULT '{}'", "Type-specific details (reclass target, new used qty, previous status)"),
             ("reason", "text NOT NULL", "Maker's justification"),
             ("requested_by", "text NOT NULL", "Maker (identity, incl. demo persona)"),
             ("requested_role", "text NOT NULL", "Maker's role"),
             ("requested_at", "timestamptz NOT NULL DEFAULT now()", "When"),
             ("steps", "text[] NOT NULL", "Approver roles in order (e.g. {FINANCE_LEAD,COUNTRY_MANAGER})"),
             ("current_step", "int NOT NULL DEFAULT 0", "Index of the next step to decide"),
             ("decisions", "jsonb NOT NULL DEFAULT '[]'", "Decisions so far: step, role, by, at, decision, note"),
             ("status", "text NOT NULL DEFAULT 'PENDING'", "PENDING | APPROVED | REJECTED | CANCELLED"),
             ("version", "int NOT NULL DEFAULT 1", "Optimistic-concurrency version"),
             ("decided_at", "timestamptz", "Final decision time")],
            indexes=("CREATE UNIQUE INDEX IF NOT EXISTS approval_one_pending ON {s}.approval_request (line_id) WHERE status = 'PENDING'",),
            domain="approvals"),
    PgTable("manual_update", "Controlled manual updates where a system integration is unavailable (used quantity, "
            "credit reference, invoice reference, LTC flip): allow-listed fields, reason mandatory, value bounds checked; "
            "large exposure changes go through approval.",
            [("id", "bigserial PRIMARY KEY", "Update id"),
             ("line_id", "text NOT NULL", "Line"),
             ("field", "text NOT NULL", "used_qty | credit_reference | invoice_reference | ltc_flip"),
             ("old_value", "text", "Value before"),
             ("new_value", "text NOT NULL", "Value after"),
             ("reason", "text NOT NULL", "Why the manual update is needed"),
             ("evidence", "text", "Evidence reference (usage sheet, e-mail, ticket)"),
             ("submitted_by", "text NOT NULL", "Who"),
             ("submitted_at", "timestamptz NOT NULL DEFAULT now()", "When"),
             ("status", "text NOT NULL", "APPLIED | PENDING_APPROVAL | REJECTED"),
             ("approval_request_id", "bigint", "Approval request when one was required")], domain="workflow"),
    PgTable("change_history", "Complete, append-only change history of every workflow change (status, owner, priority, "
            "comments, approvals, manual updates, policy and rule edits).",
            [("id", "bigserial PRIMARY KEY", "Event id"),
             ("at", "timestamptz NOT NULL DEFAULT now()", "When"),
             ("actor", "text NOT NULL", "Who (e-mail; 'as ROLE' when an admin acted through View-as)"),
             ("actor_role", "text NOT NULL", "Role acted in"),
             ("entity_type", "text NOT NULL", "line | approval | priority | comment | manual_update | policy | rule | role"),
             ("entity_id", "text NOT NULL", "Entity id"),
             ("line_id", "text", "Line affected (when any)"),
             ("action", "text NOT NULL", "What happened"),
             ("field", "text", "Field changed"),
             ("old_value", "text", "Before"),
             ("new_value", "text", "After"),
             ("reason", "text", "Reason / note")],
            indexes=("CREATE INDEX IF NOT EXISTS change_history_line ON {s}.change_history (line_id, at DESC)",),
            domain="workflow"),
    PgTable("notification_rule", "Reminder and escalation rules (SLA / age thresholds) evaluated by the notification "
            "sweep against real timestamps.",
            [("rule_id", "text PRIMARY KEY", "Rule id"),
             ("name", "text NOT NULL", "Rule name"),
             ("description", "text NOT NULL", "What fires it"),
             ("kind", "text NOT NULL", "REMINDER | ESCALATION"),
             ("entity", "text NOT NULL", "LINE | APPROVAL | PRIORITY_REVIEW"),
             ("level", "int NOT NULL DEFAULT 1", "Escalation level (higher wins; one message per line per level)"),
             ("threshold_days", "int NOT NULL", "Days past the SLA due date / since request"),
             ("recipients", "text[] NOT NULL", "Recipient roles (OWNER, FINANCE, FINANCE_LEAD, COUNTRY_MANAGER ...)"),
             ("channels", "text[] NOT NULL DEFAULT '{EMAIL}'", "EMAIL and/or TEAMS"),
             ("active", "boolean NOT NULL DEFAULT true", "Enabled"),
             ("updated_by", "text", "Last editor"),
             ("updated_at", "timestamptz NOT NULL DEFAULT now()", "Last edit")], domain="notifications"),
    PgTable("notification_outbox", "Notification outbox: every reminder / escalation / approval message. Sent through "
            "the Teams webhook or SMTP adapter when configured, otherwise recorded as SIMULATED.",
            [("id", "bigserial PRIMARY KEY", "Message id"),
             ("rule_id", "text", "Rule that fired (null for workflow messages)"),
             ("dedupe_key", "text NOT NULL", "Idempotency key (rule + entity + level / day)"),
             ("kind", "text NOT NULL", "REMINDER | ESCALATION | APPROVAL_REQUEST | DIGEST | ASSIGNMENT"),
             ("channels", "text[] NOT NULL", "EMAIL / TEAMS"),
             ("recipients", "text[] NOT NULL", "Resolved recipients (people, app users, role mailboxes)"),
             ("subject", "text NOT NULL", "Subject / card title"),
             ("body", "text NOT NULL", "Message body"),
             ("line_id", "text", "Line (when any)"),
             ("entity_id", "text", "Entity (approval id ...)"),
             ("country_code", "text", "Country of the entity (scoping)"),
             ("status", "text NOT NULL DEFAULT 'QUEUED'", "QUEUED | SENT | SIMULATED | FAILED"),
             ("attempts", "int NOT NULL DEFAULT 0", "Delivery attempts"),
             ("error", "text", "Last delivery error"),
             ("created_at", "timestamptz NOT NULL DEFAULT now()", "When queued"),
             ("sent_at", "timestamptz", "When delivered / simulated")],
            ("UNIQUE (dedupe_key)",), domain="notifications"),
    PgTable("genie_turn", "Ask-Genie questions and answers per user (conversation and message ids, generated SQL, "
            "rows actually shown and where they came from). Persisted so a reload resumes polling.",
            [("id", "bigserial PRIMARY KEY", "Turn id"),
             ("actor", "text NOT NULL", "Who asked"),
             ("scope_countries", "text[] NOT NULL DEFAULT '{}'", "Country scope enforced on the rows"),
             ("question", "text NOT NULL", "Question"),
             ("space_id", "text NOT NULL", "Genie space"),
             ("conversation_id", "text", "Genie conversation id"),
             ("message_id", "text", "Genie message id"),
             ("status", "text NOT NULL", "SUBMITTED | RUNNING | COMPLETED | FAILED"),
             ("answer_text", "text", "Genie's text answer (hidden for country-scoped users)"),
             ("sql", "text", "SQL Genie generated"),
             ("executed_sql", "text", "SQL actually executed for the rows (scope-rewritten when needed)"),
             ("columns", "jsonb", "Result columns"),
             ("rows", "jsonb", "Result rows shown (max 200)"),
             ("row_count", "int", "Rows"),
             ("source", "text", "genie (Genie result) | warehouse (Genie SQL re-run) | none"),
             ("error", "text", "Error"),
             ("created_at", "timestamptz NOT NULL DEFAULT now()", "Asked at"),
             ("completed_at", "timestamptz", "Answered at")], domain="genie"),
]

BY_NAME = {t.name: t for t in TABLES}
SRV_SOURCES = {  # serving cache -> (UC table, primary key column)
    "srv_line": ("gold_unused_billing_line", "line_id"),
    "srv_customer": ("silver_customer", "customer_number"),
    "srv_so_line": ("silver_so_line", "so_line_key"),
    "srv_ar_document": ("silver_ar_document", "doc_key"),
    "srv_consignment_stock": ("silver_consignment_stock", "stock_key"),
    "srv_ltc_agreement_line": ("silver_ltc_agreement_line", "agreement_line_id"),
    "srv_business_comment": ("silver_business_comment", "comment_id"),
}


def _q(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def migration_statements(schema: str) -> list[str]:
    out = [f"CREATE SCHEMA IF NOT EXISTS {schema}"]
    for t in TABLES:
        cols = ",\n  ".join(f"{n} {typ}" for n, typ, _ in t.columns)
        extra = "".join(f",\n  {e}" for e in t.extra)
        out.append(f"CREATE TABLE IF NOT EXISTS {schema}.{t.name} (\n  {cols}{extra}\n)")
        out.append(f"COMMENT ON TABLE {schema}.{t.name} IS {_q(t.comment)}")
        for n, _, c in t.columns:
            out.append(f"COMMENT ON COLUMN {schema}.{t.name}.{n} IS {_q(c)}")
        out.extend(ix.format(s=schema) for ix in t.indexes)
    out.append(f"COMMENT ON SCHEMA {schema} IS {_q('Use-Case-10 Unused Billing & LTC Flip Tracking - app operational state (owned by the app service principal)')}")
    return out


REQUIRED_INDEXES = ("policy_one_active", "approval_one_pending")
