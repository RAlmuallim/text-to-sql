from unittest.mock import Mock

import pytest

from text_to_sql.generator import Generation
from text_to_sql import web


def test_generate_uses_schema_and_business_definitions(monkeypatch):
    generator = Mock()
    generator.generate_checked.return_value = Generation("SELECT COUNT(*) FROM orders", [], None)
    monkeypatch.setattr(web, "inspect_schema", lambda dsn: "sales.orders.id")
    monkeypatch.setattr(web, "OllamaGenerator", lambda model, base_url: generator)
    result = web.generate({"question": " How many orders? ", "model": "example"})
    assert result["sql"] == "SELECT COUNT(*) FROM orders"
    assert generator.generate_checked.call_args.args[0:2] == ("How many orders?", "sales.orders.id")
    assert "Gross sales" in generator.generate_checked.call_args.args[2]


def test_run_uses_restricted_executor(monkeypatch):
    execute = Mock(return_value={"columns": ["name"], "rows": [("Keyboard",)], "truncated": False})
    monkeypatch.setattr(web, "execute_query", execute)
    result = web.run({"sql": "SELECT name FROM products"})
    assert result["rows"] == [("Keyboard",)]
    assert execute.call_args.args[0] == "SELECT name FROM products"


@pytest.mark.parametrize("data", [{}, {"question": " ", "model": "x"}, {"question": "test", "model": ""}])
def test_generate_requires_question_and_model(data):
    with pytest.raises(ValueError):
        web.generate(data)
