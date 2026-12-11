import json
import os
from pathlib import Path

import pytest

from text_to_sql.executor import execute_query, validate_sql
from text_to_sql.schema import inspect_schema


def test_reference_queries_are_validated():
    path = Path(__file__).resolve().parents[1] / "ml" / "evaluation" / "questions.json"
    questions = json.loads(path.read_text(encoding="utf-8"))
    assert len({question["id"] for question in questions}) == 10
    for question in questions:
        assert validate_sql(question["sql"])


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Set TEST_DATABASE_URL to the restricted demo account")
def test_reference_queries_against_demo_database():
    path = Path(__file__).resolve().parents[1] / "ml" / "evaluation" / "questions.json"
    questions = json.loads(path.read_text(encoding="utf-8"))
    results = {q["id"]: execute_query(q["sql"], os.environ["TEST_DATABASE_URL"]) for q in questions}
    assert results["q01"]["rows"] == [(4,)]
    assert results["q03"]["rows"][0][0] == 760
    assert results["q07"]["rows"][0][0] == 20
    assert results["q10"]["rows"] == [(1, 260), (2, 500), (3, 120), (5, 40)]


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Set TEST_DATABASE_URL to the restricted demo account")
def test_introspection_against_demo_database():
    schema = inspect_schema(os.environ["TEST_DATABASE_URL"])
    assert "sales.orders.id: integer, not null, primary key" in schema
    assert "sales.orders.customer_id -> sales.customers.id" in schema
