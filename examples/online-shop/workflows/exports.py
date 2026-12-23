"""What the shop gives to other teams."""

import csv

import phlo
from phlo.exports import ExportContext

COLUMNS = ["sold_on", "city", "category", "orders", "revenue"]


@phlo.export(
    name="daily_sales_file",
    destination=".phlo/exports",
    outputs={"sales": "daily-sales.csv"},
    depends_on=["daily_sales"],
    resources=["duckdb"],
    deliver_to=["finance_folder"],
    cron="0 6 * * *",
)
def daily_sales_file(context: ExportContext) -> None:
    query = context.select("gold.daily_sales", COLUMNS)
    rows = context.runtime.resources["duckdb"].execute(query)
    with (context.staging_dir / "daily-sales.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(COLUMNS)
        writer.writerows(sorted(rows))
