# phlo-fivetran

Fivetran connections as Phlo ingestion assets.

`@phlo.ingest.fivetran("<connection id>")` declares a connection you set up in
Fivetran as the asset `fivetran_<name>`. A run starts a sync (or records one
Fivetran scheduled), waits for it to finish, fails when the sync failed, the
connection is paused or broken, or Fivetran reports a state phlo does not
know, and records the tables the connection landed. Phlo never changes the
connection.

## Install

```bash
uv add phlo-fivetran
phlo secrets set FIVETRAN_API_KEY
phlo secrets set FIVETRAN_API_SECRET
```

## Use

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

`schedule="fivetran"` leaves syncs to Fivetran's own schedule and records each
one it finishes.

```bash
phlo fivetran connections
phlo fivetran tables <connection-id> --dbt-source salesforce
phlo fivetran status <connection-id>
phlo fivetran sync <connection-id>
```

See the [Sync Fivetran connections](../../docs/guides/sync-fivetran-connections.md)
guide for the full set of options.
