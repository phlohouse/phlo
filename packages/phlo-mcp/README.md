# phlo-mcp

MCP server for Phlo observability and lakehouse operations.

## Overview

`phlo-mcp` gives an agent the tools to read a running lakehouse and, when you
turn them on, to change it. Every tool calls `phlo-api`, so the API decides what
the caller may do. The tools work the same on a puddle, a pond and a lake, except that
only a lake's tables have branches.

## Install

```bash
uv pip install -e packages/phlo-mcp
```

## Exposed tools

| To | Tools |
|---|---|
| Find your way around | `list_environments`, `list_assets`, `get_asset`, `search_assets`, `list_jobs`, `list_workflows`, `list_templates`, `list_plugins` |
| Find out why something failed | `list_failures`, `explain_run`, `get_run_logs`, `list_runs`, `get_run`, `search_runs` |
| Look at what was loaded | `list_loads`, `list_partitions`, `get_materialization_history`, `inspect_materialization`, `get_table_history` |
| Check quality and contracts | `get_quality_results`, `search_contracts`, `diff_schema`, `get_lineage` |
| Query data and metrics | `list_metrics`, `query_metrics`, `list_query_tables`, `describe_query_table`, `run_query` |
| See branches, held runs and access | `list_branches`, `diff_branch`, `list_checked_runs`, `get_table_access` |
| Find tables that were dropped | `list_dropped_tables` |
| Read SQL models and their changes | `list_models`, `get_model_source`, `list_model_changes`, `get_model_change` |
| Follow incidents and schedules | `list_incidents`, `get_incident`, `list_schedules` |
| Check the platform | `get_platform_health`, `get_service_status`, `get_recent_alerts`, `get_dashboard_links`, `get_logs_query_link`, `get_metrics_query_link`, `list_operations`, `get_operation_context`, `run_doctor`, `lint_project` |
| Read traces | `get_run_trace_spans`, `get_trace_spans`, `render_trace_spans_tree`, `get_asset_materialization_trace`, `render_materialization_trace_tree`, `render_run_trace_tree` |

The tools that query data go through the same read-only path as the Query page,
so access policies, masking, limits and the query audit apply. `run_query` returns
100 rows unless the agent asks for more, up to 1,000. `list_metrics` and `query_metrics` need a
[`semantic/` folder](../../docs/guides/define-metrics.md).

