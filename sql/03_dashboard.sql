-- 03_dashboard.sql
-- Reads:  daily_revenue     Builds: dashboard (view)
-- Used by: app/app.py (the big number on screen)
--
-- The single figure the dashboard shows: today's online sales so far.
-- "Today" is the latest day with orders, so the view needs no clock. A partial load
-- keeps that day but makes the figure far too low: exactly the wrong number the agent
-- has to stop from reaching the screen.

CREATE OR REPLACE VIEW dashboard AS
SELECT
    day,
    revenue_eur AS online_sales_eur,
    orders      AS online_orders
FROM daily_revenue
WHERE channel = 'online'
  AND day = (SELECT max(day) FROM daily_revenue);
