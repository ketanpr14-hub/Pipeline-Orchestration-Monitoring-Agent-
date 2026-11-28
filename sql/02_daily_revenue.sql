-- 02_daily_revenue.sql
-- Reads:  clean_orders      Builds: daily_revenue (view)
-- Used by: 03_dashboard.sql (and, in real life, the demand forecast)
--
-- One row per day and channel. Sundays have no 'store' row: the shops are closed.

CREATE OR REPLACE VIEW daily_revenue AS
SELECT
    order_time::DATE              AS day,
    channel,
    count(*)                      AS orders,
    round(sum(amount_eur), 2)     AS revenue_eur
FROM clean_orders
GROUP BY day, channel
ORDER BY day, channel;
