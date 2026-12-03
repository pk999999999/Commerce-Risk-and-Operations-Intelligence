"""Bounded CSV export helpers."""
from __future__ import annotations

import csv
import io

from app.store import connect


def spreadsheet_safe(value):
    """Keep user-controlled cells inert in common spreadsheet programs."""
    if isinstance(value, str) and value.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def stream_orders_csv(tenant_id: str):
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["order_id", "market", "amount", "currency", "order_at"])
    yield buffer.getvalue()

    with connect() as db:
        with db.cursor(name="orders_csv_export") as cur:
            cur.execute("SELECT order_id,market,amount,currency,order_at FROM orders WHERE tenant_id=%s ORDER BY order_id", (tenant_id,))
            while batch := cur.fetchmany(1000):
                buffer = io.StringIO()
                writer = csv.writer(buffer)
                for row in batch:
                    writer.writerow([spreadsheet_safe(row[field]) for field in ("order_id", "market", "amount", "currency", "order_at")])
                yield buffer.getvalue()
