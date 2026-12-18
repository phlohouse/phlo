# phlo-databricks

A Databricks SQL warehouse as a warehouse phlo pipelines read from and write
to: a `connections:` type, so Sling and dlt read Databricks tables into the
lakehouse and exports deliver into a Databricks schema.

## Enable

```bash
uv add "phlo[databricks]" phlo-sling
phlo secrets set DATABRICKS_TOKEN
```

```yaml
# phlo.yaml
connections:
  lakehouse:
    type: databricks
    host: dbc-1234abcd-5678.cloud.databricks.com   # workspace host name
    http_path: /sql/1.0/warehouses/abc123          # the SQL warehouse's HTTP path
    catalog: main                                  # optional
    schema: raw                                    # optional
    token: ${DATABRICKS_TOKEN}                     # or client_id: + client_secret:
```

A service principal (`client_id` and `client_secret`) signs in with OAuth.
Sling takes tokens only, so phlo asks the workspace for an access token
(valid for an hour) when a Sling run starts. Check it with
`phlo connections test lakehouse`.

See [Read from and deliver to warehouses](../../docs/guides/connect-warehouses.md).

## Support

Preview. The live test (`tests/test_live_databricks.py`) runs a fresh
lakehouse against phlo's DuckDB-backed emulator of the SQL warehouse protocol,
served as `dbc-phlo-live.cloud.databricks.com`; it has not yet run against a
real workspace. Volumes are an emulator gap, so the test sets
`sling: {use_bulk: false}`.
