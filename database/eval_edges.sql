-- A city with only cancelled orders exposes filters that undo a LEFT JOIN.
-- A refund on that cancelled order exposes uncorrelated/correlated query mistakes.
INSERT INTO sales.customers VALUES (20, 'Huda', 'Abha');
INSERT INTO sales.orders VALUES (20, 20, '2026-02-15', 'cancelled');
INSERT INTO sales.order_items VALUES (20, 20, 1, 1, 100);
INSERT INTO sales.refunds VALUES (20, 20, 100, '2026-02-16');
