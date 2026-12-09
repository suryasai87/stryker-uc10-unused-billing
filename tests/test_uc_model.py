from backend.genie_spec import GENIE_TABLES, SAMPLE_QUESTIONS, example_sqls
from uc_model import ALL_TABLES, BY_NAME, RELATIONSHIPS


def test_every_table_and_column_has_a_comment():
    for t in ALL_TABLES:
        assert len(t.comment) > 20, t.name
        assert all(len(c) >= 3 for _, _, c in t.columns), t.name
        assert t.primary_key and all(k in [c[0] for c in t.columns] for k in t.primary_key), t.name


def test_jde_aliases_are_explained():
    for name in ("bronze_jde_f4211_sales_order_detail", "bronze_jde_f41021_item_location", "bronze_jde_f03b11_customer_ledger",
                 "bronze_jde_f4101_item_master"):
        for col, _, comment in BY_NAME[name].columns:
            assert comment.startswith(col), (name, col)


def test_declared_relationships_point_at_real_columns():
    for frm, to, label in RELATIONSHIPS:
        for end in (frm, to):
            table, col = end.split(".", 1)
            assert col in [c[0] for c in BY_NAME[table].columns], end
        assert label


def test_genie_space_definition():
    assert "Which lines are older than 90 days in Canada?" in SAMPLE_QUESTIONS
    assert "How many lines were flipped to LTC last month?" in SAMPLE_QUESTIONS
    assert all(t in BY_NAME and BY_NAME[t].layer == "gold" for t in GENIE_TABLES)
    assert all("country_code" in [c[0] for c in BY_NAME[t].columns] for t in GENIE_TABLES)
    for q, sql in example_sqls("`c`.`s`"):
        assert sql.lstrip().upper().startswith("SELECT")


def test_ddl_renders_with_backslash_escaping():
    ddl = BY_NAME["bronze_customer_master"].ddl("`c`.`s`.`bronze_customer_master`")
    assert "CREATE OR REPLACE TABLE" in ddl and "COMMENT" in ddl
    assert BY_NAME["gold_line_workflow_status"].ddl("x").startswith("CREATE TABLE IF NOT EXISTS")
