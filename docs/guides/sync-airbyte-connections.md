# Sync Airbyte connections

Airbyte runs hundreds of connectors and writes their data to a destination you choose. `phlo-airbyte` makes an Airbyte connection a phlo ingestion asset: phlo starts its sync, waits for it, fails the run when the sync fails, and records the job, row counts and the tables it lands. Downstream models then run after the sync.

phlo does not run Airbyte. Airbyte runs only on Kubernetes, so you install it the way Airbyte documents, with `abctl` on your machine (or Helm on a cluster), or use Airbyte Cloud. Airbyte keeps the source credentials, the connections and the destination; phlo never changes a connection.

## Before you start

- An Airbyte with a connection that is set up. For a local one, install [abctl](https://docs.airbyte.com/platform/using-airbyte/getting-started/oss-quickstart) and run `abctl local install`; Airbyte then answers on `http://localhost:8000`.
- An Airbyte application's client id and secret. With `abctl`, `abctl local credentials` prints them. In Airbyte Cloud, create an application under **Settings → Applications**.
- The `phlo-airbyte` package: `uv add phlo-airbyte` in the project.

Store the client id and secret as project secrets. phlo has no default for either.

```bash
uv run phlo secrets set AIRBYTE_CLIENT_ID
uv run phlo secrets set AIRBYTE_CLIENT_SECRET
```

## 1. Point phlo at your Airbyte

Airbyte Cloud needs nothing more. For an Airbyte you run, add its public API to `.phlo/overrides/.env`. Pipelines run in containers, so use the address they reach your machine at:

```bash
AIRBYTE_API_URL=http://host.docker.internal:8000/api/public/v1
```

Docker Desktop and Colima resolve `host.docker.internal`. On Linux with Docker Engine, add it to the Dagster services in `phlo.yaml`:

```yaml
services:
  dagster:
    extra_hosts: ["host.docker.internal:host-gateway"]
  dagster-code:
    extra_hosts: ["host.docker.internal:host-gateway"]
  dagster-daemon:
    extra_hosts: ["host.docker.internal:host-gateway"]
```

Then `phlo services start`. `phlo airbyte` commands on your machine reach the same Airbyte on `localhost:8000`.

```bash
uv run phlo airbyte status
uv run phlo airbyte connections
```

## 2. Land the data in the lakehouse

To query what Airbyte lands, use its **S3 Data Lake** destination with the project's Nessie catalogue and bucket: catalogue type Nessie, server URI `http://nessie:19120/api/v2`, S3 endpoint `http://minio:9000`, bucket `lake`, warehouse `s3://lake/warehouse`, and a namespace such as `airbyte`. The MinIO user and password are `MINIO_ROOT_USER` and `phlo secrets get MINIO_ROOT_PASSWORD`.

Airbyte's connectors run inside its own cluster, so they reach `nessie` and `minio` only once that cluster joins the project's network. With `abctl`:

```bash
docker network connect <project>_default airbyte-abctl-control-plane
```

## 3. Declare the connection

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

The asset is `airbyte/crm`. Run it once:

```bash
uv run phlo materialize --select airbyte/crm
```

Set the connection's schedule to manual in Airbyte, or Airbyte keeps syncing on its own as well.

## What fails a run

- The client id or secret is missing, refused, or lacks access to the connection.
- The sync ends failed or cancelled, or Airbyte reports a job state phlo does not know.
- The sync does not finish within `max_runtime_seconds` (default one hour).

Airbyte writes to its destination, not through phlo, so `pii=`, `on_schema_change=` and `approve=` are refused for Airbyte connections. `retention=` applies to the declared tables.

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| `AIRBYTE_API_URL` | `https://api.airbyte.com/v1` | Airbyte's public API |
| `AIRBYTE_WORKSPACE_ID` | none | Workspace `phlo airbyte connections` lists |
| `AIRBYTE_POLL_INTERVAL_SECONDS` | `10` | Seconds between job status reads during a sync |
| `AIRBYTE_REQUEST_TIMEOUT_SECONDS` | `60` | Timeout of one API request |

A connection can sign in with other secrets, for a second Airbyte: `client_id="${SALES_AIRBYTE_ID}", client_secret="${SALES_AIRBYTE_SECRET}"`.

## Projects that used `phlo services add airbyte`

Earlier versions added Airbyte containers to the stack; they never ran a sync, because Airbyte needs Kubernetes. Stop the stack once (`phlo services stop`) to remove those containers, run `phlo services remove airbyte` for each Airbyte service `phlo.yaml` still enables, and follow this guide.
