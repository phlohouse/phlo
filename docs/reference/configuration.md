# Configuration reference

Phlo reads project configuration from `phlo.yaml` and settings from environment variables. Settings models use case-insensitive matching and ignore unknown environment keys.

## Files

| File | Scope | Precedence |
| --- | --- | --- |
| `phlo.yaml`, apart from `env:` | Project infrastructure and service declarations. | Separate project configuration. |
| The `env:` block of `phlo.yaml` | Settings for the project's own processes, such as commands you type. `phlo services init` also copies them to the generated files. | Below every environment file, above the defaults. |
| `.phlo/.env` | Legacy generated defaults. | Lowest environment-file precedence. |
| `.phlo/.env.local` | Legacy local overrides and secrets. | Higher than `.phlo/.env`. |
| `.phlo/overrides/.env` | Project defaults and local overrides in the shared layout. | Higher than the legacy files. |
| `.phlo/secrets/.env` or `.phlo/secrets.sops.env` | Credentials in the shared layout: plaintext (the default), or encrypted with SOPS and age after `phlo secrets encrypt`. A project has one or the other. | Highest environment-file precedence. |
| Process environment | Runtime settings and overrides. | Higher than the project environment files. |

`BaseConfig` uses `env_file=None`, `case_sensitive=False`, and `extra="ignore"`. The project resolves the four environment files in the order shown through `src/phlo/config/layout.py`. New projects write defaults to `.phlo/overrides/.env` and credentials to `.phlo/secrets/.env`; encrypted projects keep them in `.phlo/secrets.sops.env`, which phlo decrypts in memory with the same precedence (see [Manage secrets](../guides/manage-secrets.md)); the legacy files remain readable for existing projects.

## phlo.yaml

`phlo.yaml` keeps API policy, WAP policy, service overrides, and generated infrastructure in separate top-level sections. `src/phlo/config_schema.py` defines the models below.

