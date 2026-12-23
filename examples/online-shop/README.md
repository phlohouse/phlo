# Online shop

The finished project of the course [Learn Phlo by building a lakehouse for a shop](../../docs/learn/index.md). Follow the course to build it step by step. These are the files that you have at the end.

| Path | What it is |
| --- | --- |
| `workflows/ingestion/shop.py` | Five loads, from the shop's database and the payment company's files, and what each row must look like |
| `workflows/exports.py` | The file that finance gets each morning |
| `transforms/` | The silver and gold tables |
| `tests/payments_match_orders.sql` | The check that the payments agree with the orders |
| `semantic/shop.yml` | What revenue means |
| `backup.sh` | The nightly backup on a server |
| `phlo.toml` | Which load writes which table, when the models are built, and what is promised about `daily_sales` |

The shop itself, `shop.py`, comes with the project template `online-shop`. To run all this without following the course, make a project from the template and copy these files over it:

```bash
uvx --from "phlo[puddle,dbos,transform] @ git+https://github.com/phlohouse/phlo" phlo init shop --stack puddle --template online-shop
cp -r examples/online-shop/. shop/
cd shop
cat >> phlo.yaml <<'END'
exports:
  destinations:
    finance_folder: {to: "file:///tmp/finance", layout: latest}
END
uv run python -c "import secrets; print(secrets.token_hex(32))" | uv run phlo secrets set PHLO_PII_HASH_KEY --stdin
uv run python shop.py trouble new-column 2025-03-09
uv run phlo materialize --select "*" --partition-range 2025-03-03..2025-03-09
uv run phlo semantic query --metric revenue --by category
```

The example expects the column `channel`, which the shop adds in chapter 4, so the `trouble` line is needed.

The code blocks in the course and these files must be the same. `tests/tooling/test_learn_course.py` builds the project from the pages and compares them.
