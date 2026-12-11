import io
import json

import pytest

from text_to_sql.generator import OllamaGenerator
from text_to_sql.retrieval import retrieve_schema
from text_to_sql.toolkit import calculate, call_tool

SCHEMA = """Tables and columns:
sales.orders.id: integer, not null, primary key
sales.orders.customer_id: integer, not null
sales.orders.status: text, not null
sales.order_items.order_id: integer, not null
sales.order_items.product_id: integer, not null
sales.order_items.quantity: integer, not null
sales.order_items.unit_price: numeric, not null
sales.products.id: integer, not null, primary key
sales.products.category_id: integer, not null
sales.categories.id: integer, not null, primary key
sales.categories.name: text, not null
sales.payments.id: integer, not null, primary key
Foreign keys:
sales.order_items.order_id -> sales.orders.id
sales.order_items.product_id -> sales.products.id
sales.products.category_id -> sales.categories.id"""


def test_retrieval_adds_relationship_paths_and_sales_status():
    context, tables = retrieve_schema("gross sales by category", SCHEMA)
    assert {"orders", "order_items", "products", "categories"} <= set(tables)
    assert "sales.order_items.product_id -> sales.products.id" in context
    assert "sales.payments.id" not in context


def test_retrieval_falls_back_when_question_has_no_matching_terms():
    context, tables = retrieve_schema("xyzzy", SCHEMA)
    assert "sales.orders.id" in context and "sales.payments.id" in context
    assert "payments" in tables


def test_calculator_uses_bounded_arithmetic():
    assert calculate("(100 + 20) / 4") == "30"
    for expression in ("__import__('os')", "2 ** 100", "1 / 0", "1e999999"):
        with pytest.raises(ValueError):
            calculate(expression)
    with pytest.raises(ValueError):
        call_tool("unknown", {})


def test_ollama_tool_round_trip(monkeypatch):
    payloads = []
    responses = iter([
        {"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "calculate", "arguments": {"expression": "12 * 2"}}}]}},
        {"message": {"role": "assistant", "content": json.dumps({"sql": "SELECT 24", "assumptions": [], "clarification": None})}},
    ])
    def fake_open(request, timeout):
        payloads.append(json.loads(request.data))
        return io.BytesIO(json.dumps(next(responses)).encode())
    monkeypatch.setattr("text_to_sql.generator.urlopen", fake_open)
    result = OllamaGenerator("test").generate("calculate", SCHEMA, "definitions")
    assert result.sql == "SELECT 24"
    assert result.tool_calls[0]["result"] == "24"
    assert payloads[1]["messages"][-1] == {"role": "tool", "tool_name": "calculate", "content": "24"}


def test_current_date_returns_server_timezone():
    assert "server timezone:" in call_tool("current_date", {})
