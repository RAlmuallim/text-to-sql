import pytest

from text_to_sql.executor import validate_sql


@pytest.mark.parametrize("sql", [
    "SELECT name FROM products",
    "SELECT p.name, SUM(i.quantity * i.unit_price) FROM sales.products p JOIN sales.order_items i ON p.id = i.product_id GROUP BY p.name",
    "SELECT COUNT(*) FROM orders WHERE status = 'completed'",
    "SELECT id FROM orders WHERE status = 'completed' AND (customer_id = 1 OR customer_id = 2)",
    "SELECT DATE_TRUNC('month', ordered_at) FROM orders",
    "SELECT id FROM orders WHERE ordered_at < CURRENT_DATE",
    "SELECT CASE WHEN status = 'completed' THEN 1 ELSE 0 END FROM orders",
    "SELECT name FROM products p WHERE NOT EXISTS (SELECT 1 FROM order_items i WHERE i.product_id = p.id)",
])
def test_allows_analytical_queries(sql):
    assert validate_sql(sql)


@pytest.mark.parametrize("sql", [
    "DELETE FROM products",
    "SELECT * FROM products; DELETE FROM products",
    "SELECT * FROM pg_catalog.pg_user",
    "SELECT pg_sleep(10)",
    "SELECT DATE_TRUNC('month', pg_sleep(1)) FROM orders",
    "SELECT CASE WHEN id = 1 THEN pg_sleep(1) ELSE pg_sleep(2) END FROM orders",
    "SELECT id FROM orders WHERE status = 'completed' AND pg_sleep(1) IS NULL",
    "SELECT * INTO new_table FROM products",
    "WITH x AS (DELETE FROM products RETURNING *) SELECT * FROM x",
    "SELECT * FROM products FOR UPDATE",
])
def test_rejects_unsafe_queries(sql):
    with pytest.raises(ValueError):
        validate_sql(sql)
