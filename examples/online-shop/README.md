# Online shop

The finished project of the course [Learn Phlo by building a lakehouse for a shop](../../docs/learn/index.md). Follow the course to build it step by step. These are the files that you have at the end.

| Path | What it is |
| --- | --- |
| `shop.py` | The shop itself: a small program that takes orders, so that there is something to load |
| `workflows/ingestion/shop.py` | Five loads, from the shop's database and the payment company's files |
| `workflows/schemas/shop.py` | What each row must look like |
| `transforms/` | The silver and gold tables |
| `tests/payments_match_orders.sql` | The check that the payments agree with the orders |
| `semantic/shop.yml` | What revenue means |
| `backup.sh` | The nightly backup on a server |
| `phlo.toml` | Which load writes which table, and when the models are built |

To run it without following the course, make a new project and copy these files over it:

```bash
uvx --from "phlo[puddle,dbos,transform] @ git+https://github.com/phlohouse/phlo" phlo init shop --stack puddle
cp -r examples/online-shop/. shop/
cd shop
uv add "phlo[puddle,dbos,transform] @ git+https://github.com/phlohouse/phlo"
uv run python -c "import secrets; print(secrets.token_hex(32))" | uv run phlo secrets set PHLO_PII_HASH_KEY --stdin
uv run python shop.py open
uv run python shop.py trade 2025-03-03 2025-03-09
uv run python shop.py trouble new-column 2025-03-09
uv run phlo materialize --select "*" --partition-range 2025-03-03..2025-03-09
uv run phlo semantic query --metric revenue --by category
```

The example expects the column `channel`, which the shop adds in chapter 4, so the `trouble` line is needed.

The code blocks in the course and these files must be the same. `tests/tooling/test_learn_course.py` builds the project from the pages and compares them.
