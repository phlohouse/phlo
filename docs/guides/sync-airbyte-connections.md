# Sync Airbyte connections

Airbyte copies data from hundreds of services and databases into a destination you choose. If you use it, Phlo can start its syncs and run your models when they finish. A sync that fails in Airbyte shows up as a failed run in Phlo.

Phlo does not install Airbyte. Use Airbyte Cloud, or run Airbyte yourself. You still set up connections, passwords and destinations in Airbyte, and Phlo never changes a connection.

## Before you start

- Airbyte, with at least one working connection. To run it on your machine, install Airbyte's [abctl](https://docs.airbyte.com/platform/using-airbyte/getting-started/oss-quickstart) tool and run `abctl local install`. Airbyte is then at `http://localhost:8000`.
- A client id and secret for Airbyte's API. In Airbyte Cloud, create an application under **Settings → Applications**. With `abctl`, run `abctl local credentials`.
- A Phlo project with its services running.

Add the `phlo-airbyte` package and store the id and secret. The `secrets set` commands ask for each value without showing it:

```bash
uv add phlo-airbyte
uv run phlo secrets set AIRBYTE_CLIENT_ID
uv run phlo secrets set AIRBYTE_CLIENT_SECRET
```

## 1. Tell Phlo where Airbyte is

With Airbyte Cloud, skip to the commands at the end of this step.

If Airbyte runs on your machine, add its address to `.phlo/overrides/.env`. Phlo loads data from inside a container, where `localhost` means the container itself, so use this name for your machine instead:

```bash
AIRBYTE_API_URL=http://host.docker.internal:8000/api/public/v1
```

This name works as it is with Docker Desktop and Colima. On Linux, add it to `phlo.yaml`:

```yaml
services:
  dagster:
    extra_hosts: ["host.docker.internal:host-gateway"]
  dagster-code:
    extra_hosts: ["host.docker.internal:host-gateway"]
  dagster-daemon:
    extra_hosts: ["host.docker.internal:host-gateway"]
```

Apply the settings, then check that Phlo can sign in and see your connections:

```bash
uv run phlo services start
uv run phlo airbyte status
uv run phlo airbyte connections
```

## 2. Write the data into your lakehouse

To query the data from Phlo, Airbyte has to write it where your project keeps its tables. In Airbyte, create an **S3 Data Lake** destination with these settings:

| Setting | Value |
| --- | --- |
| Catalog type | Nessie |
| Nessie server URI | `http://nessie:19120/api/v2` |
| S3 endpoint | `http://minio:9000` |
| Bucket | `lake` |
| Warehouse | `s3://lake/warehouse` |
| Namespace | A name of your choice, such as `airbyte` |
| Access key | `minio`, unless you changed `MINIO_ROOT_USER` |
| Secret key | The value of `uv run phlo secrets get MINIO_ROOT_PASSWORD` |

Airbyte runs in its own network, so it cannot reach `nessie` and `minio` yet. With `abctl`, connect the two networks. Replace `<project>` with your project's name:

```bash
docker network connect <project>_default airbyte-abctl-control-plane
```

## 3. Add the connection to your project

Create `workflows/ingestion/airbyte_crm.py`:

```python
import phlo

phlo.ingest.airbyte(
    connection_id="<connection-id>",
    tables=["airbyte.accounts", "airbyte.contacts"],
    group="airbyte",
    name="crm",
    cron="0 6 * * *",
)
```

`phlo airbyte connections` shows the id. Phlo names the asset `airbyte/crm`, from `group` and `name`. Run it once:

```bash
uv run phlo materialize --select airbyte/crm
```

In Airbyte, set the connection's schedule to manual. Otherwise Airbyte keeps syncing on its own as well. If the connection is already syncing when a run starts, Phlo waits for that sync instead of starting another.

## What fails a run

- The client id or secret is missing, refused, or lacks access to the connection.
- The sync ends failed or cancelled, or Airbyte reports a job state phlo does not know.
- The sync does not finish within `max_runtime_seconds` (default one hour).

Airbyte writes straight to its destination, so the rows never pass through Phlo. That is why `pii=`, `on_schema_change=` and `approve=` are refused here. `retention=` works, for the tables you list.

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| `AIRBYTE_API_URL` | `https://api.airbyte.com/v1` | Airbyte's public API |
| `AIRBYTE_WORKSPACE_ID` | none | Workspace `phlo airbyte connections` lists |
| `AIRBYTE_POLL_INTERVAL_SECONDS` | `10` | Seconds between job status reads during a sync |
| `AIRBYTE_REQUEST_TIMEOUT_SECONDS` | `60` | Timeout of one API request |

To use a second Airbyte, store its id and secret under other names and pass them to `phlo.ingest.airbyte`: `client_id="${SALES_AIRBYTE_ID}", client_secret="${SALES_AIRBYTE_SECRET}"`.

## Projects that used `phlo services add airbyte`

Earlier versions of Phlo added Airbyte containers to your stack, but they could not run a sync. To remove them, run `uv run phlo services stop`, then `uv run phlo services remove airbyte` for each Airbyte service still in `phlo.yaml`. Then follow this guide.
