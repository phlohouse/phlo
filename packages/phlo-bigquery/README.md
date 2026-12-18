# phlo-bigquery

BigQuery as a warehouse phlo pipelines read from and write to: a
`connections:` type, so Sling and dlt read BigQuery tables into the lakehouse
and exports deliver into BigQuery datasets.

## Enable

```bash
uv add "phlo[bigquery]" phlo-sling
phlo secrets set BIGQUERY_KEY --stdin < service-account.json
```

```yaml
# phlo.yaml
connections:
  analytics:
    type: bigquery
    project: acme-analytics          # project that runs jobs
    dataset: raw                     # optional default dataset
    location: EU                     # optional job location
    bucket: acme-sling-staging       # optional GCS bucket for Sling bulk loads
    key: ${BIGQUERY_KEY}             # or key_file:, or application_default: true
```

Exactly one way to sign in must be set. `application_default: true` uses the
environment's own Google credentials (workload identity, say); nothing falls
back to them unasked. Check it with `phlo connections test analytics`.

See [Read from and deliver to warehouses](../../docs/guides/connect-warehouses.md).

## Support

Preview. The live test (`tests/test_live_bigquery.py`) runs a fresh lakehouse
against [goccy's BigQuery emulator](https://github.com/goccy/bigquery-emulator)
served as `bigquery.googleapis.com`; it has not yet run against a real Google
Cloud project. The emulator cannot read compressed CSV loads, so the test sets
`sling: {format: parquet}`.
