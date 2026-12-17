# phlo-airbyte

Airbyte connections as Phlo ingestion assets.

Each declared connection becomes one asset. A run signs in to Airbyte with an
application's client id and secret, starts one sync through Airbyte's public
API, waits for the job and fails closed on a failed, cancelled or unknown
state. The materialization records the job id, row and byte counts and the
declared output tables.

Phlo does not run Airbyte: Airbyte runs only on Kubernetes. Use an Airbyte
installed with `abctl` (or Helm), or Airbyte Cloud. See
[Sync Airbyte connections](../../docs/guides/sync-airbyte-connections.md).

```bash
uv add phlo-airbyte
phlo secrets set AIRBYTE_CLIENT_ID
phlo secrets set AIRBYTE_CLIENT_SECRET
# self-managed Airbyte, in .phlo/overrides/.env:
# AIRBYTE_API_URL=http://host.docker.internal:8000/api/public/v1
```

```python
import phlo

phlo.ingest.airbyte(
    connection_id="<airbyte-connection-id>",
    tables=["airbyte.users"],
    group="airbyte",
    name="users",
)
```

```bash
phlo airbyte status
phlo airbyte connections
phlo airbyte sync <connection-id>
```
