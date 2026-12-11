-- Evaluation-only boundary dates, repeated line items, ties and zero activity.
INSERT INTO sales.categories VALUES (3, 'Furniture');
INSERT INTO sales.products VALUES (5, 3, 'Chair'), (6, 2, 'Folder');
INSERT INTO sales.customers VALUES (4, 'Mona', 'Dammam'), (5, 'Faris', 'Jeddah'), (6, 'Leila', 'Dammam');
INSERT INTO sales.orders VALUES
  (6, 4, '2025-12-31', 'completed'), (7, 4, '2026-01-31', 'completed'),
  (8, 2, '2026-02-01', 'completed'), (9, 3, '2026-02-28', 'completed'),
  (10, 4, '2026-03-01', 'completed'), (11, 5, '2026-02-15', 'cancelled'),
  (12, 1, '2026-02-28', 'completed'), (13, 4, '2026-01-01', 'cancelled');
INSERT INTO sales.order_items VALUES
  (8, 6, 5, 1, 50), (9, 7, 1, 1, 90), (10, 7, 1, 2, 100),
  (11, 8, 3, 2, 20), (12, 8, 4, 2, 5), (13, 9, 5, 2, 50),
  (14, 10, 2, 1, 500), (15, 11, 5, 3, 50), (16, 12, 4, 2, 5),
  (17, 13, 1, 1, 100);
INSERT INTO sales.payments VALUES
  (5, 6, 50, '2025-12-31'), (6, 7, 100, '2026-01-31'),
  (7, 7, 190, '2026-02-01'), (8, 8, 50, '2026-02-01'),
  (9, 9, 100, '2026-02-28'), (10, 10, 500, '2026-03-01'), (11, 12, 10, '2026-02-28');
INSERT INTO sales.refunds VALUES (2, 7, 10, '2026-02-01'), (3, 7, 20, '2026-02-02'), (4, 9, 50, '2026-03-01');
