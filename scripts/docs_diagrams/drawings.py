"""Every diagram in the documentation, one function per file in ``docs/images``."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .canvas import INK, MUTED, TONES, Diagram

if TYPE_CHECKING:
    from collections.abc import Callable

DRAWINGS: dict[str, Callable[[], Diagram]] = {}


def drawing(name: str) -> Callable[[Callable[[], Diagram]], Callable[[], Diagram]]:
    """Register a function as the source of ``docs/images/<name>.svg``."""

    def register(draw: Callable[[], Diagram]) -> Callable[[], Diagram]:
        if name in DRAWINGS:
            raise ValueError(f"two drawings are called {name}")
        DRAWINGS[name] = draw
        return draw

    return register


# --- The big picture -------------------------------------------------------


@drawing("data-engineering-lifecycle")
def lifecycle() -> Diagram:
    d = Diagram("The steps from a source to an answer, and the tool phlo uses for each")
    for x, name in ((20, "Shop database"), (156, "Payment API"), (292, "Files")):
        d.box(x, 20, 128, 40, name, size=14)
        d.path((x + 64, 60), (150, 92), dashed=True)
    steps = [
        ("Ingest", "Fetch the data. dlt", "blue"),
        ("Store", "Keep it in tables. Iceberg", "blue"),
        ("Transform", "Turn it into answers. dbt", "blue"),
        ("Serve", "Queries, charts, files. Trino", "green"),
    ]
    for number, (name, note, tone) in enumerate(steps):
        y = 96 + number * 76
        d.box(20, y, 260, 54, name, note, tone=tone)
        if number:
            d.path((150, y - 22), (150, y - 3))
    d.rect(304, 96, 116, 282, tone="violet", dashed=True)
    for y, name, tool in (
        (140, "Check", "Pandera"),
        (228, "Run on time", "Dagster"),
        (316, "Watch", "Observatory"),
    ):
        d.text(362, y, name, color=TONES["violet"][2], bold=True, anchor="middle")
        d.text(362, y + 19, tool, size=13, anchor="middle")
    d.text(20, 404, "The steps on the right belong to every step on the left.", size=13)
    return d


@drawing("how-phlo-works")
def how_phlo_works() -> Diagram:
    d = Diagram("What happens to a table called raw.events when phlo runs your code")
    d.box(20, 20, 180, 60, "Your code", "domains/", tone="violet")
    d.box(240, 20, 180, 60, "phlo run", "or a schedule", tone="violet")
    d.path((110, 80), (110, 107))
    d.path((330, 80), (330, 107))
    d.box(20, 110, 400, 50, "Dagster starts a run", "and records every step below", tone="plain")
    steps = [
        ("Fetch the rows for the day", "your function, with dlt"),
        ("Check them", "the schema, with Pandera"),
        ("Write them", "Iceberg files in MinIO, listed in Nessie"),
    ]
    for number, (name, note) in enumerate(steps):
        y = 186 + number * 76
        d.path((160, y - 24), (160, y - 3))
        d.box(20, y, 280, 52, name, note, tone="blue")
    d.path((300, 288), (333, 288), tone="red", dashed=True)
    d.box(336, 262, 84, 52, "Bad rows", "stop here", tone="red", size=13)
    d.path((115, 390), (115, 413))
    d.path((240, 390), (240, 413))
    d.box(20, 416, 190, 54, "Trino", "answers your queries", tone="green")
    d.box(230, 416, 190, 54, "Observatory", "shows tables and runs", tone="green")
    return d


@drawing("warehouse-lake-lakehouse")
def warehouse_lake_lakehouse() -> Diagram:
    d = Diagram("A warehouse, a data lake and a lakehouse compared")
    d.heading(34, "Warehouse")
    d.text(420, 34, "one product does it all", size=13, anchor="end")
    d.rect(20, 46, 400, 76, tone="plain")
    d.box(34, 60, 176, 48, "Its query engine", tone="violet", size=14)
    d.box(230, 60, 176, 48, "Its own storage", tone="blue", size=14)
    d.heading(158, "Data lake")
    d.text(420, 158, "files that any tool can open", size=13, anchor="end")
    d.rect(20, 170, 400, 76, tone="plain")
    for number, name in enumerate(("a.csv", "b.json", "c.parquet", "d.csv")):
        d.box(34 + number * 94, 186, 88, 44, name, mono=True, tone="blue", size=13)
    d.heading(282, "Lakehouse")
    d.text(420, 282, "files, with tables on top", size=13, anchor="end")
    d.rect(20, 294, 400, 204, tone="plain")
    for number, name in enumerate(("Trino", "DuckDB", "Spark")):
        d.box(34 + number * 126, 308, 120, 40, name, tone="violet", size=14)
        d.path((94 + number * 126, 348), (94 + number * 126, 367))
    d.box(
        34,
        370,
        372,
        50,
        "Table format and catalogue",
        "columns, versions, which files belong",
        tone="green",
    )
    d.path((220, 420), (220, 435))
    for number in range(4):
        d.box(34 + number * 94, 438, 88, 44, "parquet", mono=True, tone="blue", size=13)
    return d


@drawing("batch-and-streaming")
def batch_and_streaming() -> Diagram:
    d = Diagram("Batch, micro-batch and streaming: when events reach the table")
    events = [30, 62, 84, 120, 158, 176, 214, 240, 262, 300, 332, 356, 398]
    rows = [
        ("Batch", "collect, then load once", [(20, 420)], "blue"),
        (
            "Micro-batch",
            "the same, every few minutes",
            [(20, 136), (140, 278), (282, 420)],
            "green",
        ),
    ]
    y = 34
    for name, note, groups, tone in rows:
        d.heading(y, name)
        d.text(420, y, note, size=13, anchor="end")
        for left, right in groups:
            d.rect(left, y + 14, right - left, 32, tone="ghost", dashed=True)
        for x in events:
            d.dot(x, y + 30, tone=tone)
        for left, right in groups:
            middle = (left + right) / 2
            d.path((middle, y + 48), (middle, y + 67))
            d.box(middle - 45, y + 70, 90, 30, "Load", tone=tone, size=14)
        y += 136
    d.heading(y, "Streaming")
    d.text(420, y, "each event by itself", size=13, anchor="end")
    for x in events:
        d.dot(x, y + 30, tone="violet")
        d.path((x, y + 40), (x, y + 61), tone="violet")
    d.box(20, y + 66, 400, 30, "A program that never stops", tone="violet", size=14)
    d.text(20, y + 124, "time", size=13)
    d.path((54, y + 120), (418, y + 120), width=1.5)
    return d


# --- Storing data ----------------------------------------------------------


@drawing("rows-and-columns")
def rows_and_columns() -> Diagram:
    d = Diagram("The same table stored by row and by column, and what a sum has to read")
    data = [("1", "Ada", "DE", "20"), ("2", "Ben", "FR", "35"), ("3", "Cem", "DE", "15")]
    columns = [("id", 70), ("name", 120), ("country", 110), ("amount", 100)]
    d.text(20, 32, "Question: what is the sum of amount?", color=INK, bold=True, size=15)
    bottom = d.table(20, 46, columns, data, cells_tone={(r, 3): "amber" for r in range(3)})

    def strip(y: float, order: list[tuple[int, int]]) -> None:
        for place, (row, column) in enumerate(order):
            x = 20 + place * 33.4
            d.box(
                x,
                y,
                32,
                32,
                data[row][column],
                tone="amber" if column == 3 else "plain",
                size=12,
                mono=True,
            )

    y = bottom + 34
    d.heading(y, "Stored by row")
    d.text(420, y, "PostgreSQL, MySQL", size=13, anchor="end")
    strip(y + 12, [(r, c) for r in range(3) for c in range(4)])
    d.text(20, y + 64, "All of it is read to find the three amounts.", size=13)
    y += 100
    d.heading(y, "Stored by column")
    d.text(420, y, "Parquet, so Iceberg and DuckLake", size=13, anchor="end")
    strip(y + 12, [(r, c) for c in range(4) for r in range(3)])
    d.path((321, y + 50), (419, y + 50), tone="amber", head=False, width=3)
    d.text(20, y + 68, "Only the last part is read. The rest is skipped.", size=13)
    return d


@drawing("table-versions")
def table_versions() -> Diagram:
    d = Diagram("A table is a list of files, and each change makes a new list")
    d.box(20, 20, 400, 48, "Catalogue: raw.orders is at version 3", tone="violet", size=14)
    versions = [
        (20, "Version 1", "Monday", [67]),
        (158, "Version 2", "Tuesday", [67, 169]),
        (296, "Version 3", "a correction", [67, 271, 373]),
    ]
    for x, name, note, files in versions:
        now = name == "Version 3"
        d.box(x, 100, 124, 54, name, note, tone="green" if now else "plain", size=14)
        for target in files:
            d.path(
                (x + 62, 154),
                (target, 215),
                tone="green" if now else None,
                dashed=not now,
                width=1.5,
            )
    d.path((358, 68), (358, 97), tone="green")
    for x, name, tone in (
        (20, "file A", "blue"),
        (122, "file B", "ghost"),
        (224, "file C", "blue"),
        (326, "file D", "blue"),
    ):
        d.box(x, 218, 94, 40, name, tone=tone, mono=True, size=13, dashed=tone == "ghost")
    d.text(20, 284, "File C replaces file B. File B stays until clean-up, so", size=13)
    d.text(20, 302, "you can still read the table as it was on Tuesday.", size=13)
    return d


@drawing("partition-pruning")
def partition_pruning() -> Diagram:
    d = Diagram("A query for one day skips the files of all other days")
    d.box(20, 20, 400, 44, "where day = '2025-01-15'", mono=True, tone="violet", size=14)
    days = ["2025-01-13", "2025-01-14", "2025-01-15", "2025-01-16"]
    for number, day in enumerate(days):
        y = 92 + number * 52
        hit = day.endswith("15")
        tone = "green" if hit else "ghost"
        d.rect(20, y, 296, 42, tone=tone, dashed=not hit)
        d.text(32, y + 26, day, size=13, mono=True, color=TONES[tone][2])
        for part in range(3):
            d.rect(148 + part * 54, y + 9, 46, 24, tone="blue" if hit else "ghost", radius=4)
        d.text(330, y + 26, "read" if hit else "skipped", color=TONES[tone][2], bold=hit)
    return d


@drawing("compact-small-files")
def compact_small_files() -> Diagram:
    d = Diagram("Compaction rewrites many small files into a few large ones")
    d.heading(34, "After three months of loads")
    for row in range(3):
        for column in range(16):
            d.rect(20 + column * 25.2, 48 + row * 25, 20, 20, tone="amber", radius=3)
    d.text(20, 140, "2,000 small files. Opening them takes most of the time.", size=13)
    d.path((220, 152), (220, 175))
    d.box(130, 178, 180, 34, "Compact", tone="violet", size=14)
    d.path((220, 212), (220, 235))
    d.heading(256, "Afterwards")
    for column in range(3):
        d.rect(20 + column * 136, 268, 128, 44, tone="green", radius=4)
    d.text(20, 336, "A few large files with exactly the same rows.", size=13)
    return d


@drawing("reads-during-a-write")
def reads_during_a_write() -> Diagram:
    d = Diagram("Readers see a table before or after a write, never halfway")
    d.text(20, 32, "Maria's load", bold=True, color=TONES["blue"][2])
    d.rect(20, 44, 236, 34, tone="blue")
    d.text(138, 66, "writes new files", size=13, anchor="middle", color=TONES["blue"][2])
    d.path((256, 61), (277, 61))
    d.dot(286, 61, tone="green", radius=8)
    d.text(302, 58, "commit:", size=13, bold=True, color=TONES["green"][2])
    d.text(302, 75, "switch in one step", size=13)
    d.path((286, 74), (286, 252), tone="green", dashed=True, head=False)
    d.text(20, 112, "The table", bold=True, color=INK)
    d.box(20, 124, 258, 36, "Version 7", tone="plain", size=14)
    d.box(294, 124, 126, 36, "Version 8", tone="green", size=14)
    for x, version, tone in (
        (50, "sees 7", "plain"),
        (160, "sees 7", "plain"),
        (330, "sees 8", "green"),
    ):
        d.path((x + 30, 189), (x + 30, 164), tone=tone if tone != "plain" else None)
        d.pill(x - 4, 192, version, tone=tone)
    d.text(20, 240, "People who read", bold=True, color=INK)
    d.path((20, 256), (418, 256), width=1.5)
    d.text(20, 276, "time", size=13)
    return d


@drawing("how-a-query-runs")
def how_a_query_runs() -> Diagram:
    d = Diagram("How a query engine splits a query over workers that read files")
    d.box(20, 20, 400, 40, "select country, sum(amount) ...", mono=True, tone="violet", size=14)
    d.path((220, 60), (220, 83))
    d.box(60, 86, 320, 52, "Coordinator", "makes a plan and picks the files", tone="plain")
    for number in range(3):
        x = 20 + number * 138
        d.path((220, 138), (x + 62, 169))
        d.box(x, 172, 124, 52, f"Worker {number + 1}", "adds up its part", tone="blue", size=14)
        d.path((x + 40, 275), (x + 40, 227), dashed=True, width=1.5)
        d.path((x + 84, 275), (x + 84, 227), dashed=True, width=1.5)
        for half in range(2):
            d.rect(x + 20 + half * 44, 278, 38, 34, tone="green", radius=4)
    d.text(20, 338, "Compute, above: only needed while a query runs.", size=13)
    d.text(20, 357, "Storage, below: files that stay. Each can grow by itself.", size=13)
    return d


# --- Getting data in -------------------------------------------------------


@drawing("etl-and-elt")
def etl_and_elt() -> Diagram:
    d = Diagram("ETL changes data before it is stored, ELT stores it first")
    d.heading(34, "ETL: change, then store")
    d.box(20, 48, 100, 48, "Source")
    d.path((120, 72), (145, 72))
    d.box(148, 48, 124, 48, "Change it", tone="amber")
    d.path((272, 72), (297, 72))
    d.box(300, 48, 120, 48, "Useful table", tone="green", size=14)
    d.text(20, 120, "Whatever the change threw away is gone.", size=13)
    d.heading(166, "ELT: store, then change")
    d.box(20, 180, 100, 48, "Source")
    d.path((120, 204), (145, 204))
    d.box(148, 180, 124, 48, "Raw table", tone="blue")
    d.path((210, 228), (210, 257))
    d.box(148, 260, 124, 48, "SQL model", tone="amber")
    d.path((272, 284), (297, 284))
    d.box(300, 260, 120, 48, "Useful table", tone="green", size=14)
    d.path((360, 308), (360, 332), (210, 332), (210, 311), dashed=True)
    d.text(20, 356, "Made a mistake? Fix the SQL and build it again.", size=13)
    return d


@drawing("full-and-incremental-loads")
def full_and_incremental() -> Diagram:
    d = Diagram("What a full load, an incremental load and a change feed copy each night")
    nights = ("Monday", "Tuesday", "Wednesday")

    def bars(y: float, name: str, note: str, copied: list[list[bool]]) -> None:
        d.heading(y, name)
        d.text(420, y, note, size=13, anchor="end")
        for row, night in enumerate(nights):
            top = y + 12 + row * 28
            d.text(20, top + 17, night, size=13)
            for place, moved in enumerate(copied[row]):
                d.rect(
                    110 + place * 52,
                    top,
                    46,
                    22,
                    tone="blue" if moved else "ghost",
                    radius=4,
                    dashed=not moved,
                )

    bars(34, "Full load", "everything, every time", [[True] * 4, [True] * 5, [True] * 6])
    bars(
        164,
        "Incremental load",
        "only what is new",
        [[True] * 4, [False] * 4 + [True], [False] * 5 + [True]],
    )
    d.heading(294, "Change feed (CDC)")
    d.text(420, 294, "each change, also deletes", size=13, anchor="end")
    for row, (kind, what, tone) in enumerate(
        (
            ("insert", "order 104, 50.00", "green"),
            ("update", "order 101, 20.00 to 25.00", "amber"),
            ("delete", "order 99", "red"),
        )
    ):
        top = 306 + row * 32
        d.box(20, top, 80, 26, kind, tone=tone, mono=True, size=13)
        d.text(112, top + 18, what, size=13, color=INK)
    d.rect(20, 418, 22, 14, tone="blue", radius=3)
    d.text(50, 430, "copied", size=13)
    d.rect(130, 418, 22, 14, tone="ghost", radius=3, dashed=True)
    d.text(160, 430, "already there, left alone", size=13)
    return d


@drawing("late-data")
def late_data() -> Diagram:
    d = Diagram("An order made before midnight arrives after it, and a lookback catches it")
    d.text(20, 32, "Order 104", color=INK, bold=True, size=15)
    d.text(20, 58, "happened", size=13)
    d.text(20, 120, "arrived", size=13)
    d.path((20, 76), (418, 76), width=1.5)
    d.path((20, 138), (298, 138), head=False, width=1.5)
    d.dot(176, 76, tone="amber", radius=8)
    d.text(176, 58, "14 Jan, 22:30", size=13, anchor="middle", color=TONES["amber"][2])
    d.dot(316, 138, tone="amber", radius=8)
    d.text(332, 142, "15 Jan, 08:00", size=13, color=TONES["amber"][2])
    d.path((182, 84), (307, 131), tone="amber", dashed=True)
    d.path((220, 68), (220, 152), dashed=True, head=False)
    d.text(220, 168, "midnight", size=13, anchor="middle")
    d.heading(202, "The run for 15 January reads")
    d.path((220, 212), (220, 298), dashed=True, head=False)
    d.box(222, 216, 196, 32, "only its own day", tone="plain", size=13)
    d.text(20, 237, "misses order 104", size=13, color=TONES["red"][2])
    d.box(142, 258, 276, 32, "its day and 2 hours before", tone="green", size=13)
    d.text(20, 279, "finds it", size=13, color=TONES["green"][2])
    return d


@drawing("load-twice-safely")
def load_twice() -> Diagram:
    d = Diagram("A failed load tried again: adding rows doubles them, updating by key does not")
    d.box(
        20,
        20,
        400,
        52,
        "First try writes orders 1 and 2, then fails",
        "so you run it again, and it sends 1, 2 and 3",
        tone="amber",
        size=14,
    )
    d.path((110, 72), (110, 97))
    d.path((330, 72), (330, 97))
    columns = [("order", 80), ("amount", 100)]
    d.heading(118, "Add every row", tone="red")
    d.table(
        20,
        130,
        columns,
        [("1", "20"), ("2", "35"), ("1", "20"), ("2", "35"), ("3", "15")],
        rows_tone={2: "red", 3: "red"},
    )
    d.text(20, 308, "Total 125. Wrong.", color=TONES["red"][2], bold=True)
    d.heading(118, "Match on the key", x=240, tone="green")
    d.table(
        240,
        130,
        columns,
        [("1", "20"), ("2", "35"), ("3", "15")],
        rows_tone={0: "green", 1: "green"},
    )
    d.text(240, 256, "Total 70. Right,", color=TONES["green"][2], bold=True)
    d.text(240, 275, "however often you try.", size=13)
    return d


# --- Modelling -------------------------------------------------------------


@drawing("bronze-silver-gold")
def bronze_silver_gold() -> Diagram:
    d = Diagram("The same orders as raw, cleaned and added up")
    d.heading(34, "Bronze", tone="amber")
    d.text(420, 34, "as it came", size=13, anchor="end")
    bottom = d.table(
        20,
        44,
        [("order", 70), ("cust_id", 90), ("amount", 110), ("status", 130)],
        [
            ("1", "C7", '"20.00"', "PAID"),
            ("1", "C7", '"20.00"', "PAID"),
            ("2", "c9", '"35"', "paid"),
            ("3", "", '"-1"', "test"),
        ],
        rows_tone={1: "red", 3: "red"},
    )
    d.path((220, bottom), (220, bottom + 23))
    y = bottom + 44
    d.heading(y, "Silver")
    d.text(420, y, "one row per order, right types, one spelling", size=13, anchor="end")
    bottom = d.table(
        20,
        y + 10,
        [("order_id", 90), ("customer_id", 120), ("amount", 90), ("status", 100)],
        [("1", "C7", "20.00", "paid"), ("2", "C9", "35.00", "paid")],
    )
    d.path((220, bottom), (220, bottom + 23))
    y = bottom + 44
    d.heading(y, "Gold", tone="green")
    d.text(420, y, "what people ask for", size=13, anchor="end")
    d.table(
        20,
        y + 10,
        [("day", 200), ("orders", 90), ("revenue", 110)],
        [("15 January", "2", "55.00")],
        rows_tone={0: "green"},
    )
    return d


@drawing("star-schema")
def star_schema() -> Diagram:
    d = Diagram(
        "A star schema: a table of sales in the middle, with a table for each thing it mentions"
    )

    def dimension(x: float, y: float, name: str, fields: tuple[str, ...]) -> None:
        d.rect(x, y, 150, 98, tone="blue")
        d.text(x + 12, y + 22, name, color=TONES["blue"][2], bold=True, mono=False)
        for number, field in enumerate(fields):
            d.text(
                x + 12,
                y + 44 + number * 19,
                field,
                size=13,
                mono=True,
                color=INK if number == 0 else MUTED,
            )

    dimension(20, 20, "Customer", ("customer_id", "name", "country"))
    dimension(270, 20, "Product", ("product_id", "name", "category"))
    dimension(20, 332, "Day", ("day", "month", "is_holiday"))
    dimension(270, 332, "Store", ("store_id", "city", "opened_on"))
    d.path((95, 118), (150, 156), head=False)
    d.path((345, 118), (290, 156), head=False)
    d.path((95, 332), (150, 294), head=False)
    d.path((345, 332), (290, 294), head=False)
    d.rect(95, 150, 250, 150, tone="amber")
    d.text(109, 173, "Sales", color=TONES["amber"][2], bold=True, size=15)
    d.text(331, 173, "one row per item sold", size=13, anchor="end")
    for number, (field, note) in enumerate(
        (
            ("customer_id", "who"),
            ("product_id", "what"),
            ("day", "when"),
            ("store_id", "where"),
            ("quantity, amount", "how much"),
        )
    ):
        d.text(109, 197 + number * 21, field, size=13, mono=True, color=INK)
        d.text(331, 197 + number * 21, note, size=13, anchor="end")
    return d


@drawing("slowly-changing-dimensions")
def slowly_changing() -> Diagram:
    d = Diagram("A customer moves house: overwrite the city, or keep both versions")
    d.box(20, 20, 400, 40, "On 11 March, Ada moves from Leeds to York", tone="amber", size=14)
    d.heading(92, "Overwrite (type 1)")
    bottom = d.table(
        20, 102, [("customer", 110), ("city", 110)], [("Ada", "York")], cells_tone={(0, 1): "amber"}
    )
    d.text(20, bottom + 20, "Simple. Her sales from early March now count for York too.", size=13)
    y = bottom + 58
    d.heading(y, "Keep each version (type 2)")
    bottom = d.table(
        20,
        y + 10,
        [("customer", 90), ("city", 80), ("from", 100), ("until", 130)],
        [("Ada", "Leeds", "1 Mar 2025", "11 Mar 2025"), ("Ada", "York", "11 Mar 2025", "")],
        rows_tone={1: "green"},
    )
    d.text(20, bottom + 20, "A sale on 5 March finds Leeds, one on 12 March finds York.", size=13)
    return d


@drawing("one-metric-definition")
def one_metric() -> Diagram:
    d = Diagram("Revenue written once and used by every tool")
    d.heading(34, "Each tool has its own rule", tone="red")
    for x, name, value in (
        (20, "Dashboard", "1,240"),
        (158, "Notebook", "1,310"),
        (296, "Report", "1,198"),
    ):
        d.box(x, 48, 124, 54, value, name, tone="red")
    d.heading(142, "One rule, used by all", tone="green")
    d.rect(70, 156, 300, 84, tone="green")
    d.text(84, 180, "revenue", mono=True, color=TONES["green"][2])
    d.text(84, 202, "add up amount", size=13, color=INK)
    d.text(84, 222, "where status is complete", size=13, color=INK)
    for x, name in ((20, "Observatory"), (158, "Notebook"), (296, "Superset")):
        d.path((220, 240), (x + 62, 271))
        d.box(x, 274, 124, 54, "1,240", name, tone="plain")
    return d


# --- Trusting data ---------------------------------------------------------


@drawing("where-checks-run")
def where_checks_run() -> Diagram:
    d = Diagram("Checks before the write and after it, and where bad rows go")
    d.box(20, 20, 240, 42, "Rows from the source", tone="plain", size=14)
    d.path((140, 62), (140, 85))
    d.box(20, 88, 240, 58, "Before the write", "columns, types, allowed values", tone="violet")
    d.path((260, 117), (289, 117), tone="red")
    d.box(292, 80, 128, 74, "Fail: stop", "or set the bad", "rows aside", tone="red", size=14)
    d.path((140, 146), (140, 169), tone="green")
    d.box(20, 172, 240, 42, "Write to the table", tone="blue", size=14)
    d.path((140, 214), (140, 237))
    d.box(20, 240, 240, 58, "After the write", "no doubles, no gaps, fresh", tone="violet")
    d.path((260, 269), (289, 269), tone="red")
    d.box(292, 232, 128, 74, "Fail: stop", "what comes next,", "or only warn", tone="red", size=14)
    d.path((140, 298), (140, 321), tone="green")
    d.box(20, 324, 240, 42, "Models, charts, exports", tone="green", size=14)
    return d


@drawing("write-audit-publish")
def write_audit_publish() -> Diagram:
    d = Diagram("A run writes to a private copy, which goes live only if the checks pass")
    d.text(20, 34, "What people read", bold=True, color=TONES["green"][2])
    d.path((20, 64), (418, 64), tone="green", width=4)
    d.dot(44, 64, tone="green", radius=8)
    d.dot(356, 64, tone="green", radius=8)
    d.text(356, 44, "new rows, all at once", size=13, anchor="middle")
    d.path((44, 72), (44, 138), (69, 138), tone="blue", width=3)
    d.box(72, 112, 82, 52, "Write", tone="blue")
    d.path((154, 138), (181, 138), tone="blue", width=3)
    d.box(184, 112, 82, 52, "Audit", tone="violet")
    d.path((266, 138), (356, 138), (356, 76), tone="green", width=3)
    d.text(311, 158, "passed", size=13, color=TONES["green"][2], anchor="middle")
    d.text(20, 190, "Private copy (a branch)", bold=True, color=TONES["blue"][2])
    d.path((225, 164), (225, 219), tone="red", width=3)
    d.box(120, 222, 210, 52, "Failed", "people still read the old rows", tone="red")
    return d


@drawing("new-column-choices")
def new_column_choices() -> Diagram:
    d = Diagram("Four ways to react when the source sends a column the table does not have")
    d.text(20, 32, "The source adds", size=14, color=INK)
    d.text(134, 32, "gift", mono=True, color=TONES["amber"][2])
    d.table(
        20,
        42,
        [("id", 60), ("amount", 90), ("gift", 90)],
        [("1", "20", ""), ("2", "35", "yes")],
        cells_tone={(0, 2): "amber", (1, 2): "amber"},
    )
    choices = [
        (20, 150, "freeze", "Stop and tell you", [], []),
        (
            240,
            150,
            "evolve",
            "Add the column",
            [("id", 45), ("amount", 75), ("gift", 60)],
            [("1", "20", ""), ("2", "35", "yes")],
        ),
        (
            20,
            294,
            "discard_columns",
            "Leave the column out",
            [("id", 60), ("amount", 90)],
            [("1", "20"), ("2", "35")],
        ),
        (
            240,
            294,
            "discard_rows",
            "Leave out rows with it",
            [("id", 60), ("amount", 90)],
            [("1", "20")],
        ),
    ]
    for x, y, name, note, columns, rows in choices:
        d.text(x, y + 14, name, mono=True, color=TONES["blue"][2], bold=True)
        d.text(x, y + 34, note, size=13)
        if columns:
            d.table(x, y + 44, columns, rows)
        else:
            d.box(x, y + 44, 180, 78, "The run fails", "nothing is written", tone="red", size=14)
    return d


@drawing("contract-check")
def contract_check() -> Diagram:
    d = Diagram("A contract is a saved list of columns that a change is compared with")
    d.heading(34, "Saved contract")
    d.heading(34, "Your change", x=240)
    columns = [("column", 100), ("type", 80)]
    d.table(20, 46, columns, [("event_id", "string"), ("name", "string"), ("value", "int")])
    d.table(
        240,
        46,
        columns,
        [("event_id", "string"), ("value", "float"), ("source", "string")],
        rows_tone={1: "red", 2: "green"},
    )
    d.path((110, 150), (110, 173))
    d.path((330, 150), (330, 173))
    d.rect(20, 176, 400, 100, tone="violet")
    for number, (change, verdict, tone) in enumerate(
        (
            ("source: added", "safe", "green"),
            ("name: gone", "warning", "amber"),
            ("value: int to float", "breaking", "red"),
        )
    ):
        y = 201 + number * 28
        d.text(36, y, change, size=14, color=INK)
        d.text(404, y, verdict, bold=True, color=TONES[tone][2], anchor="end")
    return d


@drawing("lineage")
def lineage() -> Diagram:
    d = Diagram("Lineage: what a table is made from, and what breaks when it is wrong")
    d.text(
        20, 32, "Upstream: where to look for the cause", size=13, color=TONES["blue"][2], bold=True
    )
    d.box(20, 44, 120, 40, "orders", mono=True, tone="blue", size=13)
    d.box(160, 44, 120, 40, "refunds", mono=True, tone="blue", size=13)
    d.box(300, 44, 120, 40, "customers", mono=True, tone="plain", size=13)
    d.path((80, 84), (130, 121))
    d.path((220, 84), (170, 121))
    d.path((360, 84), (340, 197))
    d.box(60, 124, 180, 44, "orders_clean", mono=True, tone="red", size=14)
    d.text(252, 151, "wrong", color=TONES["red"][2], bold=True)
    d.path((150, 168), (150, 197), tone="red")
    d.path((190, 168), (300, 197), tone="red")
    d.box(60, 200, 160, 40, "daily_revenue", mono=True, tone="amber", size=13)
    d.box(240, 200, 180, 40, "customer_value", mono=True, tone="amber", size=13)
    d.path((110, 240), (90, 269), tone="amber")
    d.path((170, 240), (220, 269), tone="amber")
    d.path((330, 240), (350, 269), tone="amber")
    d.box(20, 272, 126, 40, "Sales chart", tone="amber", size=13)
    d.box(158, 272, 122, 40, "Finance export", tone="amber", size=13)
    d.box(294, 272, 126, 40, "Mailing list", tone="amber", size=13)
    d.text(
        20,
        338,
        "Downstream: what is wrong because of it",
        size=13,
        color=TONES["amber"][2],
        bold=True,
    )
    return d


@drawing("freshness")
def freshness() -> Diagram:
    d = Diagram("A table with freshness_hours=(6, 24) warns after 6 hours and fails after 24")
    d.text(20, 32, "freshness_hours=(6, 24)", mono=True, color=INK)
    for x, w, name, tone in (
        (20, 100, "fine", "green"),
        (120, 180, "late: warn", "amber"),
        (300, 120, "too old: fail", "red"),
    ):
        d.box(x, 78, w, 42, name, tone=tone, size=14)
    for x, label, anchor in (
        (20, "06:00", "start"),
        (120, "12:00", "middle"),
        (300, "06:00 next day", "middle"),
    ):
        d.path((x, 66), (x, 134), dashed=True, head=False, width=1.5)
        d.text(x, 58, label, size=13, anchor=anchor, color=INK)
    d.dot(20, 142, tone="blue", radius=7)
    d.path((29, 142), (418, 142), width=1.5)
    d.text(20, 166, "last load", size=13, color=TONES["blue"][2])
    d.text(120, 166, "6 hours", size=13, anchor="middle")
    d.text(300, 166, "24 hours", size=13, anchor="middle")
    return d


# --- Running it ------------------------------------------------------------


@drawing("run-in-order")
def run_in_order() -> Diagram:
    d = Diagram(
        "An orchestrator runs steps in order, side by side where it can, and stops after a failure"
    )
    d.pill(20, 20, "06:00 every day", tone="violet")
    boxes = [
        (20, 64, "load orders", "done", "green"),
        (230, 64, "load customers", "done", "green"),
        (125, 148, "clean orders", "failed", "red"),
        (20, 232, "daily revenue", "not started", "ghost"),
        (230, 232, "customer list", "done", "green"),
        (20, 316, "export for finance", "not started", "ghost"),
    ]
    d.path((90, 116), (160, 145))
    d.path((350, 116), (350, 229))
    d.path((265, 116), (235, 145))
    d.path((170, 200), (115, 229), tone="red", dashed=True)
    d.path((115, 284), (115, 313), tone="red", dashed=True)
    for x, y, name, note, tone in boxes:
        d.box(x, y, 190, 52, name, note, tone=tone, dashed=tone == "ghost", size=14)
    d.text(230, 338, "Only what needs clean", size=13)
    d.text(230, 356, "orders is held back.", size=13)
    return d


@drawing("assets-and-partitions")
def assets_and_partitions() -> Diagram:
    d = Diagram("A grid of assets and days: load one bad day again and leave the rest")
    days = ["13", "14", "15", "16", "17"]
    d.text(20, 32, "January", size=13)
    for number, day in enumerate(days):
        d.text(180 + number * 52, 32, day, size=13, anchor="middle", color=INK)
    rows = [("dlt_events", "ggrgg"), ("event_summary", "gg-gg"), ("daily_totals", "gg-gg")]
    tones = {"g": "green", "r": "red", "-": "ghost"}
    for row, (name, states) in enumerate(rows):
        y = 44 + row * 44
        d.text(20, y + 22, name, size=13, mono=True, color=INK)
        for number, state in enumerate(states):
            d.rect(158 + number * 52, y, 44, 34, tone=tones[state], dashed=state == "-", radius=5)
    d.rect(255, 38, 58, 134, tone="amber", filled=False)
    d.path((284, 172), (284, 195), tone="amber")
    d.box(
        60,
        198,
        360,
        52,
        '--select "dlt_events+"',
        "--partition 2025-01-15",
        mono=True,
        tone="amber",
        size=14,
    )
    d.text(20, 276, "One day failed, so the tables after it have a gap.", size=13)
    d.text(20, 294, "Run that day again. The other days are not touched.", size=13)
    return d


@drawing("from-laptop-to-live")
def laptop_to_live() -> Diagram:
    d = Diagram("A change goes from your laptop through checks to the live project")
    d.box(
        20,
        20,
        400,
        74,
        "Your machine",
        "edit a model, then phlo try: build it on a",
        "private copy and see which rows differ",
        tone="blue",
    )
    d.path((220, 94), (220, 121))
    d.text(232, 113, "pull request", size=13)
    d.box(
        20,
        124,
        400,
        74,
        "CI",
        "phlo test, phlo pipeline check",
        "and somebody reads the change",
        tone="violet",
    )
    d.path((220, 198), (220, 225))
    d.text(232, 217, "git tag v12", size=13, mono=True)
    d.box(20, 228, 400, 58, "Live", "phlo deploy v12 checks it, then switches", tone="green")
    for x, name, tone in ((60, "v10", "plain"), (180, "v11", "plain"), (300, "v12", "green")):
        d.box(x, 312, 80, 34, name, tone=tone, mono=True, size=14)
    d.path((140, 329), (177, 329))
    d.path((260, 329), (297, 329))
    d.path((340, 346), (340, 370), (220, 370), (220, 349), tone="amber", dashed=True)
    d.text(
        280, 392, "phlo deploy --back", mono=True, size=13, color=TONES["amber"][2], anchor="middle"
    )
    return d


@drawing("from-alert-to-cause")
def alert_to_cause() -> Diagram:
    d = Diagram("From an alert to the cause, with the command for each step")
    steps = [
        ("Something is wrong", "an alert, or a red mark in Observatory", "", "red"),
        ("What is wrong?", "which tables and runs", "phlo status", "amber"),
        ("Why?", "the error and what it stopped", "phlo why last-failed", "amber"),
        ("What did it do?", "each step, its time and its rows", "phlo logs --run last", "blue"),
        ("Fix it and run it again", "only the part that failed", "phlo run", "green"),
    ]
    for number, (name, note, command, tone) in enumerate(steps):
        y = 20 + number * 82
        d.rect(20, y, 400, 60, tone=tone)
        d.text(34, y + 25, name, bold=True, size=15, color=TONES[tone][2])
        d.text(34, y + 45, note, size=13)
        d.text(408, y + 25, command, mono=True, size=12, color=INK, anchor="end")
        if number:
            d.path((220, y - 22), (220, y - 3))
    return d


@drawing("backup-and-recovery")
def backup_and_recovery() -> Diagram:
    d = Diagram("How much you lose and how long you wait after a failure")
    d.path((20, 90), (418, 90), width=2)
    for x, name, note, tone in (
        (60, "02:00", "backup", "blue"),
        (250, "14:30", "disk fails", "red"),
        (370, "16:00", "works again", "green"),
    ):
        d.dot(x, 90, tone=tone, radius=9)
        d.text(x, 46, name, bold=True, color=INK, anchor="middle")
        d.text(x, 66, note, size=13, anchor="middle", color=TONES[tone][2])
    d.path((240, 116), (62, 116), tone="red")
    d.path((262, 116), (368, 116), tone="amber")
    d.text(150, 138, "12.5 hours of data lost", size=13, color=TONES["red"][2], anchor="middle")
    d.text(334, 138, "1.5 hours waiting", size=13, color=TONES["amber"][2], anchor="middle")
    d.heading(182, "Lose less")
    d.text(20, 204, "Back up more often, or record every change in", size=13)
    d.text(20, 222, "between, so that you can go back to 14:29.", size=13)
    d.heading(256, "Wait less")
    d.text(20, 278, "Practise the restore, so that you know the steps.", size=13)
    return d


# --- Sharing and protecting ------------------------------------------------


@drawing("ways-to-serve-data")
def ways_to_serve() -> Diagram:
    d = Diagram("Three ways out of the lakehouse: query it, copy it to PostgreSQL, or send files")
    d.box(20, 20, 400, 46, "Finished tables", tone="blue")
    lanes = [
        (20, "Query", ("Trino",), ("Charts,", "SQL tools,", "notebooks"), "violet"),
        (158, "Copy", ("PostgreSQL",), ("Apps, over", "REST or", "GraphQL"), "amber"),
        (296, "Send", ("Exports",), ("Clients:", "bucket, SFTP,", "warehouse"), "green"),
    ]
    for x, name, tools, readers, tone in lanes:
        d.path((x + 62, 66), (x + 62, 91))
        d.box(x, 94, 124, 56, name, *tools, tone=tone)
        d.path((x + 62, 150), (x + 62, 175))
        d.rect(x, 178, 124, 78, tone="plain")
        for number, line in enumerate(readers):
            d.text(x + 62, 203 + number * 19, line, size=13, color=INK, anchor="middle")
    d.text(82, 280, "always current", size=13, anchor="middle")
    d.text(220, 280, "fast lookups", size=13, anchor="middle")
    d.text(358, 280, "a fixed copy", size=13, anchor="middle")
    return d


@drawing("protect-personal-data")
def protect_personal_data() -> Diagram:
    d = Diagram("Personal data is changed on the way in, hidden when read, and deleted in time")
    d.heading(34, "The source sends")
    d.table(
        20,
        44,
        [("email", 160), ("phone", 130), ("amount", 110)],
        [("ada@example.com", "0113 496 0000", "20.00")],
        cells_tone={(0, 0): "red", (0, 1): "red"},
    )
    d.path((60, 96), (60, 147))
    d.text(76, 126, "1. On the way in: hash or drop", color=TONES["blue"][2], bold=True)
    d.table(
        20,
        150,
        [("email", 290), ("amount", 110)],
        [("9f2c41e07b...", "20.00")],
        cells_tone={(0, 0): "blue"},
    )
    d.path((60, 202), (60, 253))
    d.text(76, 232, "2. When someone reads: hide by role", color=TONES["violet"][2], bold=True)
    d.table(
        20,
        256,
        [("email", 290), ("amount", 110)],
        [("***", "20.00")],
        cells_tone={(0, 0): "violet"},
    )
    d.path((60, 308), (60, 341))
    d.text(76, 330, "3. After 90 days: delete the row", color=TONES["amber"][2], bold=True)
    d.rect(20, 344, 400, 30, tone="ghost", dashed=True, radius=6)
    return d


@drawing("a-data-product")
def data_product() -> Diagram:
    d = Diagram("One team offers a table with a promise, and other teams rely on the promise")
    d.box(20, 20, 170, 46, "Sales team", tone="blue")
    d.path((105, 66), (105, 89))
    d.rect(20, 92, 400, 132, tone="green")
    d.text(34, 117, "orders", mono=True, color=TONES["green"][2], bold=True, size=15)
    d.text(406, 117, "a table with a promise", size=13, anchor="end")
    for number, (name, value) in enumerate(
        (
            ("Who looks after it", "sales-data"),
            ("How fresh", "at most 24 hours old"),
            ("Which columns", "listed, and kept"),
            ("May I use it", "analytics, finance"),
        )
    ):
        d.text(34, 143 + number * 21, name, size=13)
        d.text(190, 143 + number * 21, value, size=13, color=INK)
    for x, name in ((20, "Finance"), (158, "Marketing"), (296, "A client")):
        d.path((x + 62, 224), (x + 62, 247))
        d.box(x, 250, 124, 44, name, size=14)
    d.text(20, 320, "They read the promise, not the code that keeps it.", size=13)
    return d


@drawing("life-of-a-data-product")
def life_of_a_data_product() -> Diagram:
    d = Diagram("A table is proposed and reviewed, then published and one day retired")

    def chain(y: float, title: str, names: tuple[str, ...], tones: tuple[str, ...]) -> None:
        d.heading(y, title)
        for number, (name, tone) in enumerate(zip(names, tones, strict=True)):
            x = 20 + number * 142
            d.box(x, y + 14, 116, 42, name, tone=tone, size=14)
            if number:
                d.path((x - 26, y + 35), (x - 3, y + 35))

    chain(
        34,
        "1. Is it good enough to offer?",
        ("claimed", "review", "promoted"),
        ("plain", "violet", "green"),
    )
    d.path((220, 90), (220, 113), tone="red")
    d.box(162, 116, 116, 38, "rejected", tone="red", size=14)
    chain(
        192, "2. May people use it?", ("draft", "published", "retired"), ("plain", "green", "ghost")
    )
    return d


@drawing("records-you-can-prove")
def records_you_can_prove() -> Diagram:
    d = Diagram("Each line of the audit log carries a code made from the line before it")
    lines = [
        ("09:00", "maria publishes v12", "a71f", ""),
        ("09:20", "sam approves orders", "c03e", "a71f"),
        ("09:45", "maria restores a backup", "5b9d", "c03e"),
    ]
    for number, (time, what, code, before) in enumerate(lines):
        y = 20 + number * 84
        d.rect(20, y, 400, 60, tone="plain")
        d.text(34, y + 25, time, size=13, mono=True)
        d.text(90, y + 25, what, color=INK, bold=True)
        d.text(34, y + 47, f"code {code}", mono=True, size=13, color=TONES["blue"][2])
        if before:
            d.text(
                406,
                y + 47,
                f"line before: {before}",
                mono=True,
                size=13,
                color=TONES["blue"][2],
                anchor="end",
            )
            d.path(
                (110, y - 24), (110, y - 14), (330, y - 14), (330, y + 32), tone="blue", dashed=True
            )
    d.text(20, 270, "Change or remove a line, and the codes after it no", size=13)
    d.text(20, 288, "longer fit. So phlo can tell that someone did.", size=13)
    return d


# --- How phlo is put together ----------------------------------------------


@drawing("swap-a-part")
def swap_a_part() -> Diagram:
    d = Diagram("Your code names a job, and any package that does the job can fill it")
    d.box(20, 20, 400, 46, "Your pipelines", "the same code on every stack", tone="violet")
    rows = [
        ("Store tables", "Iceberg", "DuckLake, Delta"),
        ("Run queries", "Trino", "DuckDB, ClickHouse"),
        ("Run on time", "Dagster", "Airflow, DBOS"),
        ("Build from SQL", "dbt", "phlo-transform"),
        ("Keep files", "MinIO", "S3, Azure, RustFS"),
    ]
    d.text(20, 92, "The job", size=13)
    d.text(158, 92, "By default", size=13)
    d.text(272, 92, "Or", size=13)
    for number, (job, default, others) in enumerate(rows):
        y = 102 + number * 46
        d.rect(20, y, 122, 36, tone="plain")
        d.text(31, y + 23, job, size=13, color=INK, bold=True)
        d.path((142, y + 18), (155, y + 18), head=False)
        d.box(158, y, 96, 36, default, tone="green", size=14)
        d.rect(272, y, 148, 36, tone="ghost", dashed=True)
        d.text(346, y + 23, others, size=13, anchor="middle")
    return d


@drawing("words-that-fit-together")
def words() -> Diagram:
    d = Diagram("How domain, pipeline, asset, table, data product, job and run fit together")
    d.rect(20, 20, 400, 176, tone="ghost", dashed=True)
    d.text(34, 44, "Domain", bold=True, color=INK)
    d.text(94, 44, "one topic, such as sales", size=13)
    d.box(34, 62, 160, 96, "Pipeline", "code that loads", "and changes data", tone="violet")
    d.path((194, 110), (243, 110))
    d.text(218, 101, "has", size=13, anchor="middle")
    d.box(246, 62, 160, 96, "Asset", "something phlo", "can build", tone="blue")
    d.path((366, 158), (366, 239))
    d.text(376, 224, "writes", size=13)
    d.box(300, 242, 120, 54, "Table", "stored rows", tone="green")
    d.path((360, 296), (360, 337))
    d.text(350, 322, "offered to others as", size=13, anchor="end")
    d.box(282, 340, 138, 54, "Data product", "has an owner", tone="green")
    d.path((93, 242), (252, 161))
    d.text(120, 220, "picks", size=13, anchor="end")
    d.box(20, 242, 146, 54, "Job", "a set of assets", tone="plain")
    d.path((93, 296), (93, 337))
    d.text(103, 322, "starts", size=13)
    d.box(20, 340, 146, 54, "Run", "one time it ran", tone="plain")
    return d


@drawing("project-and-services")
def project_and_services() -> Diagram:
    d = Diagram("The files you write and the services that use them")
    d.heading(34, "Your files", tone="violet")
    for number, name in enumerate(("data/events.csv", "ingest/events.py", "transform/days.sql")):
        d.box(20, 46 + number * 48, 184, 38, name, mono=True, tone="violet", size=13)
    d.heading(34, "Services", x=240, tone="blue")
    d.box(240, 46, 180, 86, "Dagster", "runs your code", "and keeps the record", tone="blue")
    for y in (65, 113, 161):
        d.path((204, y), (222, y), (222, 89), head=False)
    d.path((222, 89), (237, 89))
    d.path((330, 132), (330, 161))
    d.box(
        240, 164, 180, 52, "MinIO and Nessie", "files, and the list of tables", tone="blue", size=14
    )
    d.path((285, 216), (285, 245))
    d.path((375, 216), (375, 245))
    d.box(240, 248, 86, 40, "Trino", tone="green", size=14)
    d.box(334, 248, 86, 40, "Observatory", tone="green", size=12)
    d.path((237, 268), (207, 268))
    d.text(20, 264, "you ask a question,", size=13)
    d.text(20, 282, "and get rows back", size=13)
    return d


@drawing("branch-of-a-table")
def branch_of_a_table() -> Diagram:
    d = Diagram("A branch starts with the same files and only stores what you change")
    d.pill(20, 20, "main", tone="green")
    d.pill(240, 20, "dev", tone="blue")
    d.box(20, 54, 180, 38, "raw.events, 6 rows", tone="green", size=14)
    d.box(240, 54, 180, 38, "raw.events, 4 rows", tone="blue", size=14)
    d.box(20, 142, 100, 38, "file A", mono=True, size=13)
    d.box(170, 142, 100, 38, "file B", mono=True, size=13)
    d.box(320, 142, 100, 38, "file C", mono=True, tone="blue", size=13)
    d.path((70, 92), (70, 139), tone="green")
    d.path((150, 92), (205, 139), tone="green")
    d.path((290, 92), (100, 139), tone="blue", dashed=True)
    d.path((370, 92), (370, 139), tone="blue", dashed=True)
    d.text(20, 206, "You deleted two rows on dev. Its table now uses file C", size=13)
    d.text(20, 224, "in place of B, and people on main still see all six.", size=13)
    return d


@drawing("online-shop")
def online_shop() -> Diagram:
    d = Diagram("The online shop: from two sources to one star and the answers it gives")
    d.heading(34, "Sources")
    d.box(20, 46, 260, 44, "Shop database", tone="plain")
    d.box(290, 46, 130, 44, "Payment files", tone="plain", size=14)
    d.path((150, 90), (150, 113))
    d.path((355, 90), (355, 113))
    d.heading(134, "raw", tone="amber")
    d.text(60, 134, "as it came, checked", size=13)
    for x, w, name in ((20, 84, "products"), (110, 90, "customers"), (206, 68, "orders")):
        d.box(x, 146, w, 34, name, mono=True, tone="amber", size=12)
    d.box(20, 186, 254, 34, "order_items", mono=True, tone="amber", size=12)
    d.box(290, 146, 130, 74, "payments", mono=True, tone="amber", size=12)
    d.path((147, 220), (147, 243))
    d.heading(264, "silver", tone="blue")
    d.text(80, 264, "one meaning per column", size=13)
    d.box(20, 276, 124, 34, "orders", mono=True, tone="blue", size=12)
    d.box(150, 276, 124, 34, "order_items", mono=True, tone="blue", size=12)
    d.path((355, 220), (355, 293), (278, 293), dashed=True)
    d.text(362, 262, "compare", size=13)
    d.path((147, 310), (147, 333))
    d.heading(354, "gold", tone="green")
    d.text(68, 354, "ready for questions", size=13)
    d.box(20, 366, 126, 38, "dim_customers", mono=True, tone="green", size=12)
    d.box(160, 366, 120, 38, "fct_sales", mono=True, tone="green", size=13)
    d.box(294, 366, 126, 38, "dim_products", mono=True, tone="green", size=12)
    d.path((160, 385), (146, 385), head=False)
    d.path((280, 385), (294, 385), head=False)
    d.path((220, 404), (220, 427))
    d.box(20, 430, 400, 40, "Revenue by day, city and category", tone="violet", size=14)
    return d


@drawing("a-day-that-failed")
def a_day_that_failed() -> Diagram:
    d = Diagram("Two loads fail on 17 March, so the report keeps the numbers of 16 March")
    d.heading(34, "Loads")
    d.box(20, 46, 126, 52, "orders", "17 March", tone="green", size=14)
    d.box(157, 46, 126, 52, "order_items", "a bad row", tone="red", size=14)
    d.box(294, 46, 126, 52, "payments", "no file", tone="red", size=14)
    d.path((83, 98), (83, 143))
    d.path((220, 98), (220, 143), tone="red", dashed=True)
    d.path((357, 98), (357, 172), (287, 172), tone="red", dashed=True)
    d.heading(134, "silver", tone="blue")
    d.box(20, 146, 126, 52, "orders", "17 March", tone="green", size=14)
    d.box(157, 146, 126, 52, "order_items", "not started", tone="ghost", dashed=True, size=14)
    d.path((83, 198), (83, 243), tone="red", dashed=True)
    d.path((220, 198), (220, 243), tone="red", dashed=True)
    d.heading(234, "gold", tone="green")
    d.box(20, 246, 263, 52, "fct_sales", "not started", tone="ghost", dashed=True, size=14)
    d.path((150, 298), (150, 327))
    d.box(20, 330, 400, 52, "The report", "still complete and right up to 16 March", tone="violet")
    return d


@drawing("shop-shared")
def shop_shared() -> Diagram:
    d = Diagram("One shared table between the shop's own tables and the people who use them")
    d.box(20, 24, 400, 66, "Your own tables", "you may change them at any time", tone="plain")
    d.path((135, 90), (135, 129))
    d.box(20, 132, 230, 84, "gold.daily_sales", "five columns, promised", tone="green")
    d.path((135, 216), (135, 281))
    d.text(145, 254, "a file each morning", size=13)
    d.box(20, 284, 230, 60, "Finance", "opens a spreadsheet", tone="blue", size=14)
    d.path((345, 90), (345, 281))
    d.text(335, 178, "revenue", size=13, anchor="end")
    d.box(270, 284, 150, 60, "A dashboard", "asks a question", tone="violet", size=14)
    d.text(20, 376, "A change that breaks the promise is not built.", size=13)
    return d


@drawing("shop-in-the-cloud")
def shop_in_the_cloud() -> Diagram:
    d = Diagram("The shop's tables in a bucket, and the list of them in MotherDuck")
    d.box(20, 24, 400, 66, "phlo on your computer", "loads, checks and builds", tone="plain")
    d.path((105, 90), (105, 154))
    d.text(115, 126, "files", size=13)
    d.path((335, 90), (335, 154))
    d.text(325, 126, "list of tables", size=13, anchor="end")
    d.box(20, 157, 170, 84, "Cloudflare R2", "a bucket with", "the rows", tone="green")
    d.box(
        250,
        157,
        170,
        84,
        "MotherDuck",
        "the catalogue, and",
        "DuckDB with a web page",
        tone="violet",
    )
    d.path((190, 199), (247, 199))
    d.text(219, 189, "rows", size=13, anchor="middle")
    d.path((335, 308), (335, 244))
    d.text(325, 280, "a question in SQL", size=13, anchor="end")
    d.box(
        20,
        308,
        400,
        60,
        "A colleague with a web browser",
        "on any computer, also when yours is off",
        tone="blue",
    )
    return d


@drawing("shop-on-a-server")
def shop_on_a_server() -> Diagram:
    d = Diagram("What moves to the server through git, what is copied, and what stays")
    d.box(20, 40, 176, 56, "Your computer", "you change the code", tone="blue", size=14)
    d.box(264, 40, 156, 56, "git", "code, locked secrets", tone="plain", size=14)
    d.path((196, 60), (261, 60))
    d.text(228, 50, "push", size=12, anchor="middle")
    d.path((342, 96), (342, 173))
    d.text(350, 140, "a version", size=13)
    d.path((108, 96), (108, 173), dashed=True)
    d.text(116, 140, "tables, copied once", size=13)
    d.box(20, 176, 400, 76, "The server", "loads and builds every morning", tone="green")
    d.path((220, 252), (220, 301))
    d.text(230, 282, "every night", size=13)
    d.box(20, 304, 400, 52, "Backup", "a copy on another machine", tone="violet", size=14)
    d.text(20, 386, "Each machine has a key of its own for the secrets.", size=13)
    d.text(20, 404, "The key never travels.", size=13)
    return d
