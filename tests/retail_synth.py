"""SYNTHETIC retail data for tests and for checking notebook structure. It is made up, not UCI data and not Auxen data.

It imitates the awkward parts of the real file so the cross-checks are tested on realistic mess: many one-order customers
(huge ties in frequency), guest lines with no customer id, returns (invoice starting with C), exact duplicate lines,
non-product stock codes, zero prices, a customer count that does not divide by 5, a Christmas peak, and a last month that
stops part way through.
"""
from __future__ import annotations

import csv
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

FIRST_DAY = datetime(2009, 12, 1)
LAST_DAY = datetime(2011, 12, 9, 18, 0)          # the last month is partial, like the real file
SEASON = [0.80, 0.75, 0.90, 0.95, 1.00, 0.95, 0.90, 0.95, 1.10, 1.30, 1.60, 1.90]       # January to December
COUNTRIES = ["United Kingdom"] * 18 + ["Germany", "France", "EIRE"]
HEADER = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country"]


def write_synthetic_retail(path: Path | str, seed: int = 7, customers: int = 440, products: int = 150,
                           orders_per_month: int = 230) -> dict:
    """Write a CSV in the same shape as the UCI file. Returns small facts about what was written."""
    rng = np.random.default_rng(seed)
    customer_ids = [str(12000 + i) for i in range(customers)]
    weights = rng.lognormal(0, 1.2, customers)
    weights /= weights.sum()
    stock_codes = [f"{10000 + 7 * i}{'A' if i % 9 == 0 else ''}" for i in range(products)]
    prices = np.round(rng.lognormal(1.0, 0.7, products), 2)
    prices[::25] = np.round(prices[::25] + 0.0125, 4)             # a few 4-decimal prices, like a stress test for exact sums
    prices = np.maximum(prices, 0.1)
    rows, invoice = [], 500000
    month = FIRST_DAY
    n_months = 0
    while month <= LAST_DAY:
        next_month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
        last_day = min(next_month - timedelta(days=1), LAST_DAY)
        span_days = max((last_day - month).days, 1)
        growth = 1 + 0.015 * n_months
        n_orders = int(orders_per_month * SEASON[month.month - 1] * growth * rng.normal(1, 0.06) * (span_days / 30))
        for _ in range(max(n_orders, 1)):
            invoice += 1
            stamp = month + timedelta(days=int(rng.integers(0, span_days)), hours=int(rng.integers(8, 19)), minutes=int(rng.integers(0, 60)))
            stamp = min(stamp, LAST_DAY)
            customer = "" if rng.random() < 0.18 else customer_ids[int(rng.choice(customers, p=weights))]
            country = COUNTRIES[int(rng.integers(0, len(COUNTRIES)))]
            order = []
            for _ in range(int(rng.integers(1, 7))):
                p = int(rng.integers(0, products))
                order.append([str(invoice), stock_codes[p], f"PRODUCT {p}", int(rng.integers(1, 25)),
                              stamp.strftime("%Y-%m-%d %H:%M:%S"), f"{prices[p]:g}", customer, country])
            rows += order
            if rng.random() < 0.03 and customer:                              # a return of one line
                line = list(order[0])
                line[0], line[3] = f"C{invoice}", -int(line[3])
                rows.append(line)
            if rng.random() < 0.005:                                          # an exact duplicate line
                rows.append(list(order[0]))
            if rng.random() < 0.004:
                rows.append([str(invoice), "POST", "POSTAGE", 1, stamp.strftime("%Y-%m-%d %H:%M:%S"), "15", customer, country])
            if rng.random() < 0.003:
                rows.append([str(invoice), stock_codes[0], "PRODUCT 0", 1, stamp.strftime("%Y-%m-%d %H:%M:%S"), "0", customer, country])
        month = next_month
        n_months += 1
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerows(rows)
    return {"lines": len(rows), "months": n_months, "customers": customers, "products": products}
