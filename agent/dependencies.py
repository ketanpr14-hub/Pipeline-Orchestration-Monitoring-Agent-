"""Which table feeds which (from Quentin's SQL order in HANDOFF.md).

    from agent.dependencies import downstream
    downstream("orders")  # ['clean_orders', 'daily_revenue', 'dashboard', 'demand_forecast']
"""

DEPENDENCIES = {
    "orders": ["clean_orders"],                         # sql/01_clean_orders.sql
    "clean_orders": ["daily_revenue"],                  # sql/02_daily_revenue.sql
    "daily_revenue": ["dashboard", "demand_forecast"],  # sql/03_dashboard.sql; demand_forecast is named only
}


def downstream(table):
    """Every asset that depends on `table`, directly or indirectly, nearest first."""
    found, queue = [], list(DEPENDENCIES.get(table, []))
    while queue:
        child = queue.pop(0)
        if child not in found:
            found.append(child)
            queue.extend(DEPENDENCIES.get(child, []))
    return found
