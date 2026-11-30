from app.core.sql_migrations import split_statements


def test_splits_on_semicolons_and_drops_line_comments():
    sql = "-- cabeçalho\nCREATE TABLE a (id int); -- fim\nCREATE TABLE b (id int);\n"
    assert split_statements(sql) == ["CREATE TABLE a (id int)", "CREATE TABLE b (id int)"]


def test_keeps_dollar_quoted_bodies_whole():
    sql = "CREATE FUNCTION f() RETURNS trigger LANGUAGE plpgsql AS $$\nBEGIN RAISE EXCEPTION 'x; y'; END $$;\nSELECT 1;"
    statements = split_statements(sql)
    assert len(statements) == 2
    assert statements[0].endswith("END $$")


def test_ignores_semicolons_and_dashes_inside_strings():
    assert split_statements("SELECT 'a;b -- c'; SELECT 2") == ["SELECT 'a;b -- c'", "SELECT 2"]
