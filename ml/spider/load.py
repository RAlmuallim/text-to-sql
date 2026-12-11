"""Load selected Spider dev databases from SQLite into PostgreSQL schemas, plus configs and questions.

Spider (Yu et al., 2018) is CC BY-SA 4.0: https://yale-lily.github.io/spider
"""
import argparse
import json
import re
import sqlite3
from pathlib import Path

import psycopg
import sqlglot
from psycopg import sql as pgsql

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DEFAULT_DBS = ["concert_singer", "pets_1", "employee_hire_evaluation", "orchestra"]


def number(value):
    """SQLite often stores numbers as text; recover them so PostgreSQL comparisons type-check."""
    if isinstance(value, (int, float)):
        return value
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return float(value)
        except (TypeError, ValueError):
            return None


def column_type(values):
    values = [number(v) for v in values if v is not None and v != ""]
    if values and all(isinstance(v, int) for v in values):
        return "bigint"
    if values and all(v is not None for v in values):
        return "double precision"
    return "text"


def gold_sql(query):
    """Transpile SQLite gold SQL; Spider writes string literals in double quotes after comparisons."""
    query = re.sub(r'(=|<>|!=|\blike|\bLIKE)\s*"([^"]*)"', lambda m: f"{m[1]} '{m[2]}'", query)
    try:
        return sqlglot.transpile(query, read="sqlite", write="postgres")[0]
    except sqlglot.errors.ParseError:
        return None


def load_database(cur, source, db):
    lite = sqlite3.connect(source / "database" / db / f"{db}.sqlite")
    lite.text_factory = lambda b: b.decode(errors="replace")
    schema = db.lower()
    cur.execute(pgsql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(pgsql.Identifier(schema)))
    cur.execute(pgsql.SQL("CREATE SCHEMA {}").format(pgsql.Identifier(schema)))
    tables = [row[0] for row in lite.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
    for table in tables:
        info = lite.execute(f'PRAGMA table_info("{table}")').fetchall()
        columns = [row[1] for row in info]
        rows = lite.execute(f'SELECT * FROM "{table}"').fetchall()
        types = [column_type([row[i] for row in rows]) for i in range(len(columns))]
        name = pgsql.Identifier(schema, table.lower())
        cur.execute(pgsql.SQL("CREATE TABLE {} ({})").format(name, pgsql.SQL(", ").join(
            pgsql.SQL("{} {}").format(pgsql.Identifier(c.lower()), pgsql.SQL(t)) for c, t in zip(columns, types))))
        for row in rows:
            row = [v if t == "text" else number(v) for v, t in zip(row, types)]
            cur.execute(pgsql.SQL("INSERT INTO {} VALUES ({})").format(name, pgsql.SQL(", ").join(pgsql.Placeholder() * len(row))), row)
        keys = [row[1].lower() for row in sorted(info, key=lambda r: r[5]) if row[5]]
        if keys:
            try:
                with cur.connection.transaction():
                    cur.execute(pgsql.SQL("ALTER TABLE {} ADD PRIMARY KEY ({})").format(name, pgsql.SQL(", ").join(map(pgsql.Identifier, keys))))
            except psycopg.Error:
                pass  # Spider data does not always satisfy its declared keys.
    for table in tables:
        for fk in lite.execute(f'PRAGMA foreign_key_list("{table}")').fetchall():
            target, source_column, target_column = fk[2].lower(), fk[3].lower(), (fk[4] or "").lower()
            try:
                with cur.connection.transaction():
                    cur.execute(pgsql.SQL("ALTER TABLE {} ADD FOREIGN KEY ({}) REFERENCES {} ({})").format(
                        pgsql.Identifier(schema, table.lower()), pgsql.Identifier(source_column),
                        pgsql.Identifier(schema, target), pgsql.Identifier(target_column)))
            except psycopg.Error:
                pass  # Skip keys whose target is not unique or does not match.
    cur.execute(pgsql.SQL("GRANT USAGE ON SCHEMA {0} TO spider_reader; GRANT SELECT ON ALL TABLES IN SCHEMA {0} TO spider_reader").format(pgsql.Identifier(schema)))
    return schema, [t.lower() for t in tables]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Extracted spider_data directory")
    parser.add_argument("--admin-dsn", default="postgresql://spider_admin:local_admin@127.0.0.1:5437/spider")
    parser.add_argument("--db", action="append", help="Spider db_id to load; repeatable")
    args = parser.parse_args()
    dbs = args.db or DEFAULT_DBS
    DATA.mkdir(exist_ok=True)
    questions = []
    dev = json.loads((args.source / "dev.json").read_text(encoding="utf-8"))
    with psycopg.connect(args.admin_dsn, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = 'spider_reader'")
        if not cur.fetchone():
            cur.execute("CREATE ROLE spider_reader LOGIN PASSWORD 'local_reader'")
        for db in dbs:
            schema, tables = load_database(cur, args.source, db)
            (DATA / f"{schema}.json").write_text(json.dumps({"schema": schema, "tables": tables}, indent=2), encoding="utf-8")
            for index, item in enumerate(i for i in dev if i["db_id"] == db):
                gold = gold_sql(item["query"])
                questions.append({"id": f"{db}-{index}", "db_id": schema, "question": item["question"],
                                  "spider_sql": item["query"], "gold_sql": gold,
                                  "ordered": "order by" in item["query"].lower()})
            print(f"Loaded {db}: {len(tables)} tables")
    (DATA / "questions.json").write_text(json.dumps(questions, indent=2), encoding="utf-8")
    print(f"Wrote {len(questions)} questions to {DATA / 'questions.json'}")


if __name__ == "__main__":
    main()
