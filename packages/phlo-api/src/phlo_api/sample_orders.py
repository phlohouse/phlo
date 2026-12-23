"""Made-up shop orders for someone who wants to try phlo before bringing their own data.

The first file is good. The second, for the day after, has one order without a
country, so there is something to practise fixing.
"""

from __future__ import annotations

import csv
import io
import random

FIRST_FILE = "orders.csv"
NEXT_FILE = "orders_2026-12-13.csv"
TABLE = "orders"
_HEADER = ("order_id", "customer", "country", "amount", "ordered_at", "coupon")
_COUNTRIES = ("US", "GB", "DE", "FR")


def _write(rows: list[tuple[object, ...]]) -> bytes:
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(_HEADER)
    writer.writerows(rows)
    return text.getvalue().encode()


def _order(chance: random.Random, number: int, day: int) -> tuple[object, ...]:
    country = chance.choices(_COUNTRIES, weights=(30, 28, 22, 20))[0]
    amount = f"{chance.uniform(12, 300):.2f}"
    return (number, f"cust{chance.randint(1, 60)}", country, amount, f"{day:02}/12/2026", "")


def first_file() -> bytes:
    """200 orders from the first twelve days of December, so every date reads two ways."""
    chance = random.Random(12)
    days = sorted(chance.randint(1, 12) for _ in range(200))
    return _write([_order(chance, number, day) for number, day in enumerate(days, start=1)])


def next_file() -> bytes:
    """23 orders from the day after; order 214 has no country."""
    chance = random.Random(13)
    orders = [_order(chance, number, 13) for number in range(201, 224)]
    orders[13] = (*orders[13][:2], "", *orders[13][3:])
    return _write(orders)
