# Tested size

This is how much work Phlo is tested to handle on one computer. The project calls it the scale envelope. It is part of the support boundary: a deployment inside the envelope, on at least the documented host, is one the project checks every night. A larger deployment may work, but nothing tests it.

The envelope, its workload sizes and its budgets live in [`scale-envelope.json`](../../scripts/benchmarks/scale-envelope.json). The benchmark that enforces them is [`scale_envelope.py`](../../scripts/benchmarks/scale_envelope.py).

## Host

GitHub's `ubuntu-latest` runner: 4 vCPUs and 16 GiB of memory, with the default stack, a lake (Iceberg on MinIO, Nessie, Trino, PostgreSQL and Dagster) running in Docker on the same host.

## Workload

| Dimension | Envelope |
| --- | ---: |
| Rows per daily partition of one ingestion asset | 1,000,000 |
| Ingestion assets | 101 (one large, 100 small) |
| dbt models | 200 (one in ten a table, the rest views) |
| Assets in the project | 301 |

The large asset generates its rows as Arrow batches, validates every row against a Pandera schema and merges them on a unique key. Each small asset lands 100 rows. The dbt models aggregate the large table or select from a small one.

## Budgets

Each step must finish within its budget on the documented host. A run over any budget, or a step whose output is wrong, fails.

| Metric | Budget | What it measures |
| --- | --- | --- |
| `definitions_load_seconds` | 10 | Building the project's Dagster definitions in its code container, median of three cold loads |
| `definitions_peak_rss_mib` | 512 | Peak memory of that process |
| `ingest_seconds` | 90 | `phlo materialize` of one 1,000,000-row partition, including validation and the merge |
| `reingest_seconds` | 90 | Materializing the same partition again; the row count must not change |
| `small_assets_seconds` | 600 | One run that materializes all 100 small ingestion assets |
| `dbt_build_seconds` | 150 | One run that builds all 200 dbt models |
| `aggregate_query_seconds` | 5 | A grouped aggregate over the large table through the project's query engine |

When the budgets were set, GitHub's runners measured at least 1.7 times under each of them (for example 352 seconds for the small assets and 56 seconds for the dbt build), so ordinary runner variation passes and a real regression does not. A full run takes about 12 minutes there. The result also records ingestion rows per second, the observed host and the setup time, without budgets.

The benchmark checks output as well as time: the definitions must declare exactly 301 assets, both ingestions must leave exactly 1,000,000 rows, every dbt model must exist afterwards, and the aggregate must cover every row.

## Running it

The `Scale benchmark` workflow runs every night as part of `Nightly`, on demand from the Actions tab, and on pull requests that change the benchmark. It does not run on other pull requests. Each run uploads its result as the `scale-envelope-<commit>` artifact and writes a summary table to the run page.

To run it locally, with Docker and a 4 vCPU, 16 GiB machine or larger:

```bash
uv sync --all-packages
uv run python scripts/benchmarks/scale_envelope.py --output result.json
```

It scaffolds a fresh project with `phlo init` in `~/tmp/phlo-scale-envelope`, starts its stack, measures, then stops the stack and removes its volumes. `--keep-running` leaves the stack up. `--scale 0.1` runs a smaller workload of the same shape for a quick check; budgets apply only at full size.

## Changing the envelope

Raise a workload size or lower a budget when Phlo is measured to handle more. Lower a size or raise a budget only with the measurement that shows why, because either one narrows what the project promises. The test in `tests/scripts/test_scale_benchmark.py` keeps this page and the JSON file in step.
