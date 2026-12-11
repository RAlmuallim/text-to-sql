# Business definitions

- A completed order has status `completed`; cancelled orders are excluded from sales metrics.
- Gross sales are the sum of `order_items.quantity * order_items.unit_price` for completed orders.
- Net sales are gross sales minus refunds on completed orders. Refunds are recorded at order level and cannot be attributed to individual products.
- Payment amounts describe cash received, not product revenue. All amounts use the same fictional currency.
- Dates are fixed fixture dates. Evaluation questions use explicit dates for repeatability.