### Top-level sections

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `api` | `ApiConfig \| None` | `None` | API configuration. |
| `wap` | `WapConfig` | `WapConfig()` | Write-Audit-Publish launch policy. |
| `services` | `dict[str, ServiceOverride]` | `{}` | Per-service overrides. |
| `infrastructure` | `InfrastructureConfig` | `InfrastructureConfig()` | Generated container and network configuration. |
| `notebooks` | `NotebooksConfig` | `NotebooksConfig()` | Notebook settings. |
| `backup` | `BackupConfig` | `BackupConfig()` | Backup settings. Absent means sets stay in `.phlo/backups`. |
| `retention` | `dict[str, RetentionRuleConfig]` | `{}` | Per-table data retention, keyed by table name, for tables Phlo did not create. Absent means nothing is deleted. See [Delete data past its retention window](../guides/retain-data.md). |
| `tls` | `TlsConfig` | `TlsConfig()` | Opt-in TLS for traffic inside the generated stack. |
| `query_auth` | `QueryAuthConfig` | `QueryAuthConfig()` | Opt-in sign-in for the stack's query engines. |
| `alerts` | `AlertsConfig \| None` | `None` | Opt-in alerting. Absent means phlo sends no alerts. See [Send alerts](../guides/send-alerts.md). |
| `exports` | `ExportsConfig \| None` | `None` | Opt-in delivery destinations for `@phlo.export(deliver_to=...)`. Absent means exports stay in their local folder. See [Export and send files](../guides/export-files.md#4-store-the-passwords-of-the-destinations). |
| `connections` | `dict[str, ConnectionEntryConfig]` | `{}` | Named outside databases (warehouses) for Sling, dlt and export delivery, keyed by name. Absent means none. See [Connect warehouses](../guides/connect-warehouses.md). |

### NotebooksConfig

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `kernel_network` | `Literal["sealed", "lakehouse", "open"]` | `"sealed"` | Network access for notebook kernel code: none, the stack's own services, or normal container access. See [Use notebooks](../guides/use-notebooks.md#choose-what-kernels-can-reach). |

### BackupConfig

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `remote` | `BackupRemoteConfig \| None` | `None` | Optional S3-compatible destination. Off by default. See [Back up and restore](../guides/back-up-and-restore.md#send-sets-to-an-s3-bucket). |
| `schedule` | `str \| None` | `None` | Five-field cron schedule (host local time) for `phlo backup run`; `phlo backup schedule enable` sets it and installs it. See [Schedule backups](../guides/back-up-and-restore.md#schedule-backups). |
| `online` | `bool` | `false` | Back up without stopping services that declare `phlo.backup.online`. See [Keep the stack running](../guides/back-up-and-restore.md#keep-the-stack-running). |
| `retention` | `BackupRetentionConfig \| None` | `None` | Which sets pruning keeps. Absent, nothing is ever deleted. |
| `pitr` | `bool \| {enabled}` | `false` | Archive PostgreSQL's WAL for `phlo restore --to TIME`. See [Recover to a point in time](../guides/back-up-and-restore.md#recover-to-a-point-in-time). |

### BackupRetentionConfig

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `keep_last` | `int \| None` | `None` | Keep the newest N sets. |
| `keep_days` | `int \| None` | `None` | Keep every set younger than N days. At least one of `keep_last` and `keep_days` is required; a set is kept when either keeps it. |
| `remote` | `bool` | `false` | Also prune sets in `backup.remote`; object-locked sets are kept until their retention ends. |

### RetentionRuleConfig

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `column` | `str` | required | Date or timestamp column rows are aged by. |
| `keep` | `str` | required | Rows older than this are deleted, for example `400d`. |
| `snapshots` | `str \| None` | `None` | Also expire table history older than this; at least `7d`. |

### BackupRemoteConfig

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `endpoint` | `str` | required | `https://host[:port]`, `http://host[:port]` or `host[:port]` (TLS). There is no default endpoint. |
| `bucket` | `str` | required | Bucket for backup sets. Created when missing. |
| `region` | `str \| None` | `None` | Region for bucket creation and signing. |
| `prefix` | `str` | `phlo-backups` | Key prefix; a set is stored under `<prefix>/<backup id>/`. |
| `encryption` | `{mode, key_id} \| "sse-s3" \| None` | `None` | Server-side encryption on every object: `sse-s3`, or `sse-kms` with a `key_id` (needs an https endpoint). |
| `object_lock` | `{mode, days} \| None` | `None` | Retention on every object and, for a bucket Phlo creates, its default retention: `mode` is `governance` (default) or `compliance`, `days` is 1 to 36500. |

Credentials are never read from `phlo.yaml`. Set `BACKUP_REMOTE_ACCESS_KEY` and `BACKUP_REMOTE_SECRET_KEY` (or `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`) in the environment or `.phlo/secrets/.env`, or point `BACKUP_REMOTE_ACCESS_KEY_FILE` and `BACKUP_REMOTE_SECRET_KEY_FILE` at files that hold them.

### TlsConfig

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `enabled` | `bool` | `false` | Generate a local CA and per-service certificates in `.phlo/certs` and serve PostgreSQL, MinIO, Nessie and Trino over TLS with the stack's clients verifying them. `phlo services init --tls` sets it. See [Secure the stack](../guides/secure-the-stack.md#encrypt-traffic-inside-the-stack). |

### QueryAuthConfig

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `enabled` | `bool` | `false` | Query engines that check passwords (Trino) accept only the identities the stack's services declare, each with a generated password and read or write access. Needs `tls`. `phlo services init --query-auth` records both. See [Secure the stack](../guides/secure-the-stack.md#sign-in-for-the-query-engine). |

### AlertsConfig

`alerts: <url>` and `alerts: [<url>, ...]` are shorthand for `alerts: {to: ...}`.

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `to` | `str \| list[str]` | required | Destination URLs. A `${NAME}` in a URL is read from the project's secrets (`phlo secrets set NAME`), so credentials stay out of `phlo.yaml`. The installed alert destination that recognises the URL most specifically delivers to it. |
| `events` | `list[str]` | all | Events that raise an alert: `run_failed`, `check_failed`, `approval_waiting`, `backup_failed`, `service_unhealthy` (which also sends the recovery). |

### ExportsConfig

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `destinations` | `dict[str, ExportDestinationConfig]` | `{}` | Destination name (lower case, digits, `_`, `-`) mapped to where and how to deliver. `<name>: <url>` is shorthand for `<name>: {to: <url>}`. |

### ExportDestinationConfig

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `to` | `str` | required | Destination URL, such as `s3://bucket/prefix`, `sftp://user@host/path`, `postgresql://user@host/db`, `clickhouse://user@host:8123/db` or `file:///path`. The installed export destination that recognises it most specifically delivers to it. |
| `layout` | `runs \| latest` | `runs` | File destinations only: immutable run folders plus `current.json`, or one folder replaced on every run. |
| any other key | any | | Passed to the destination, which documents and checks it (credentials, `schema`, `tables`, `mode`, ...). A `${NAME}` in any value is read from the project's secrets. |

### InfrastructureConfig

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `container_backend` | `docker \| podman \| auto \| none` | `docker` | Container backend for service commands. `none` runs the project's services as processes on this machine ([Add Observatory to a puddle](../guides/run-a-puddle-or-pond.md#add-observatory-to-a-puddle)); `phlo init --stack puddle` sets it. |
| `container_naming_pattern` | `str` | `{project}-{service}-1` | Generated container-name pattern. |
| `services` | `dict[str, ServiceConfig]` | `{}` | Generated service definitions. |
| `network` | `NetworkConfig` | `NetworkConfig()` | Generated network settings. |
| `logging` | `LogRotationConfig \| bool` | `true` | Rotate every service's container logs (`max_size: 10m`, `max_files: 3` by default). `false` leaves the container engine's own logging untouched. |
| `memory_limits` | `bool` | `true` | Apply the memory limit each service package declares. `false` removes them; `services.<name>.memory` still applies. |
| `record_service_events` | `bool` | `true` | While services are up, record container exits, kills, memory kills and restarts to the run journal, and learn what each service normally writes, so `phlo logs`, `phlo logs --run` and `phlo why` can show what is unusual. `false` turns the background recorder off. |

### LogRotationConfig

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `max_size` | `str` | `10m` | Size at which a log file rotates. |
| `max_files` | `int` | `3` | Log files kept per container. |

With Docker the logs use the `json-file` driver, which `docker logs` and log shippers read. Podman keeps no rotated files, so it caps each container's `k8s-file` log at `max_size`.

```yaml
infrastructure:
  logging:
    max_size: 50m
    max_files: 5
services:
  trino:
    memory: 6g          # replace the package's limit
  dagster-code:
    memory: unlimited   # no limit for this service
  superset:
    logging:
      max_size: 1m
      max_files: 2
```

Every bundled service declares a memory limit sized for the default workloads (the [scale envelope](scale-envelope.md) runs inside them). Raise a service's limit when Docker reports it `OOMKilled` (`docker inspect <container> --format '{{.State.OOMKilled}}'`). Run `phlo services init` after changing these settings.

### ApiConfig

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `authorization` | `ApiAuthorizationConfig \| None` | `None` | API authorisation settings. |

### ApiAuthorizationConfig

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `backend` | `str \| None` | `None` | Authorisation capability name. |
| `mode` | `str \| None` | `None` | `optional` or `required`. |

For API authorisation, `services.phlo-api.authorization` takes precedence over `api.authorization`.

### WapConfig

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `enabled` | `bool` | `false` | Route materialize and backfill launches through WAP. |
| `strategy` | `Literal["branch", "snapshot"]` | `"branch"` | WAP staging strategy. |
| `job_name` | `str` | `"__ASSET_JOB"` | Dagster asset job. |
| `repository_location_name` | `str \| None` | The active orchestrator's code location | Code location WAP launches bind to (`phlo_dagster.framework.definitions` on Dagster, `airflow` on Airflow). |
| `repository_name` | `str \| None` | `"__repository__"` | Dagster repository. |
| `dagster_url` | `str \| None` | `None` | Remote Dagster GraphQL endpoint. |

### ServiceOverride

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `enabled` | `bool` | `true` | Include the service. |
| `ports` | `list[str] \| None` | `None` | Replace package port mappings. |
| `environment` | `dict[str, str] \| None` | `None` | Merge service environment values. |
| `volumes` | `list[str] \| None` | `None` | Append volume mounts. |
| `extra_hosts` | `list[str] \| None` | `None` | Add Compose host mappings. |
| `depends_on` | `list[str] \| None` | `None` | Replace service dependencies. |
| `command` | `str \| list[str] \| None` | `None` | Replace the container command. |
| `files` | `dict[str, ServiceFileOverride]` | `{}` | Override declared generated files with project-owned sources. |
| `authorization` | `ApiAuthorizationConfig \| None` | `None` | Service-scoped API authorisation. |
| `memory` | `str \| None` | `None` | Memory limit such as `4g`, replacing the package default; `unlimited` removes it. |
| `logging` | `LogRotationConfig \| None` | `None` | Log rotation for this service, replacing `infrastructure.logging`. |
| `type` | `str \| None` | `None` | Set to `inline` for a custom service. |
| `image` | `str \| None` | `None` | Image for an inline service. |
| `build` | `dict[str, Any] \| None` | `None` | Build configuration for an inline service. |
| `healthcheck` | `dict[str, Any] \| None` | `None` | Healthcheck for an inline service. |

### NetworkConfig

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `name` | `str \| None` | `None` | Docker network name. |
| `driver` | `str` | `"bridge"` | Docker network driver. |

## Generated service file overrides

`infrastructure.services.<service>.files` maps generated destinations to project-owned source files. Destinations are relative to `.phlo`. Sources are relative to the project root, beside `phlo.yaml`, and must remain inside that root.

The same mechanism supports every provider that declares generated files. A provider's `service.yaml` declares each destination through `files[].dest`. For directory declarations, only existing bundled files inside that directory are valid targets. New files, whole-directory replacement, unknown paths, path traversal, and generated destination symlinks are rejected. Providers without file declarations have no override targets.

### Precedence and merge rules

Provider templates supply the defaults. Project sources override those defaults on each `phlo services init`, including shared-layout regeneration without `--force`, and on regeneration through `phlo services add` or `phlo services remove`.

The legacy `services.<service>.files` entry point also works. When both entry points configure a service, each field in `infrastructure.services.<service>` replaces the corresponding legacy field. In particular, the canonical `files` mapping replaces the legacy `files` mapping.

| Override field | Default | Meaning |
| --- | --- | --- |
| `source` | Required | Existing UTF-8 file relative to the project root. |
| `mode` | `merge` | `merge` for YAML or JSON, or `replace` for an entire file. |

In `merge` mode, the source must be a mapping. Dictionaries merge recursively. Lists and scalar values replace the corresponding defaults, including empty lists. No list entries are appended, and generation always starts from the provider template rather than yesterday's generated file.

A mapping containing only `$replace` replaces that entire node with its value. Changing a provider's `module` or `class`, or removing its class node, requires `$replace` or whole-file `mode: replace`. Explicit replacement does not retain the old node's configuration.

Native text formats, including Trino properties, JVM options, Alloy configuration, and PostgREST configuration, require `mode: replace`. Phlo does not attempt to merge their syntax. A replacement supplies the complete file, including required provider settings.

Edit a generated file under `.phlo/` directly and the next `phlo services init --force` or `phlo services add` replaces it with phlo's version. Phlo then lists each hand-edited file and the lines you changed, names the `phlo.yaml` setting that controls a line when the service declares one (for example `trino.guardrails.query_max_memory_per_node` for `query.max-memory-per-node`), and keeps your edited copy in `.phlo/replaced-edits/<time>/`. Use a setting or a file override like the ones below to make a change last.

### Dagster concurrency and sensors

This `phlo.yaml` entry uses a project file named `config/dagster-instance.yaml`:

```yaml
infrastructure:
  services:
    dagster:
      files:
        dagster/dagster.yaml:
          source: config/dagster-instance.yaml
```

The project overlay queues runs tagged `workflow=library_catalogue` behind one another and increases the sensor worker count:

```yaml
# config/dagster-instance.yaml
run_coordinator:
  config:
    tag_concurrency_limits:
      - key: workflow
        value: library_catalogue
        limit: 1
sensors:
  num_workers: 8
```

Visitor-count runs with a different workflow tag do not share this limit. This overlay retains PostgreSQL storage, the `PhloRunLauncher` run launcher and run monitoring, the `PhloQueuedRunCoordinator` auditing class, and `sensors.use_threads: true`. Both Dagster services already mount the same generated `dagster` directory at `/opt/dagster`; no daemon-specific overlay or custom mount is needed.

An intentional coordinator replacement uses the following overlay instead:

```yaml
run_coordinator:
  $replace:
    module: dagster
    class: QueuedRunCoordinator
    config:
      max_concurrent_runs: 2
```

This replacement removes Phlo's auditing coordinator. It is not equivalent to changing its nested concurrency settings.

### Other providers

The following entries overlay Grafana provisioning YAML and a bundled dashboard JSON file, and replace Trino and Alloy native text files:

```yaml
infrastructure:
  services:
    grafana:
      enabled: true
      files:
        grafana/provisioning/datasources/datasources.yml:
          source: config/grafana-datasources.yaml
        grafana/dashboards/infrastructure.json:
          source: config/grafana-dashboard.json
    trino:
      files:
        trino/catalog/iceberg.properties:
          source: config/iceberg.properties
          mode: replace
    alloy:
      enabled: true
      files:
        alloy/config.alloy:
          source: config/config.alloy
          mode: replace
```

For example, `config/grafana-dashboard.json` can contain `{"title": "Library metrics", "panels": []}`. The title and panel list replace the defaults while other dashboard fields remain. A `datasources` list replaces the complete provider list, not individual entries selected by name.

Prometheus and Loki YAML use the same merge mode. PostgREST's bundled `postgrest/conf/postgrest.conf` uses replacement mode. API and Dagster Dockerfiles and entrypoint scripts are also declared files, so deliberate whole-file replacement is available for those text files.

### Trino query guardrails

One runaway query can take a shared Trino's time and memory away from scheduled pipelines. Guardrails are off by default: without a `trino.guardrails` block the generated Trino files are exactly the bundled ones. Add the block and run `phlo services init` to turn them on:

```yaml
trino:
  guardrails:
    query_max_run_time: 30m          # Trino query.max-run-time
    query_max_memory: 4GB            # query.max-memory
    query_max_memory_per_node: 512MB # query.max-memory-per-node (bundled default 256MB)
    resource_groups:                 # optional: keep pipelines and interactive use apart
      pipelines: {soft_memory_limit: 70%, hard_concurrency_limit: 4}
      interactive: {soft_memory_limit: 30%, hard_concurrency_limit: 2, max_queued: 20}
    pipeline_users: [phlo-dagster, dagster]   # optional; this is the default
    preview:                         # optional: the read-only preview Trino (see below)
      query_max_run_time: 60s
      query_max_memory: 512MB
```

| Key | Meaning |
| --- | --- |
| `query_max_run_time` | A Trino duration such as `90s`, `30m` or `2h`. A query running longer fails with `EXCEEDED_TIME_LIMIT`. It applies to every query on this Trino, pipelines included, so choose a value longer than your slowest pipeline query. |
| `query_max_memory` | A Trino data size such as `4GB` (units `B`, `kB`, `MB`, `GB`, `TB`, `PB`; case matters). |
| `query_max_memory_per_node` | The same, per node, and not larger than `query_max_memory`. Trino refuses to start when this plus its heap headroom exceeds the JVM heap (`-Xmx1G` bundled); replace `trino/jvm.config` through `services.trino.files` to raise it. Phlo logs a warning when it detects this. |
| `resource_groups.pipelines`, `resource_groups.interactive` | `hard_concurrency_limit` (required, at least 1), `soft_memory_limit` (a percentage such as `70%` or a data size, default `100%`) and `max_queued` (default `100`). |
| `pipeline_users` | Trino users routed to `pipelines`. |

With `resource_groups`, Phlo writes `trino/resource-groups.properties` and `trino/resource-groups.json` (Trino's file-based resource group manager) next to `config.properties`. Sessions whose Trino user is in `pipeline_users` run in `global.pipelines`: Dagster connects as `phlo-dagster`, and the Python resource and generated dbt profiles default to `dagster`, so both names are listed. Every other session runs in `global.interactive`: the Observatory API's own Trino connection (`phlo-api`), Superset and the Trino CLI. If you configure only one group, the other traffic runs in an unlimited `global.default` group. Remove the key and run `phlo services init` again to delete the generated group files.

Observatory's Query page and notebook SQL cells do not use this Trino. They run on the separate read-only `trino-preview` server, which keeps its own run-time (`20s`), scan, memory and concurrency limits. The top-level limits above do not change it. To change its limits, set `preview.query_max_run_time` (a Trino duration, replacing the `20s` default) and/or `preview.query_max_memory` (adds `query.max-memory`) in the same block. Without a `preview` key its configuration is exactly the bundled one. Cells run longer than the limit fail with `EXCEEDED_TIME_LIMIT`, so raise it together with the notebook cell timeout when you need longer notebook queries.


Invalid values stop `phlo services init` with the key and the reason, for example ``trino.guardrails.query_max_run_time: '30 minutes' is not a Trino duration``. Replacing `trino/config.properties` through `services.trino.files` replaces the generated limits too, and Phlo logs a warning. `phlo doctor --security` reports `trino.query_guardrails` at `info` level while the block is missing.

### Trino query audit log

Nothing records who ran which SQL against the lakehouse until you ask. The audit log is off by default: without a `trino.audit_log` key the generated Trino files are exactly the bundled ones and no extra service is added. Add the key and run `phlo services init`, then restart the services:

```yaml
trino:
  audit_log:            # or `audit_log: true` for the defaults
    retention_days: 90  # optional: delete audit files older than this
```

Phlo registers Trino's built-in HTTP event listener (completed queries only) on both the main Trino and the read-only `trino-preview` server that serves Observatory's Query page and notebooks. Both report to a small `trino-audit` service that Phlo adds beside Trino for this key only. It keeps one JSON line per query in `.phlo/audit/trino/queries-YYYY-MM-DD.jsonl`: time, engine (`trino` or `trino-preview`), Trino user and principal, client source, query type, the tables it touched, SQL text, duration, CPU time, rows and bytes read, rows returned and written, peak memory, `status` (`ok` or `error`) and, for a failed query, the error name, type and message.

```bash
uv run phlo audit queries                              # the 50 most recent queries
uv run phlo audit queries --user alice --since 7d      # one user, last week
uv run phlo audit queries --status error --limit 20    # recent failures
uv run phlo audit queries --json                       # the shared JSON envelope
```

| Key | Meaning |
| --- | --- |
| `retention_days` | A whole number of days, at least 1. The sink deletes daily files older than this (checked hourly). Unset keeps every file. |

Things to know before relying on it:

- Delivery is best effort. Trino retries three times; queries that finish while `trino-audit` is down or restarting are not recorded. The log is an operational record, not the tamper-evident chain of regulated mode.
- Queries through the preview server show the preview identity Trino sees (`phlo_api_preview_<environment>`), not the Observatory user. The API's own journal (`phlo audit query`) names that person.
- The SQL text is stored as submitted, literals included. The directory is created with mode `0700`.
- The sink has no published port and no credential: any container on the project network could post a record.
- To stop recording, remove the key and run `phlo services init`. The running `trino-audit` container is removed by the next `phlo services stop` (which removes containers of services the project no longer generates); restart the services to unload the listener. Existing files stay until you delete them.

Invalid values stop `phlo services init` with the key and the reason, for example ``trino.audit_log.retention_days: Input should be greater than or equal to 1``. `phlo doctor --security` reports `trino.query_audit_log` at `info` level while the key is missing and `ok` once it is set.

### Column masks and row filters (`access_policies`)

Every user of a query engine reads every column and row by default. To hide personal data from some users, opt in with a top-level `access_policies` list and run `phlo services init`. Without the key nothing is generated and the engine behaves as before. The policy is engine-agnostic: the selected query engine (`capabilities.defaults.query_engine`) must declare the `access_policy_enforcer` capability, and enforces it. `phlo-trino` does, for both the main Trino and the read-only preview Trino; `phlo-duckdb` does on the DuckLake stack.

```yaml
access_policies:
  - table: sales.customers          # schema.table
    users: [analyst, bi.reader]     # these users are restricted
    column_masks:
      email: "'***'"
      ssn: to_hex(sha256(to_utf8(ssn)))
    row_filter: "region = 'EU'"
  - table: sales.orders
    except_users: [dagster, phlo-dagster, admin]   # everyone else is restricted
    row_filter: "NOT is_internal"
```

| Key | Meaning |
| --- | --- |
| `table` | `schema.table`. |
| `catalog` | Optional engine catalog. Unset covers every catalog, so with Trino the branch catalog (`iceberg_dev`) and the preview catalogs of the same table are protected as well. |
| `users` or `except_users` | Exactly one. `users` restricts the listed users; `except_users` restricts everyone not listed. |
| `column_masks` | Column name to a SQL expression shown in its place, such as `'***'` or `to_hex(sha256(to_utf8(email)))`. It may use the table's other columns and must keep the column's type. The engine's SQL dialect applies. |
| `row_filter` | A SQL predicate. Restricted users only see rows for which it is true. |

#### Table allow-lists

A user reads every table no entry restricts, so a table added later is readable by default. To limit a user to chosen tables instead, add an entry with `tables`:

```yaml
access_policies:
  - users: [consumer_a]
    tables: [marts.orders, reporting.*]   # schema.table or schema.*
    catalog: iceberg                      # optional; unset allows every catalog
```

A user named by an allow-list reads only the tables its allow-lists list, and nothing else: a table created later stays closed to them until it is listed. Masks and row filters from table entries that restrict the user still apply to the allowed tables. Users no allow-list names are unaffected. Allow-lists need an engine that knows who is asking: Trino enforces them on the main server (pair them with `phlo services init --query-auth` so the user name is proven), while the read-only preview server runs as service identities and ignores them. DuckDB has no users, so `phlo services init` refuses allow-lists when DuckDB is the selected engine. Observatory's **Access** tab lists the allow-listed users who can and cannot read each table.

Each entry needs `column_masks` and/or `row_filter`. Two entries that could match the same user on one table are rejected, because engines apply the first matching rule only. If `access_policies` is set and no installed component declares the `access_policy_enforcer` capability, or the selected query engine is not one that does, `phlo services init` stops with an error saying so. Only the selected engine checks the masks and filters in its dialect. Invalid values stop it with the key and the reason, for example ``access_policies.0.row_filter: 'region =' is not valid Trino SQL``. `phlo doctor --security` reports `data.access_policies` at `info` level while the key is missing.

With Trino, Phlo renders Trino's file-based access control (`trino/access-control.properties` and `trino/access-control.json`, with `tables[].columns[].mask` and `tables[].filter`). A restricted user gets `SELECT` only on the table and none of its `$` metadata tables (`customers$files` holds raw column bounds); every other user keeps every privilege. Removing the key and running `phlo services init` deletes the generated files.

To hold a user at no table access while keeping their identity and password, give them an allow-list with no tables: `- {users: [analyst_a], tables: []}`. Do this when you revoke a user's last table. Deleting their only allow-list entry instead puts them back among the users no allow-list names, and a `query_auth` user with `access: read` then reads every table no entry restricts, so the edit would widen their access. `phlo services init` warns, and `phlo doctor --security` reports `data.access_policies` as a warning, when a `query_auth` read user (in `users` or `identity_provider.people`) is in no allow-list while other users are.

To change or revoke access, edit `access_policies` and run `phlo services init`. Trino's Iceberg connector refuses `GRANT` and `REVOKE`, so this is the way to take access away. No restart is needed: both Trino servers re-read their rules every 10 seconds (`security.refresh-period`), and the preview server rebuilds its merged rules when the generated table rules change. Running queries and pipelines are not interrupted; the next query a user starts gets the new rules. If a rewritten rules file cannot be read, Trino keeps refusing access until it can, rather than falling back to no rules.

Things to know:

- A restricted user cannot write to the table. With Trino, pipelines connect as `phlo-dagster` and `dagster`: do not list them under `users`, and list them under `except_users`.
- Only users are supported. Trino groups need a group provider that Phlo does not configure (a group rule would never match) and Iceberg has no SQL roles.
- Phlo does not configure Trino authentication, so a Trino user name is whatever the client says and `users` stops nobody who picks another name. Keep Trino's port on loopback (the default) and prefer `except_users`. Earlier releases listed `TRINO_AUTH_TYPE`, `TRINO_LDAP_*`, `TRINO_OAUTH2_*`, `TRINO_HTTPS_ENABLED`, `TRINO_HTTPS_KEYSTORE_PATH` and `TRINO_ACCESS_CONTROL_*` settings that were never applied; setting one now stops `phlo services init` and `phlo services start` with what to use instead (`--tls` for HTTPS, `access_policies` for access control).
- Policies apply in the query engine only. They do not cover object storage, Nessie or tools that read files directly.
- Publishing marts with `phlo_trino.publishing` (`publish_marts_to_postgres`, `publish_marts_to_target`) copies a protected table the way the preview server shows it to everyone: masked columns hold their mask and only rows passing the row filter are copied, because readers of the copy (Postgres, Hasura, PostgREST, Superset on Postgres) are users Trino never sees. Pass `apply_access_policies=False` to publish the raw table on purpose. Publishing stops with an error when the policies are invalid, or are written for another selected query engine.
- File exports read whatever their writer queries. A writer that builds its query with `context.select(table, columns)` gets every mask and the row filter applied ([Export and send files](../guides/export-files.md#why-use-contextselect)); one that writes its own query reads raw data.
- Observatory's Query page and notebook SQL cells run on the read-only `trino-preview` server as service identities, so there every identity is restricted by every entry, whatever `users` or `except_users` says. The preview entrypoint merges the generated rules (`trino-preview/table-rules.json`) ahead of its own.
- Observatory's legacy table-preview endpoint reads as the API's own identity, so with an engine that masks per user it refuses a protected table (HTTP 403) and points to the asset page or a notebook, where the masks apply.

With DuckDB (`phlo init --stack puddle` or `--stack pond`), nothing is generated: DuckDB runs in-process and has no users, so it applies every entry to everyone where Phlo serves the lake to people, whatever `users` or `except_users` says. That covers the Query page (results, data previews and plans), notebook SQL cells, asset previews and Observatory table previews. Each query is rewritten before it runs so that every reference to a protected table, by any spelling (`customers`, `sales.customers`, `lake.sales.customers`) or through lake views that read it, becomes a subquery that applies `row_filter` to the raw rows and shows each mask in place of its column. Masks and filters are DuckDB SQL; `'***'` and `substr(name, 1, 1) || '.'` work on both engines, while `left()` does not exist on Trino and `md5()` takes text on DuckDB and bytes on Trino. The read path also refuses table functions, a CTE named like a protected table, and any two-part name whose first part is not a schema of the lake (or `information_schema`, `pg_catalog`), such as the DuckLake catalogue `__ducklake_metadata_lake` (which holds inlined rows and column bounds). Pipelines, quality checks and `phlo duckdb query` read the raw tables, as Trino's pipeline identities do, and so does anyone who can open the lake's files. Changes take effect when the API process restarts (`phlo services restart phlo-api`).

### Validation and secrets

Phlo reads, merges, and validates all affected service files before replacing generated service files, Compose layers, environment files, or staged lock metadata. An invalid override reports its destination and, where a native schema is available, its field. Previously generated outputs remain intact. Individual file writes use atomic replacement, but an operating-system write failure is not a transaction across the entire generated directory. Run generation serially for a project.

Core validation checks destination ownership, YAML and JSON syntax, merge structure, and nonempty UTF-8 replacement text without NUL bytes. Providers own native validation through `ServicePlugin.validate_service_file`, also available as `service_plugin_class(file_validator=...)`.

The Dagster provider validates instance fields and the known Phlo queued coordinator, Dagster queued coordinator, and default launcher configuration against Dagster's native schemas. It checks incompatible run-queue and storage sections. Other custom classes receive configurable-class envelope checks only, not their inner configuration schemas or import checks. No custom class is imported or instantiated during validation. Constructor-only checks and environment-dependent values still require runtime validation.

The other providers currently have format validation only. In particular, successful Trino or Alloy text replacement does not prove valid native syntax, supported fields, or working connections. Validate those configurations with the corresponding service before deployment.

Phlo preserves native environment references verbatim, including Dagster `{env: POSTGRES_PASSWORD}`, Trino `${ENV:TRINO_TOKEN}`, and Alloy `sys.env("ALLOY_TOKEN")`. Generation does not resolve those references or copy process or environment-file secrets into the config. Referenced variables must be available in the container at runtime. Literal values in a project source become literal values in generated files, which may be shared in Git. Keep credentials in native environment references rather than in source files.

## Tenant scope

Tenant scope is a request and resource attribute used by API and Observatory surfaces. A tenant identifies the logical boundary for principals, datasets, runs, and policy evaluation. The API authorisation layer receives tenant context with the authenticated principal and applies route guards before provider operations.

Tenant scope does not change the Docker Compose project name, the Iceberg namespace, or the Nessie reference. Those are independent project, catalog, and branch identifiers.

## Environment variables

Environment names are case-insensitive. Core fields use explicit aliases in `src/phlo/config/settings.py`. Package settings use package-specific aliases where defined.

### Core settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `PHLO_ORCHESTRATOR` | `dagster` | Orchestrator adapter. |
| `PHLO_ORCHESTRATOR_NAME` | `dagster` | Alternate orchestrator alias. |
| `PHLO_LOG_LEVEL` | `WARNING` | Default log level. |
| `PHLO_LOG_FORMAT` | `auto` | `auto`, `json`, or `console`. |
| `PHLO_LOG_ROUTER_ENABLED` | `true` | Emit log events to the hook bus. |
| `PHLO_LOG_SERVICE_NAME` | `phlo` | Default log service name. |
| `PHLO_LOG_FILE_TEMPLATE` | `.phlo/logs/{YMD}.log` | Log file template. |
| `PHLO_ENVIRONMENT` | `dev` | Runtime environment label. |
| `ENVIRONMENT` | `dev` | Alternate environment alias. |
| `PHLO_SERVICE_NAMESPACE` | `phlo` | Observability service namespace. |
| `OTEL_SERVICE_NAMESPACE` | `phlo` | Alternate namespace alias. |
| `PHLO_SERVICE_VERSION` | unset | Service version. |
| `OTEL_SERVICE_VERSION` | unset | Alternate service version alias. |
| `PHLO_SERVICE_INSTANCE_ID` | unset | Service instance identifier. |
| `OTEL_SERVICE_INSTANCE_ID` | unset | Alternate instance identifier alias. |
| `PHLO_PROJECT` | unset | Project identifier. |
| `PHLO_DEFAULT_CAPABILITIES` | `{}` | Capability provider mapping. |
| `PLUGINS_ENABLED` | `true` | Enable plugins. |
| `PLUGINS_AUTO_DISCOVER` | `true` | Discover entry points on import. |
| `PLUGINS_WHITELIST` | `[]` | Plugin names allowed to load. |
| `PLUGINS_BLACKLIST` | `[]` | Plugin names excluded from loading. |
| `PLUGIN_REGISTRY_URL` | `https://registry.phlohouse.com/plugins.json` | Plugin registry URL. |
| `PLUGIN_REGISTRY_CACHE_TTL_SECONDS` | `3600` | Registry cache lifetime. |
| `PLUGIN_REGISTRY_TIMEOUT_SECONDS` | `10` | Registry request timeout. |

### Canonical observability settings

The observability profile writes the local observer endpoint and enables concise pretty output. You can override these values in the top-level `env` block in `phlo.yaml`, a project environment file, or the process environment.

| Variable | Profile default | Meaning |
| --- | --- | --- |
| `OBSERVE_HTTP_ENDPOINT` | `http://localhost:10010/v1/events` | Send canonical events to this ingest endpoint. Setting an endpoint enables canonical event emission. |
| `OBSERVE_HTTP_TOKEN` | unset | Bearer token for the observer ingest endpoint. |
| `OBSERVE_HTTP_API_KEY` | unset | API key for the observer ingest endpoint. |
| `OBSERVE_DRAINS` | unset | Comma-separated observe drains. Use `pretty` to select Phlo's formatted console drain explicitly. |
| `PHLO_OBSERVE_ENABLED` | inferred | Set to `false` to disable canonical event emission. Set to `true` to enable SDK defaults without an endpoint. |
| `PHLO_OBSERVE_PRETTY` | `true` | Print canonical events as a concise run narrative. |
| `PHLO_OBSERVE_PRETTY_VERBOSE` | `false` | Include secondary events, diagnostic fields, and the full framework log stream in pretty output. |

`PHLO_LOG_FORMAT` configures the structlog console renderer. It does not enable canonical pretty output. See [Add observability](../guides/add-observability.md) for the setup commands.

### Default-stack settings

#### DagsterSettings

| Variable | Default | Meaning |
| --- | --- | --- |
| `DAGSTER_PORT` | `10006` | Dagster webserver port. |
| `PHLO_WORKFLOWS_PATH` | `workflows` | Workflow directory. |
| `WORKFLOWS_PATH` | `workflows` | Alternate workflow directory alias. |
| `PHLO_FORCE_IN_PROCESS_EXECUTOR` | `false` | Force in-process execution. |
| `PHLO_FORCE_MULTIPROCESS_EXECUTOR` | `false` | Force multiprocess execution. |
| `PHLO_HOST_PLATFORM` | unset | Host platform override. |

The default executor runs a run's steps on threads (up to 16 at once), because phlo's steps mostly wait on the catalogue, object store, query engine and run storage. On Linux, when many steps are ready at once, they are split into batches: the run's own process runs one batch, and up to one worker process per CPU (forked from a server that has already imported Dagster, dlt, pyiceberg, pandas and pyarrow) each load the definitions once and run another batch, so a wide run is not held to one CPU. macOS hosts run every step on threads of the run's own process. `PHLO_FORCE_IN_PROCESS_EXECUTOR` runs steps one at a time in the run's process; `PHLO_FORCE_MULTIPROCESS_EXECUTOR` gives Dagster's own multiprocess executor, which starts a new Python for every step.

#### DltSettings

| Variable | Default | Meaning |
| --- | --- | --- |
| `DLT_DEFAULT_NAMESPACE` | `raw` | Default ingestion namespace. |

#### IcebergSettings

| Variable | Default | Meaning |
| --- | --- | --- |
| `PHLO_ICEBERG_WAREHOUSE_PATH` | `s3://lake/warehouse` | Iceberg warehouse path. |
| `ICEBERG_WAREHOUSE_PATH` | `s3://lake/warehouse` | Alias for the Iceberg warehouse path. |
| `ICEBERG_STAGING_PATH` | `s3://lake/stage` | Staging path. |
| `ICEBERG_DEFAULT_NAMESPACE` | `raw` | Default namespace. |
| `ICEBERG_DEFAULT_REF` | `main` | Default Nessie reference. |
| `PHLO_ICEBERG_S3_ENDPOINT` | The object store's address | S3 endpoint. |
| `ICEBERG_S3_ENDPOINT` | The object store's address | Alias for the S3 endpoint. |
| `PHLO_ICEBERG_S3_ACCESS_KEY` | The object store's own key | S3 access key. |
| `ICEBERG_S3_ACCESS_KEY` | The object store's own key | Alias for the S3 access key. |
| `PHLO_ICEBERG_S3_SECRET_KEY` | The object store's own key | S3 secret key. |
| `ICEBERG_S3_SECRET_KEY` | The object store's own key | Alias for the S3 secret key. |
| `PHLO_ICEBERG_S3_REGION` | The object store's region | S3 region. |
| `ICEBERG_S3_REGION` | The object store's region | Alias for the S3 region. |
| `PHLO_ICEBERG_CATALOG_URI` | `http://nessie:19120/iceberg` | Iceberg REST catalog URI. |
| `ICEBERG_CATALOG_URI` | `http://nessie:19120/iceberg` | Alias for the Iceberg REST catalog URI. |

#### MinioSettings

| Variable | Default | Meaning |
| --- | --- | --- |
| `MINIO_HOST` | `minio` | MinIO hostname. |
| `MINIO_ROOT_USER` | `minio` | MinIO root username. |
| `MINIO_ROOT_PASSWORD` | Generated by `phlo services init` | MinIO root password. Required. |
| `MINIO_API_PORT` | `10001` | MinIO API port. |
| `MINIO_CONSOLE_PORT` | `10002` | MinIO console port. |
| `S3_REGION` | `us-east-1` | S3 region. |

#### NessieSettings

| Variable | Default | Meaning |
| --- | --- | --- |
| `NESSIE_VERSION` | `0.108.3` | Nessie image version. |
| `NESSIE_PORT` | `19120` | Nessie REST API port. |
| `NESSIE_HOST` | `nessie` | Nessie hostname. |
| `NESSIE_API_VERSION` | `v1` | Nessie API version. |
| `NESSIE_DEFAULT_REF` | `main` | Default branch or tag. |
| `NESSIE_QUERY_ENGINE` | unset | Optional query engine capability. |

#### TrinoSettings

| Variable | Default | Meaning |
| --- | --- | --- |
| `TRINO_VERSION` | `477` | Trino image version. |
| `TRINO_PORT` | `10005` | Trino HTTP port. |
| `TRINO_HOST` | `trino` | Trino hostname. |
| `TRINO_CATALOG` | `iceberg` | Default catalog. |
| `TRINO_DEFAULT_REF` | `main` | Default branch or tag suffix. |

#### PostgresSettings

| Variable | Default | Meaning |
| --- | --- | --- |
| `POSTGRES_HOST` | `postgres` | PostgreSQL hostname. |
| `POSTGRES_PORT` | `5432` | PostgreSQL port. |
| `POSTGRES_USER` | `phlo` | PostgreSQL username. |
| `POSTGRES_PASSWORD` | Generated by `phlo services init` | PostgreSQL password. Required. |
| `POSTGRES_DB` | `phlo` | PostgreSQL database. |
| `POSTGRES_MART_SCHEMA` | `marts` | Published table schema. |

#### ObservatorySettings

| Variable | Default | Meaning |
| --- | --- | --- |
| `PHLO_OBSERVATORY_SETTINGS_DB_URL` | unset | Observatory settings database DSN. |

#### Pandera settings

`phlo-pandera` has no settings class. Its decorator defaults are documented in [the Python API reference](python-api.md).

### Other package settings

The remaining package settings classes are `AirbyteSettings`, `AlertingSettings`, `ClickHouseSettings`, `DbtSettings`, `DeltaSettings`, `KafkaSettings`, `LineageSettings`, `OpenMetadataSettings`, `PolarisSettings`, `RustfsSettings`, `SeaweedfsSettings`, `SlingSettings`, and `SupersetSettings`. Their fields and aliases are defined in the corresponding `packages/<package>/src/<module>/settings.py` file.
