"""A small online shop to practise on.

It plays the systems that a data team loads from: the shop's own database
(``source/shop.db``) and a payment company that sends one CSV file per day
(``source/payments/``). The same dates always give the same orders.

    python shop.py open
    python shop.py trade 2025-03-03 2025-03-09
    python shop.py trade yesterday
    python shop.py trouble late-order 2025-03-18

"trouble" makes something go wrong on a day that was traded, and "repair" puts the
source right again. The pages under docs/learn use both.
"""

from __future__ import annotations

import argparse
import csv
import random
import sqlite3
from datetime import date, datetime, time, timedelta
from pathlib import Path

from phlo.config.project import project_timezone

SOURCE = Path(__file__).resolve().parent / "source"

TABLES = """
create table customers (
    customer_id text primary key, name text, email text, city text, updated_at text);
create table products (
    product_id text primary key, name text, category text, price real, updated_at text);
create table orders (
    order_id integer primary key, customer_id text, status text, ordered_at text, updated_at text);
create table order_items (
    item_id text primary key, order_id integer, product_id text, quantity integer,
    unit_price real);
"""

CUSTOMERS = [
    ("Ada", "Leeds"),
    ("Ben", "Cardiff"),
    ("Cem", "Leeds"),
    ("Dina", "Glasgow"),
    ("Eli", "Bristol"),
    ("Fay", "Cardiff"),
    ("Gus", "York"),
    ("Hana", "Bristol"),
    ("Ivo", "Glasgow"),
    ("Jo", "York"),
    ("Kit", "Leeds"),
    ("Lea", "Bristol"),
]

PRODUCTS = [
    ("Teapot", "Kitchen", 24.0),
    ("Mug", "Kitchen", 9.5),
    ("Kettle", "Kitchen", 42.0),
    ("Green tea", "Tea", 6.0),
    ("Black tea", "Tea", 5.5),
    ("Mint tea", "Tea", 5.0),
    ("Notebook", "Paper", 7.0),
    ("Postcards", "Paper", 4.0),
]

OPENED = "2025-03-01T09:00:00"
# Ada moves house on this day, which is what customer history is for.
ADA_MOVES = date(2025, 3, 11)


def connect() -> sqlite3.Connection:
    """Open the shop's database."""
    if not (SOURCE / "shop.db").is_file():
        raise SystemExit("The shop is not open yet. Run: python shop.py open")
    return sqlite3.connect(SOURCE / "shop.db")


def open_shop() -> None:
    """Create the database, with customers and products but no orders."""
    if (SOURCE / "shop.db").exists():
        raise SystemExit("The shop is open already. Delete the folder source/ to start again.")
    (SOURCE / "payments").mkdir(parents=True, exist_ok=True)
    database = sqlite3.connect(SOURCE / "shop.db")
    with database:
        database.executescript(TABLES)
        database.executemany(
            "insert into customers values (?, ?, ?, ?, ?)",
            [
                (f"C{number:02}", name, f"{name.lower()}@example.com", city, OPENED)
                for number, (name, city) in enumerate(CUSTOMERS, 1)
            ],
        )
        database.executemany(
            "insert into products values (?, ?, ?, ?, ?)",
            [
                (f"P{number:02}", name, category, price, OPENED)
                for number, (name, category, price) in enumerate(PRODUCTS, 1)
            ],
        )
    database.close()
    print(f"The shop is open: {len(CUSTOMERS)} customers, {len(PRODUCTS)} products.")


