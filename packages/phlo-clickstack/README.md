# phlo-clickstack

ClickStack observability service for phlo.

## Overview

`phlo-clickstack` packages the official ClickStack all-in-one image so phlo can
query ClickHouse-backed observability data and link to the HyperDX UI.

## Installation

```bash
uv add phlo-clickstack
# or
phlo packages install clickstack
```

## Profile

Part of the `observability` profile.

## Usage

```bash
phlo services add clickstack
```

That is the whole setup. From the first start:

- The pipeline services (Dagster and the phlo API) send their logs, traces and
  metrics to ClickStack. The stack hands them the collector's address and a
  generated ingestion key; nothing is set in `phlo.yaml`.
- The API gives run traces from ClickStack to programs that ask for them
  (`/api/v1/observability/traces`). Observatory's pages do not show them.
- The API serves run and asset logs from ClickStack (`/api/v1/logs/runs/<run id>`,
  `/api/v1/logs/assets/<asset key>`), and links to the ClickStack UI
  (`/api/v1/observability/dashboards`).
- The UI is on `http://localhost:18080`. It asks you to create its first
  account when you open it.

```bash
phlo clickstack query "SELECT ServiceName, count() FROM default.otel_logs GROUP BY 1"
```

To send telemetry from something outside the stack, use the published
collector ports (`14317` for OTLP over gRPC, `14318` over HTTP) with the header
`authorization: $(phlo secrets get CLICKSTACK_INGESTION_API_KEY)`.

## Database accounts

The upstream image ships two database accounts with published passwords
(`api` and `worker`). phlo removes both. phlo itself reads through
`phlo_reader`, a read-only account whose password is generated for the project
(`phlo secrets get CLICKSTACK_QUERY_PASSWORD`). The image's own processes use
the `default` account, which only accepts connections from inside the
container.
