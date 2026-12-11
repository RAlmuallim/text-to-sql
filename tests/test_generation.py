import io
import json
from unittest.mock import MagicMock

import pytest

from text_to_sql.generator import InvalidSQL, OllamaGenerator
from text_to_sql.schema import inspect_schema


def test_schema_contains_columns_keys_and_relationships(monkeypatch):
    connection = MagicMock()
    cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchall.side_effect = [
        [("orders", "id", "integer", "NO", True), ("orders", "customer_id", "integer", "NO", False), ("customers", "id", "integer", "NO", True)],
        [("orders", "customer_id", "customers", "id")],
    ]
    monkeypatch.setattr("text_to_sql.schema.psycopg.connect", lambda *a, **kw: connection)
    schema = inspect_schema("demo")
    assert "sales.orders.id: integer, not null, primary key" in schema
    assert "sales.orders.customer_id -> sales.customers.id" in schema


def fake_response(monkeypatch, content):
    response = json.dumps({"message": {"content": json.dumps(content)}}).encode()
    monkeypatch.setattr("text_to_sql.generator.urlopen", lambda request, timeout: io.BytesIO(response))


def test_generator_returns_validated_sql(monkeypatch):
    fake_response(monkeypatch, {"sql": "SELECT COUNT(*) FROM orders", "assumptions": [], "clarification": None})
    result = OllamaGenerator("test").generate("Count orders", "schema", "definitions")
    assert result.sql == "SELECT COUNT(*) FROM orders"


def test_generator_supplies_current_date_without_requiring_a_tool_call(monkeypatch):
    requests = []
    monkeypatch.setattr("text_to_sql.generator.call_tool", lambda name, args: "2026-11-01 (server timezone: UTC+03:00)")
    def capture(request, timeout):
        requests.append(json.loads(request.data))
        return io.BytesIO(json.dumps({"message": {"content": json.dumps({"sql": "SELECT 1", "assumptions": [], "clarification": None})}}).encode())
    monkeypatch.setattr("text_to_sql.generator.urlopen", capture)
    OllamaGenerator("test").generate("Orders last month", "schema", "definitions")
    assert "Current date: 2026-11-01 (server timezone: UTC+03:00)" in requests[0]["messages"][0]["content"]
    assert "from 2026-02-01 inclusive to 2026-03-01 exclusive" in requests[0]["messages"][0]["content"]


def test_generator_rejects_unsafe_sql(monkeypatch):
    fake_response(monkeypatch, {"sql": "DELETE FROM orders", "assumptions": [], "clarification": None})
    with pytest.raises(ValueError):
        OllamaGenerator("test").generate("Remove orders", "schema", "definitions")


def test_generator_returns_clarification(monkeypatch):
    fake_response(monkeypatch, {"sql": None, "assumptions": [], "clarification": "Which date?"})
    result = OllamaGenerator("test").generate("Show sales", "schema", "definitions")
    assert result.sql is None
    assert result.clarification == "Which date?"


def test_structured_generation_sends_requirements_to_sql_call(monkeypatch):
    requirements = {"output": ["number of orders"], "filters": ["status is completed"], "grouping": [], "ordering": [], "special_conditions": [], "clarification": None}
    responses = iter([requirements, {"sql": "SELECT COUNT(*) FROM orders WHERE status = 'completed'", "assumptions": [], "clarification": None}])
    requests = []
    def fake_open(request, timeout):
        requests.append(json.loads(request.data))
        return io.BytesIO(json.dumps({"message": {"content": json.dumps(next(responses))}}).encode())
    monkeypatch.setattr("text_to_sql.generator.urlopen", fake_open)
    result = OllamaGenerator("test").generate_structured("Count completed orders", "schema", "definitions")
    assert result.requirements == requirements
    assert "status is completed" in requests[1]["messages"][0]["content"]
    assert result.sql


def test_structured_generation_stops_when_clarification_needed(monkeypatch):
    generator = OllamaGenerator("test")
    requirements = {"output": [], "filters": [], "grouping": [], "ordering": [], "special_conditions": [], "clarification": "Which dates?"}
    monkeypatch.setattr(generator, "extract_requirements", lambda *args: requirements)
    monkeypatch.setattr(generator, "generate", lambda *args, **kwargs: pytest.fail("Must not generate SQL"))
    result = generator.generate_structured("Show data", "schema", "definitions")
    assert result.sql is None and result.clarification == "Which dates?"


def test_requirement_extraction_rejects_wrong_shape(monkeypatch):
    fake_response(monkeypatch, {"output": "not an array"})
    with pytest.raises(ValueError, match="arrays of strings"):
        OllamaGenerator("test").extract_requirements("question", "schema", "definitions")


def scripted(monkeypatch, contents):
    responses, requests = iter(contents), []
    def fake_open(request, timeout):
        requests.append(json.loads(request.data))
        return io.BytesIO(json.dumps({"message": {"content": json.dumps(next(responses))}}).encode())
    monkeypatch.setattr("text_to_sql.generator.urlopen", fake_open)
    return requests


def test_repair_feeds_validation_error_back(monkeypatch):
    requests = scripted(monkeypatch, [{"sql": "DELETE FROM orders", "assumptions": [], "clarification": None},
                                      {"sql": "SELECT COUNT(*) FROM orders", "assumptions": [], "clarification": None}])
    result = OllamaGenerator("test").generate_checked("Count orders", "schema", "definitions", attempts=2)
    assert result.sql == "SELECT COUNT(*) FROM orders"
    assert result.repairs[0]["sql"] == "DELETE FROM orders"
    assert "That SQL failed" in requests[1]["messages"][-1]["content"]


def test_repair_feeds_execution_error_back(monkeypatch):
    requests = scripted(monkeypatch, [{"sql": "SELECT nme FROM products", "assumptions": [], "clarification": None},
                                      {"sql": "SELECT name FROM products", "assumptions": [], "clarification": None}])
    check = lambda sql: 'column "nme" does not exist' if "nme" in sql else None
    result = OllamaGenerator("test").generate_checked("Product names", "schema", "definitions", check=check, attempts=2)
    assert result.sql == "SELECT name FROM products"
    assert 'column "nme" does not exist' in requests[1]["messages"][-1]["content"]


def test_repair_gives_up_after_attempts(monkeypatch):
    scripted(monkeypatch, [{"sql": "DELETE FROM orders", "assumptions": [], "clarification": None}] * 2)
    with pytest.raises(InvalidSQL):
        OllamaGenerator("test").generate_checked("Remove orders", "schema", "definitions", attempts=2)


def test_generator_validates_against_its_own_database_config(monkeypatch):
    from text_to_sql.config import DatabaseConfig
    fake_response(monkeypatch, {"sql": "SELECT name FROM singer", "assumptions": [], "clarification": None})
    config = DatabaseConfig("concert_singer", frozenset({"singer"}), {}, "")
    assert OllamaGenerator("test", config=config).generate("Singer names", "schema", "").sql == "SELECT name FROM singer"