def trade(day: date) -> None:
    """Play one day: new orders, and changes to older ones."""
    database = connect()
    with database:
        if database.execute(
            "select 1 from orders where ordered_at like ?", (f"{day}%",)
        ).fetchone():
            print(f"{day}  already traded")
            return
        chance = random.Random(day.toordinal())
        if day == ADA_MOVES:
            database.execute(
                "update customers set city = 'York', updated_at = ? where name = 'Ada'",
                (f"{day}T08:30:00",),
            )
        returned = _return_some(database, day, chance)
        payments = [
            _order(database, day, number, chance) for number in range(1, chance.randint(14, 22) + 1)
        ]
    database.close()
    with (SOURCE / "payments" / f"{day}.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["payment_id", "order_id", "method", "amount", "paid_at"])
        writer.writerows(payments)
    print(f"{day}  {len(payments)} orders, {returned} returned")


def trouble(kind: str, day: date) -> None:
    """Make one thing go wrong on a day that was traded."""
    file = SOURCE / "payments" / f"{day}.csv"
    database = connect()
    if not file.is_file():
        raise SystemExit(f"The shop has not traded on {day}. Run: python shop.py trade {day}")
    with database:
        if kind == "late-order":
            print(_late_order(database, day, file))
        elif kind == "bad-item":
            item = f"{_order_id(day, 1)}-1"
            database.execute(
                "update order_items set quantity = -abs(quantity) where item_id = ?", (item,)
            )
            [(quantity,)] = database.execute(
                "select quantity from order_items where item_id = ?", (item,)
            )
            print(f"{day}  item {item} now has a quantity of {quantity}")
        elif kind == "missing-payments":
            file.rename(file.with_suffix(".late"))
            print(f"{day}  the payment file did not arrive")
        elif kind == "sent-twice":
            lines = file.read_text(encoding="utf-8").splitlines(keepends=True)
            file.write_text("".join(lines + lines[1:]), encoding="utf-8")
            print(f"{day}  the payment file holds every payment twice")
        elif kind == "new-column":
            database.execute("alter table orders add column channel text default 'web'")
            database.execute("update orders set channel = 'app' where order_id % 3 = 0")
            print("The orders table has a new column: channel")
    database.close()


def _order_id(day: date, number: int) -> int:
    """The number of a day's order: the same every time, whichever days were traded."""
    return (day - date(2025, 1, 1)).days * 100 + number


def _late_order(database: sqlite3.Connection, day: date, file: Path) -> str:
    """An order taken two days ago on a phone that was offline until today."""
    order_id = _order_id(day, 99)
    ordered = f"{day - timedelta(days=2)}T16:20:00"
    database.execute(
        "insert into orders (order_id, customer_id, status, ordered_at, updated_at)"
        " values (?, 'C03', 'paid', ?, ?)",
        (order_id, ordered, f"{day}T09:05:00"),
    )
    database.execute(
        "insert into order_items values (?, ?, 'P03', 1, 42.0)", (f"{order_id}-1", order_id)
    )
    with file.open("a", newline="", encoding="utf-8") as payments:
        csv.writer(payments).writerow(
            [f"PAY-{order_id}", order_id, "card", 42.0, f"{day}T09:05:00"]
        )
    return f"{day}  order {order_id} arrived, which was placed on {ordered[:10]}"


def repair() -> None:
    """Put right what the shop itself can: a bad quantity and a payment file that was late."""
    database = connect()
    with database:
        fixed = database.execute(
            "update order_items set quantity = -quantity where quantity < 0"
        ).rowcount
    database.close()
    arrived = [file.rename(file.with_suffix(".csv")) for file in SOURCE.glob("payments/*.late")]
    print(f"Repaired {fixed} items, and {len(arrived)} payment files arrived.")


def _order(
    database: sqlite3.Connection, day: date, number: int, chance: random.Random
) -> list[object]:
    """Add one order with its items, and return its payment."""
    at = datetime.combine(day, time(8)) + timedelta(minutes=chance.randint(0, 13 * 60))
    order_id = _order_id(day, number)
    customer = f"C{chance.randint(1, len(CUSTOMERS)):02}"
    database.execute(
        "insert into orders (order_id, customer_id, status, ordered_at, updated_at)"
        " values (?, ?, 'paid', ?, ?)",
        (order_id, customer, at.isoformat(), at.isoformat()),
    )
    total = 0.0
    for line, product in enumerate(chance.sample(range(len(PRODUCTS)), chance.randint(1, 3)), 1):
        quantity, price = chance.choice([1, 1, 1, 2, 3]), PRODUCTS[product][2]
        total += quantity * price
        database.execute(
            "insert into order_items values (?, ?, ?, ?, ?)",
            (f"{order_id}-{line}", order_id, f"P{product + 1:02}", quantity, price),
        )
    method = chance.choice(["card", "card", "wallet"])
    return [f"PAY-{order_id}", order_id, method, total, at.isoformat()]


def _return_some(database: sqlite3.Connection, day: date, chance: random.Random) -> int:
    """Mark a few orders of the three days before as returned."""
    rows = database.execute(
        "select order_id from orders where status = 'paid'"
        " and ordered_at >= ? and ordered_at < ? order by order_id",
        (str(day - timedelta(days=3)), str(day)),
    ).fetchall()
    back = [order_id for (order_id,) in rows if chance.random() < 0.04]
    database.executemany(
        "update orders set status = 'returned', updated_at = ? where order_id = ?",
        [(f"{day}T07:45:00", order_id) for order_id in back],
    )
    return len(back)


def _day(text: str) -> date:
    """Read a day from the command line. Yesterday is the day that phlo loads by default."""
    if text == "yesterday":
        return datetime.now(project_timezone(SOURCE.parent)).date() - timedelta(days=1)
    return date.fromisoformat(text)


def main(argv: list[str] | None = None) -> None:
    """Read the command line."""
    parser = argparse.ArgumentParser(description="Run a small online shop.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("open", help="create the shop's database")
    trading = commands.add_parser("trade", help="play some days")
    trading.add_argument("first", type=_day, help="first day, as YYYY-MM-DD, or yesterday")
    trading.add_argument("last", type=_day, nargs="?", help="last day")
    wrong = commands.add_parser("trouble", help="make something go wrong")
    wrong.add_argument(
        "kind",
        choices=["late-order", "bad-item", "missing-payments", "sent-twice", "new-column"],
    )
    wrong.add_argument("day", type=_day, help="a day that was traded")
    commands.add_parser("repair", help="put the bad item and the missing payments right")
    args = parser.parse_args(argv)
    if args.command == "open":
        open_shop()
        return
    if args.command == "trouble":
        trouble(args.kind, args.day)
        return
    if args.command == "repair":
        repair()
        return
    day, last = args.first, args.last or args.first
    while day <= last:
        trade(day)
        day += timedelta(days=1)


if __name__ == "__main__":
    main()
