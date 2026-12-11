CREATE SCHEMA sales;
CREATE TABLE sales.categories (id integer PRIMARY KEY, name text NOT NULL);
CREATE TABLE sales.products (id integer PRIMARY KEY, category_id integer NOT NULL REFERENCES sales.categories(id), name text NOT NULL);
CREATE TABLE sales.customers (id integer PRIMARY KEY, name text NOT NULL, city text NOT NULL);
CREATE TABLE sales.orders (id integer PRIMARY KEY, customer_id integer NOT NULL REFERENCES sales.customers(id), ordered_at date NOT NULL, status text NOT NULL CHECK (status IN ('completed', 'cancelled')));
CREATE TABLE sales.order_items (id integer PRIMARY KEY, order_id integer NOT NULL REFERENCES sales.orders(id), product_id integer NOT NULL REFERENCES sales.products(id), quantity integer NOT NULL CHECK (quantity > 0), unit_price numeric(10,2) NOT NULL CHECK (unit_price >= 0));
CREATE TABLE sales.payments (id integer PRIMARY KEY, order_id integer NOT NULL REFERENCES sales.orders(id), amount numeric(10,2) NOT NULL, paid_at date NOT NULL);
CREATE TABLE sales.refunds (id integer PRIMARY KEY, order_id integer NOT NULL REFERENCES sales.orders(id), amount numeric(10,2) NOT NULL, refunded_at date NOT NULL);

INSERT INTO sales.categories VALUES (1, 'Electronics'), (2, 'Office');
INSERT INTO sales.products VALUES (1, 1, 'Keyboard'), (2, 1, 'Monitor'), (3, 2, 'Notebook'), (4, 2, 'Pen');
INSERT INTO sales.customers VALUES (1, 'Aisha', 'Riyadh'), (2, 'Omar', 'Jeddah'), (3, 'Sara', 'Riyadh');
INSERT INTO sales.orders VALUES (1, 1, '2026-01-10', 'completed'), (2, 2, '2026-01-15', 'completed'), (3, 1, '2026-02-03', 'completed'), (4, 3, '2026-02-10', 'cancelled'), (5, 3, '2026-02-20', 'completed');
INSERT INTO sales.order_items VALUES (1, 1, 1, 2, 100), (2, 1, 3, 3, 20), (3, 2, 2, 1, 500), (4, 3, 1, 1, 100), (5, 3, 4, 4, 5), (6, 4, 2, 1, 500), (7, 5, 3, 2, 20);
INSERT INTO sales.payments VALUES (1, 1, 260, '2026-01-10'), (2, 2, 500, '2026-01-15'), (3, 3, 120, '2026-02-03'), (4, 5, 40, '2026-02-20');
INSERT INTO sales.refunds VALUES (1, 3, 20, '2026-02-08');

CREATE ROLE sales_reader LOGIN PASSWORD 'local_reader' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
REVOKE ALL ON DATABASE sales FROM PUBLIC;
GRANT CONNECT ON DATABASE sales TO sales_reader;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA sales TO sales_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA sales TO sales_reader;
ALTER ROLE sales_reader SET search_path = sales, pg_catalog;
ALTER ROLE sales_reader SET default_transaction_read_only = on;
ALTER ROLE sales_reader SET statement_timeout = '3s';