These tools change things. They are off until you
[turn them on](#turn-on-the-tools-that-change-things):

| To | Tools |
|---|---|
| Run assets | `materialize_asset`, `backfill_asset`, `retry_failed_run`, `cancel_run`, `set_schedule` |
| Approve or reject a held run | `decide_held_run` |
| Work on branches | `create_branch`, `delete_branch` |
| Bring back a dropped table | `undrop_table` |
| Record incidents | `create_incident`, `update_incident` |
| Write workflows and models | `create_workflow`, `validate_workflow`, `validate_schema`, `save_model_change`, `try_model_change`, `ask_for_model_review` |
| Add a package | `install_plugin` |

Merging a branch, resolving an incident, rolling a table back, and approving a
change to a model or putting it live have no tool. A person does those in
Observatory.

Resources:

- `phlo://runtime/environments/{env}/assets`
- `phlo://runtime/environments/{env}/assets/{asset_id}`
- `phlo://runtime/environments/{env}/runs`
- `phlo://runtime/environments/{env}/runs/{run_id}`
- `phlo://runtime/environments/{env}/schemas/{asset_id}`
- `phlo://runtime/config`
- `phlo://runtime/services`
- `phlo://runtime/services/{service_name}`
- `phlo://runtime/plugins`
- `phlo://runtime/contracts`
- `phlo://runtime/contracts/{table_name}`
- `phlo://runtime/operations/{operation_id}`
- `phlo://runtime/dashboards`
- `phlo://docs/packages/{package_name}`
- `phlo://docs/cli`
- `phlo://docs/mcp/tools`
- `phlo://docs/mcp/prompts`

### Explicit-environment asset and run reads

The canonical tools `list_assets`, `get_asset`, `list_runs`, and `get_run`
require `env` to name an environment the project declares.
`list_environments` names them and says which one is the default. The client
never supplies one itself. These tools call `/api/v1/assets` and `/api/v1/runs` and return
the unchanged API object inside `payload`, alongside `api_base_url`.
The corresponding environment resources return the API object directly.
Asset detail accepts slash-separated IDs such as `silver/orders`.
In resource URIs, encode the asset ID as one segment, for example
`phlo://runtime/environments/staging/assets/silver%2Forders`.

`list_assets` accepts `limit` from 1 to 500 and an optional `cursor`.
`list_runs` accepts `limit` from 1 to 100, `job_id`, `status`, and `cursor`.
Both default to 100 records and preserve `next_cursor`. Neither supports
free-text search. List resources return only the first bounded page.
Use the list tools with the returned cursor to continue in the same environment.
The API rejects cross-environment cursors and out-of-environment run IDs.
HTTP authentication, not-found, and unavailable responses remain structured
`error` objects, never successful empty inventories.

Direct Python callers use `PhloApiClient.list_assets`, `get_asset`, `list_runs`,
and `get_run`, with an explicit environment. Invalid environments raise
`ValueError` before HTTP. Requests forward the configured bearer token through
the existing client transport. The API remains responsible for authorisation.

### Environment-scoped tools

`phlo-mcp` calls only `/api/v1` for assets, runs, search, quality, lineage,
schema diffs, partitions, operations, and package installation. It does not
call the `/api/observatory` routes, which 0.20.0 removed. The
[HTTP API reference](../../docs/reference/http-api.md#legacy-route-replacements)
lists each legacy route with its replacement.

These tools also require `env`, and return the `/api/v1` object for that
environment:

- `get_service_status` returns each service's health from `/api/v1/services`.
- `search_assets` and `search_runs` call `/api/v1/search` with `kind=asset` or
  `kind=run`. Without a `query`, `search_runs` returns the `list_runs` page.
- `get_quality_results` reads every page of `/api/v1/quality-checks`, then
  filters by `asset_key` and by the `run_id` of each check's latest evaluation.
- `get_lineage` returns `/api/v1/assets/{asset_id}/neighbors` for `direction`
  and a `depth` from 1 to 10.
- `diff_schema` requires `from_run`. Without `to_run`, it compares with the
  current schema.
- `get_materialization_history`, `inspect_materialization`,
  `get_asset_materialization_trace`, and `render_materialization_trace_tree`
  read successful materialisations recorded in that environment.
- `phlo://runtime/environments/{env}/schemas/{asset_id}` returns the asset's
  columns, column lineage, and schema source.

- `get_run_logs` returns a run's own log, which every stack records. `level`
  is `problems`, `info` or `debug`, `query` finds text, and `after` and `before`
  page by line number.
- `explain_run` returns why a run ended as it did: the cause with its file and
  line, and what each asset did. `list_failures` groups the last day's failures
  by cause.

`list_operations`, `get_operation_context`, and
`phlo://runtime/operations/{operation_id}` are project-scoped and take no `env`.

The tools that return spans need a trace store, such as ClickStack, behind
`phlo-api`. Trace tools can be filtered by run id, asset key, job name, service name, span
name, status code, and start/end time.
Resource URIs are read-only and deterministic so MCP clients can attach Phlo
runtime context without invoking parameterized tools.
`phlo://runtime/operations/{operation_id}` returns the same v1 operation
observability contract exposed by `phlo-api`, including stable operation, trace,
log, metric, and incident identifiers.

When real spans are available, rendered trees include:
- span kind
- status code
- duration
- selected Phlo attributes like stage, asset key, job name, and operation

## Usage

The API must be running first. A pond and a lake start it. A puddle gets it with
one command, with or without Observatory:

```bash
uv run phlo services add phlo-api
```

Run the MCP server over stdio:

```bash
phlo-mcp --api-base-url http://127.0.0.1:4000
```

For protected `phlo-api` instances, provide a bearer token:

```bash
phlo-mcp \
  --api-base-url http://127.0.0.1:4000 \
  --api-token "$PHLO_API_TOKEN"
```

### Turn on the tools that change things

Set `PHLO_MCP_ENABLE_WRITE_TOOLS=true`, or pass `--enable-write-tools`. To put it
in your client's configuration, run
`uv run phlo mcp install claude-code --enable-write-tools`.

A project without sign-in needs no token. With sign-in, give the server a token
that has the [scopes](#scopes) below. `phlo-api` checks scopes, rate limits and
repeated requests, and writes every change to its audit log. Each tool also
returns what it did as `audit_context`.

- `materialize_asset`, `backfill_asset`, `retry_failed_run` and `cancel_run` only
  check the request until you pass `dry_run=false`. All but the first also need
  `confirmed=true`.
- `set_schedule`, `decide_held_run` and `delete_branch` do nothing until you pass
  `confirmed=true`.
- `materialize_asset` and `backfill_asset` run in the job the API picks for the
  asset. Pass `job_name` to choose another.
- `backfill_asset` takes `selection`: `explicit` (with `partitions`), `latest`
  or `all`.
- `retry_failed_run` retries from the failure. Other retry strategies are not
  available.
- When `idempotency_key` is omitted, the client generates a new key for each
  call. Pass your own key so that a repeated call replays the first result.
- `save_model_change` keeps new SQL as a [change](../../docs/guides/change-a-model.md)
  and leaves the model's file alone. `try_model_change` builds it on a copy.
- `install_plugin` plans the install, then applies exactly that plan.

HTTP and SSE transports accept loopback binds only (`127.0.0.1` or `::1`).
`PHLO_MCP_API_TOKEN` authenticates outbound requests to phlo-api, not inbound
MCP clients. For remote access, keep MCP bound to loopback and put an
authenticated reverse proxy in front of it.

### Scopes

| Tool | Scope |
|---|---|
| Every tool that only reads | `lakehouse:read` |
| `materialize_asset`, `backfill_asset`, `retry_failed_run`, `cancel_run`, `set_schedule`, `decide_held_run`, `create_branch`, `delete_branch`, `create_incident`, `update_incident`, `undrop_table` | `lakehouse:operate` |
| `create_workflow`, `validate_workflow`, `validate_schema`, `lint_project`, `save_model_change`, `try_model_change`, `ask_for_model_review` | `project:write` |
| `install_plugin` | `admin` |

Claude Code example:

```json
{
  "mcpServers": {
    "phlo": {
      "command": "uv",
      "args": ["run", "--package", "phlo-mcp", "phlo-mcp", "--api-base-url", "http://127.0.0.1:4000"]
    }
  }
}
```

Example prompts once connected:

- "Get the latest materializations for `silver/orders` in prod."
- "What failed today, and why?"
- "Show the problems in the log of run `abc-123`."
- "Inspect the latest materialization for `silver/orders`."
- "Get the latest materialization trace for `silver/orders`."
- "Render the materialization trace tree for `silver/orders`."
- "Get OTEL spans for run `abc-123`."
- "Get failed Dagster spans for asset `silver/orders` in the last hour."
- "Render the run trace tree for `abc-123`."
- "Render a trace tree for job `daily_orders`."

Run it over streamable HTTP:

```bash
phlo-mcp \
  --transport streamable-http \
  --host 127.0.0.1 \
  --port 8000 \
  --path /mcp \
  --api-base-url http://127.0.0.1:4000
```

Canonical local span capture:

```bash
OBSERVE_DRAINS=jsonl OBSERVE_JSONL_PATH=.phlo/mcp-events.jsonl phlo-mcp
```

The legacy `--trace-file` and `PHLO_MCP_TRACE_FILE` JSONL debug drain and its
readers, `load_spans` and `render_trace_tree`, were removed in 0.19.0. Configure
canonical observe drains with `OBSERVE_DRAINS` or `OBSERVE_HTTP_ENDPOINT`
instead. Canonical operation scopes and trace queries remain supported.

## Live stack smoke

Run the MCP smoke against a live `phlo-api` service and its configured capability backends:

```bash
uv run python packages/phlo-mcp/tests/smoke_stack.py --start-stack
```

The smoke checks live `phlo-api`, orchestration connectivity, trace filtering
through the observability capability, MCP tool registration, MCP resource
registration, representative MCP resource reads, and a generated
`mcp_smoke_asset` capability fixture.
With `--start-stack`, the fixture is written to `.phlo/mcp-smoke-project`,
which is ignored by git.

When the configured observability backend requires credentials, pass them to
the backing `phlo-api` process with that backend's environment variables.

To verify write-tool registration without calling mutation endpoints:

```bash
uv run python packages/phlo-mcp/tests/smoke_stack.py \
  --enable-write-tools
```

To call write tools in dry-run mode, add `--exercise-write-tools` and
`--start-stack`, or provide `--asset-key` when testing an existing project.
This requires the backing `phlo-api` write endpoints to be available.
Environment-scoped checks use `--env` (default `prod`). The materialisation
check launches `--job-name` (default `__ASSET_JOB`, the Dagster asset job).

```bash
uv run python packages/phlo-mcp/tests/smoke_stack.py \
  --start-stack \
  --enable-write-tools \
  --exercise-write-tools
```

Use real data assertions when you have a known run or asset:

```bash
uv run python packages/phlo-mcp/tests/smoke_stack.py \
  --run-id abc-123 \
  --require-run-spans \
  --asset-key silver/orders \
  --require-materialization
```
