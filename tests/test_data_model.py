from backend.data_model import PG_DOMAINS, PG_RELATIONSHIPS, UC_DOMAINS, architecture
from backend.pg_model import BY_NAME as PG, TABLES as PG_TABLES, migration_statements
from uc_model import ALL_TABLES, BY_NAME as UC


def test_every_uc_table_is_in_exactly_one_domain():
    placed = [t for d in UC_DOMAINS for t in d[3]]
    assert sorted(placed) == sorted(t.name for t in ALL_TABLES)


def test_every_lakebase_table_has_a_declared_domain_and_comments():
    for t in PG_TABLES:
        assert t.domain in PG_DOMAINS, t.name
        assert len(t.comment) > 20 and all(c for _, _, c in t.columns), t.name


def test_lakebase_relationships_point_at_real_columns():
    for frm, to, _ in PG_RELATIONSHIPS:
        for end in (frm, to):
            parts = end.split(".")
            if parts[0] in ("bronze", "silver", "gold"):
                assert parts[2] in [c[0] for c in UC[parts[1]].columns], end
            else:
                assert parts[1] in [c[0] for c in PG[parts[0]].columns], end


def test_architecture_has_outside_systems_and_layers():
    a = architecture({}, {})
    outside = [n for n in a["nodes"] if n["zone"] == "outside"]
    assert {n["id"] for n in outside} >= {"jde", "excel", "powerapps", "crm"}
    assert all(n["targets"] for n in outside)
    ids = {n["id"] for n in a["nodes"]}
    assert all(e["from"] in ids and e["to"] in ids for e in a["edges"])


def test_migrations_are_idempotent_and_create_the_required_unique_indexes():
    stmts = migration_statements("s")
    assert all(("IF NOT EXISTS" in s) or s.startswith("COMMENT") for s in stmts)
    joined = "\n".join(stmts)
    assert "policy_one_active" in joined and "approval_one_pending" in joined and "UNIQUE (dedupe_key)" in joined
