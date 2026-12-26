# Sync Fivetran connections

Fivetran copies data from services such as Salesforce and HubSpot into a warehouse or data lake you choose. If you already use it, Phlo can start its syncs and run your dbt models when they finish. A sync that fails in Fivetran shows up as a failed run in Phlo.

You still set up connections, passwords and destinations in Fivetran. Phlo never changes a connection.

## Before you start

- A Fivetran account with at least one connection that is set up (its Setup tab says connected).
- A Fivetran API key and secret. In Fivetran, open **Account settings → API key**.
- A Phlo project with its services running.

Add Fivetran to the project, store the key and secret, and restart the services. The `secrets set` commands ask for each value without showing it:

```bash
uv run phlo services add fivetran
uv run phlo secrets set FIVETRAN_API_KEY
uv run phlo secrets set FIVETRAN_API_SECRET
uv run phlo services restart
```

## 1. Find the connection

List your connections, then the tables that one of them writes:

```bash
uv run phlo fivetran connections
uv run phlo fivetran tables <connection-id>
```

You need the connection's id and its table names, such as `salesforce.account`, in the next step.

## 2. Add it to your project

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

You can also fill in a form that writes this file for you: in Observatory, open **Sources → Add a source → Fivetran**.

Phlo names the asset `fivetran_salesforce`, after your function. Run it once:

```bash
uv run phlo materialize --select fivetran_salesforce
```

The run starts a sync and waits for Fivetran to finish. In Dagster, the run then shows when the sync ran, which tables it wrote, and a link to it in Fivetran.

## 3. Choose who starts syncs

| `schedule=` | Who starts syncs | What phlo records |
| --- | --- | --- |
| `"phlo"` (default) | phlo: `cron=`, `phlo materialize`, or a downstream run | Each sync it starts |
| `"fivetran"` | Fivetran, on the connection's own schedule | Each sync Fivetran finishes. Phlo checks every `watch_interval_seconds` (default 300) |

With `schedule="phlo"`, also set the connection's schedule to manual in Fivetran. Otherwise Fivetran keeps syncing on its own as well, and Phlo knows only about the syncs it started.

With `schedule="fivetran"`, leave out `cron=`. You can still start a sync yourself with `phlo materialize`.

If a sync is already running, Phlo waits for that one instead of starting another. Set `force=True` to restart it.

## 4. Link dbt models to the connection

If you listed the tables in `tables=`, there is nothing to do: models that read them run after the sync. If you left `tables=` out, Phlo does not know what the connection writes, so tell dbt. Phlo prints the block you need:

```bash
uv run phlo fivetran tables <connection-id> --dbt-source salesforce
```

Paste it into a `sources.yml` in the dbt project. The line that makes the link is `meta: {phlo_asset_key: fivetran_salesforce}`.

## What fails a run

- The connection is paused, not set up, or paused while the sync runs.
- The sync fails in Fivetran. The error gives Fivetran's reason and a link to the sync.
- `tables=` names a table that the connection does not write. The other way round is only a warning: a table that the connection writes and `tables=` does not name.
- Fivetran reports a sync state that Phlo does not know.
- The sync does not finish within `max_runtime_seconds` (default 3 hours).
- The API key or secret is missing or refused.

## Where the data goes

Fivetran writes straight to its own destination. To query the tables from Phlo, that destination must be somewhere your project can read, for example Iceberg tables that Fivetran's Managed Data Lake Service writes to a bucket and catalog your project uses. Fivetran runs in its own cloud, so it cannot write to a stack on your laptop.

Because the rows never pass through Phlo, `pii=`, `on_schema_change=` and `approve=` are refused here. Use Fivetran's own settings to hash columns and handle schema changes. `retention=` works only for tables stored in your project's lakehouse.

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| `FIVETRAN_API_URL` | `https://api.fivetran.com` | API base URL |
| `FIVETRAN_POLL_INTERVAL_SECONDS` | `15` | Seconds between status reads during a sync |
| `FIVETRAN_REQUEST_TIMEOUT_SECONDS` | `60` | Timeout of one API request |
| `FIVETRAN_REQUEST_MAX_RETRIES` | `3` | Retries after a rate limit (honouring `Retry-After`) or server error |

To use a second Fivetran account, store its key under other names and pass them to `@phlo.ingest.fivetran`: `api_key="${SALES_FIVETRAN_KEY}", api_secret="${SALES_FIVETRAN_SECRET}"`.
