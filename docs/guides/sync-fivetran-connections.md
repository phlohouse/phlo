# Sync Fivetran connections

Fivetran runs managed connectors (Salesforce, HubSpot, NetSuite, databases and hundreds more) and writes their data to a destination you choose. `phlo-fivetran` makes each Fivetran connection a phlo ingestion asset: phlo starts its syncs, or records the ones Fivetran schedules, waits for them to finish, fails the run when a sync fails, and records which tables landed. Downstream dbt models then run after the sync, with lineage back to the connection.

Fivetran keeps the source credentials, the schedule settings and the destination. phlo never changes a connection.

## Before you start

- A Fivetran account with at least one connection that is set up (its Setup tab says connected).
- A Fivetran API key and secret: in Fivetran, **Account settings → API key**, or a scoped key from a service account.
- The `phlo-fivetran` package: `uv add phlo-fivetran` in the project, then `phlo services restart`. It is opt-in; nothing changes until a workflow declares a connection.

Store the key and secret as project secrets. phlo has no default for either.

```bash
uv run phlo secrets set FIVETRAN_API_KEY
uv run phlo secrets set FIVETRAN_API_SECRET
```

## 1. Find the connection

```bash
uv run phlo fivetran connections
uv run phlo fivetran tables <connection-id>
```

`tables` prints the destination tables the connection lands, as `schema.table`, using the names Fivetran writes in the destination.

## 2. Declare it

Create `workflows/ingestion/crm/salesforce_fivetran.py`:

```python
import phlo


@phlo.ingest.fivetran(
    "<connection-id>",
    tables=["salesforce.account", "salesforce.opportunity"],
    cron="0 6 * * *",
)
def salesforce():
    """Salesforce accounts and opportunities, synced by Fivetran."""
```

Or open **Sources → Add a source → Fivetran** in Observatory. The tile appears once phlo-fivetran is installed; its form writes the same module and, when the secrets are set, fills `tables=` from Fivetran.

The asset is `fivetran_salesforce`. Run it once:

```bash
uv run phlo materialize --select fivetran_salesforce
```

The run starts a sync, waits for Fivetran to finish it, and records the sync's times, the connection's dashboard link and the landed tables on the materialization.

## 3. Choose who starts syncs

| `schedule=` | Who starts syncs | What phlo records |
| --- | --- | --- |
| `"phlo"` (default) | phlo: `cron=`, `phlo materialize`, or a downstream run | Each sync it starts |
| `"fivetran"` | Fivetran, on the connection's own schedule | Each sync Fivetran finishes, seen by a sensor every `watch_interval_seconds` (default 300) |

With `schedule="phlo"`, set the connection's schedule to manual in Fivetran, or Fivetran keeps syncing on its own and phlo records only the syncs it started; the run logs a warning when it sees that. With `schedule="fivetran"`, `cron=` is refused and a manual `phlo materialize` still starts a sync.

A sync that is already running is joined rather than restarted. `force=True` restarts it instead.

## 4. Link dbt models to the connection

Point the dbt sources for the landed tables at the asset, so dbt models run after the sync and lineage shows the connection:

```bash
uv run phlo fivetran tables <connection-id> --dbt-source salesforce
```

prints a sources block whose tables carry `meta: {phlo_asset_key: fivetran_salesforce}`. Paste it into a `sources.yml` in the dbt project.

## What fails a run

- The connection is paused, not set up, or paused while the sync runs.
- The sync finishes and Fivetran records it as failed. The error carries Fivetran's reason and the dashboard link.
- A table in `tables=` is not one the connection lands (checked before syncing). Enabled tables that are not declared are recorded as `fivetran_undeclared_tables` and logged, not failed.
- Fivetran reports a sync state phlo does not know.
- The sync does not finish within `max_runtime_seconds` (default 3 hours).
- The API key or secret is missing or refused.

## Where the data lands

Fivetran writes to its destination, not through phlo, so phlo sees no rows on the way. That is why `pii=`, `on_schema_change=` and `approve=` are refused for Fivetran sources: use Fivetran's own column hashing and schema change settings instead. `retention=` applies to the declared tables and works only when they are in the project's table store.

To query the tables from phlo, Fivetran's destination must be something a phlo query engine reads, for example Fivetran's Managed Data Lake Service writing Iceberg tables to a bucket and catalog the project reads. Fivetran runs in its own cloud, so it cannot reach a stack that only runs on your laptop.

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| `FIVETRAN_API_URL` | `https://api.fivetran.com` | API base URL |
| `FIVETRAN_POLL_INTERVAL_SECONDS` | `15` | Seconds between status reads during a sync |
| `FIVETRAN_REQUEST_TIMEOUT_SECONDS` | `60` | Timeout of one API request |
| `FIVETRAN_REQUEST_MAX_RETRIES` | `3` | Retries after a rate limit (honouring `Retry-After`) or server error |

A source can sign in with other secrets, for a second Fivetran account: `api_key="${SALES_FIVETRAN_KEY}", api_secret="${SALES_FIVETRAN_SECRET}"`.
