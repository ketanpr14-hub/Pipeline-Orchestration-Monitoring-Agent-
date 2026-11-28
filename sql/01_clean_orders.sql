-- 01_clean_orders.sql
-- Reads:  orders            Builds: clean_orders (view)
-- Used by: 02_daily_revenue.sql
--
-- Removes the orders that are not real sales:
--   * internal QA accounts (cust_id 999001-999999) place test orders every weekday
--   * zero or negative amounts
-- This is the first step that reads cust_id by name, so if the column is renamed upstream
-- (data/break_schema.py), the whole chain fails from here down.

CREATE OR REPLACE VIEW clean_orders AS
SELECT
    order_id,
    cust_id,
    order_time,
    amount_eur,
    channel
FROM orders
WHERE cust_id NOT BETWEEN 999001 AND 999999
  AND amount_eur > 0;
