# Online shop

The finished project of the course [Build a lakehouse for a shop](../../docs/learn/index.md). Follow the course to build it step by step. These are the files that you have at the end.

| Path | What it is |
| --- | --- |
| `domains/shop/ingest/shop.py` | Five loads, from the shop's database and the payment company's files, and what each row must look like |
| `domains/shop/transform/` | The silver and gold tables |
| `domains/shop/checks/payments_match_orders.sql` | The check that the payments agree with the orders |
| `domains/shop/metrics/shop.yml` | What revenue means |
| `contracts/gold.daily_sales.toml` | What is promised about `daily_sales` |

`phlo.yaml` and `phlo.toml` are not here, because `phlo init` writes them. The course adds to `phlo.yaml` when everything runs, and the file that finance gets each morning.

The shop itself, `shop.py`, comes with the project template `online-shop`. To run all this without following the course, make a project from the template and copy these files over it:

```bash
uvx --python 3.14 --from "phlo[puddle,dbos,transform] @ git+https://github.com/phlohouse/phlo" phlo init shop --stack puddle --template online-shop
cp -r examples/online-shop/. shop/
cd shop
cat >> phlo.yaml <<'END'
schedules:
  cron: "0 6 * * *"
exports:
  destinations:
    finance_folder: {to: "file:///tmp/finance", layout: latest}
  tables:
    daily_sales_file: {table: gold.daily_sales, to: finance_folder}
END
uv run python shop.py trouble new-column 2025-03-09
uv run phlo run --select "*" --partition-range 2025-03-03..2025-03-09
uv run phlo semantic query --metric revenue --by category
```

The example expects the column `channel`, which the shop adds in chapter 4, so the `trouble` line is needed.

The code blocks in the course and these files must be the same. `tests/tooling/test_learn_course.py` builds the project from the pages and compares them.
