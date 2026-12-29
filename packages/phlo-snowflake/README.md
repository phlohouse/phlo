# phlo-snowflake

Snowflake as a phlo query engine, through the [Snowflake SQL API](https://docs.snowflake.com/en/developer-guide/sql-api/index).

- Queries and previews for shared code (the Observatory Query page, quality checks).
- A session for tools that run their own SQL: with phlo-transform installed, models build in Snowflake.
- A `connections:` type, so Sling and dlt read from a Snowflake account and exports deliver into it (see [Read from and deliver to warehouses](../../docs/guides/connect-warehouses.md)).

## As a connection

```yaml
# phlo.yaml
connections:
  warehouse:
    type: snowflake
    account: myorg-myaccount
    user: PHLO
    warehouse: LOAD_WH            # optional
    database: ANALYTICS           # optional
    schema: RAW                   # optional; needs database
    role: LOADER                  # optional
    token: ${SNOWFLAKE_TOKEN}     # or private_key: (PKCS#8 PEM), or password:
```

The connection is independent of the query engine settings below; it may name
another account.

## Enable

```bash
uv add "phlo[snowflake]"
phlo secrets set SNOWFLAKE_TOKEN          # a programmatic access token
```

```yaml
# phlo.yaml
capabilities:
  defaults:
    query_engine: snowflake
env:
  SNOWFLAKE_ACCOUNT: myorg-myaccount
  SNOWFLAKE_USER: PHLO
  SNOWFLAKE_WAREHOUSE: TRANSFORM_WH
  SNOWFLAKE_DATABASE: ANALYTICS
  SNOWFLAKE_ROLE: TRANSFORMER
```

Key-pair authentication instead of a token: register the public key on the
user (`ALTER USER PHLO SET RSA_PUBLIC_KEY='...'`) and set
`SNOWFLAKE_PRIVATE_KEY_FILE` to an unencrypted PKCS#8 PEM key (or put the key
itself in the `SNOWFLAKE_PRIVATE_KEY` secret). Exactly one credential kind
must be set; nothing falls back to a default.

| Setting | Meaning |
| --- | --- |
| `SNOWFLAKE_ACCOUNT` | Account identifier (`myorg-myaccount`) |
| `SNOWFLAKE_USER` | User phlo signs in as |
| `SNOWFLAKE_WAREHOUSE` | Warehouse that runs queries |
| `SNOWFLAKE_DATABASE` / `SNOWFLAKE_SCHEMA` | Defaults for unqualified names; the database is phlo-transform's catalogue |
| `SNOWFLAKE_ROLE` | Role to use (empty: the user's default) |
| `SNOWFLAKE_ENDPOINT` | SQL API base URL; empty means `https://<account>.snowflakecomputing.com` |
| `SNOWFLAKE_TOKEN` | Programmatic access token |
| `SNOWFLAKE_PRIVATE_KEY_FILE` / `SNOWFLAKE_PRIVATE_KEY` | Key-pair authentication |

## Names

phlo-transform quotes names in lower case; Snowflake stores unquoted names in
upper case. The engine stores transform tables in upper case, so they are
reachable unquoted from Snowflake worksheets, and previews quote plain names
in upper case for the same reason.

## Support

Preview. Tested against the [fakesnow](https://github.com/tekumara/fakesnow)
emulator of the SQL API, not yet against a real Snowflake account. The
connection's live test (`tests/test_live_snowflake_connection.py`) runs a
fresh lakehouse against fakesnow served as `phlo-live.snowflakecomputing.com`. Set
`PHLO_TEST_SNOWFLAKE_ENDPOINT` (and, for a real account,
`PHLO_TEST_SNOWFLAKE_ACCOUNT`, `_USER`, `_TOKEN`, `_WAREHOUSE`) to run the
live test.
