"""Execute a deliberately narrow subset of PostgreSQL queries on the demo database."""
import argparse
import json
import os

import psycopg
import sqlglot
from sqlglot import exp
from psycopg import sql as pgsql

from text_to_sql.config import load_config

FUNCTIONS = {"count", "sum", "avg", "min", "max", "coalesce", "date_trunc", "lower", "upper"}
MAX_ROWS = 100


def validate_sql(sql: str, config=None) -> str:
    config = config or load_config()
    try:
        statements = sqlglot.parse(sql, read="postgres")
    except sqlglot.errors.ParseError as exc:
        raise ValueError("Invalid PostgreSQL query") from exc
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise ValueError("Only one SELECT statement is allowed")
    tree = statements[0]
    # A strict subset avoids data-modifying CTEs, locking, and function side effects.
    forbidden = (exp.Insert, exp.Update, exp.Delete, exp.Create, exp.Drop, exp.Command, exp.Into, exp.Lock, exp.With, exp.Union)
    if any(isinstance(node, forbidden) for node in tree.walk()):
        raise ValueError("Query contains an unsupported operation")
    for table in tree.find_all(exp.Table):
        if table.catalog or (table.db and table.db.lower() != config.schema) or table.name.lower() not in config.tables:
            raise ValueError("Query references a table outside the approved schema")
    for function in tree.find_all(exp.Func):
        # SQLGlot represents PostgreSQL DATE_TRUNC as TimestampTrunc.
        if isinstance(function, (exp.And, exp.Or, exp.TimestampTrunc, exp.CurrentDate, exp.Case, exp.If, exp.Exists)):
            continue
        name = function.name if isinstance(function, exp.Anonymous) else function.sql_name()
        if name.lower() not in FUNCTIONS:
            raise ValueError(f"Function is not allowed: {name}")
    return tree.sql(dialect="postgres")


def execute_query(sql: str, dsn: str, config=None) -> dict:
    config = config or load_config()
    validated = validate_sql(sql, config)
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute("SET LOCAL statement_timeout = '3s'")
                cur.execute(pgsql.SQL("SET LOCAL search_path = {}, pg_catalog").format(pgsql.Identifier(config.schema)))
                cur.execute(validated)
                columns = [column.name for column in cur.description]
                rows = cur.fetchmany(MAX_ROWS + 1)
    return {"columns": columns, "rows": rows[:MAX_ROWS], "truncated": len(rows) > MAX_ROWS}


def execution_error(sql: str, dsn: str, config=None) -> str | None:
    """Return the database error for a query, or None if it runs; used as repair feedback."""
    try:
        execute_query(sql, dsn, config)
        return None
    except psycopg.Error as exc:
        return str(exc).strip().splitlines()[0]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a read-only SQL query against the demo database")
    parser.add_argument("sql", help="One SELECT query")
    args = parser.parse_args()
    dsn = os.environ.get("DATABASE_URL", "postgresql://sales_reader:local_reader@127.0.0.1:5432/sales")
    try:
        print(json.dumps(execute_query(args.sql, dsn), default=str, indent=2))
    except (ValueError, psycopg.Error) as exc:
        parser.exit(1, f"Query failed: {exc}\n")


if __name__ == "__main__":
    main()
