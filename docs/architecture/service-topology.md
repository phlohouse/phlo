# Service topology

Service manifests are owned by provider packages and combined by the compose generator. `default: true` controls default selection; it does not establish support. The support authority is [`registry/support/v1.json`](../../registry/support/v1.json).

## Typed authority and projections

[`ServiceDefinition`](../../src/phlo/plugins/discovery/_service_definition.py) is
the single typed topology authority. Provider packages author its existing YAML
input, including primary `service.yaml` files and companion or explicitly
registered manifests. There is no second central registry of service names.
Identities remain open strings so third-party providers can declare services.

The authority owns service identity, top-level `depends_on`, and typed
`ServicePort` values parsed from `compose.ports`. Ports carry integer container
and host defaults, the override variable, bind address, and protocol. The CLI
ports command uses the same parser. Dependency discovery and selected-service
Compose generation use the same `ServiceDefinition` objects.

The [generated topology reference](../reference/service-topology.md) and its
[JSON projection](../reference/generated/service-topology.json) cover all
first-party primary and companion manifests, including explicitly registered
PostgreSQL exporter and volume setup files. They are outputs, not authorities.
Change topology in the owning package, then run `make docs-reference-generate`.
Do not edit generated projections by hand.

`make docs-reference-check`, already required by CI's Python lane and
`make check`, compares manifests with the committed projections without writing
them. A valid identity, port, or dependency change fails until its projections
are deliberately regenerated and reviewed. The generator also rejects duplicate
identities, unknown first-party dependencies, cycles, conflicting
`compose.depends_on`, and disagreement between host-port fallback values and
`env_vars` defaults. Regeneration cannot conceal those invalid declarations.
Negative tests mutate real `service.yaml` copies in each topology dimension and
assert that the read-only check fails without changing the saved projection.

These are startup dependencies, not every runtime network call. For example,
the API has a PostgreSQL startup dependency but can call optional orchestrator
and query providers. Global validation covers the first-party inventory, not
external provider identities. Project selection, deployment overrides, native
mode, and production exposure rules remain the Compose generator's concern.
Generated Compose is authoritative for that selected deployment, not a
competing authored topology.

## Service roles

A service never names the provider of something it only uses. It lists the
roles it needs under `requires`, and providers list the roles they fill under
`provides`, with the values consumers read:

```yaml
# packages/phlo-minio/src/phlo_minio/service.yaml
provides:
  object_store:
    endpoint: http://minio:9000
    access_key: ${MINIO_ROOT_USER:-minio}
    secret_key: ${MINIO_ROOT_PASSWORD:?Run phlo services init to generate MINIO_ROOT_PASSWORD}

# packages/phlo-trino/src/phlo_trino/service.yaml
requires:
  - object_store
compose:
  environment:
    S3_ENDPOINT: "{{object_store.endpoint}}"
```

When services are selected, [`RoleBinder`](../../src/phlo/plugins/discovery/service_roles.py)
binds each required role to one provider: the enabled provider (the one marked
`default: true` when several are enabled), or else the one installed provider
marked `default: true`. It adds that provider to the
consumer's `depends_on` and fills every `{{role.key}}` placeholder in the
consumer's compose block, configs, secrets, `secret_env` and `env_vars`
defaults. Generated Compose therefore contains only concrete names. Several
enabled providers of one role with no default among them, a role with no provider, or a placeholder for a role the
service does not require all fail generation with a message naming the fix.

The internal TLS overlay (`tls:`) reads role values the same way, for example
`S3_ENDPOINT: "{{object_store.tls_endpoint}}"`. A provider that serves TLS
declares `tls_endpoint`; one that does not (RustFS today) leaves it out, which
only fails generation when the project turns TLS on.

Files copied verbatim, such as Trino catalogue properties, read role values from
the container environment instead (`s3.endpoint=${ENV:S3_ENDPOINT}`).

A role can follow the project's query engine instead of the selected services. Its provider
names the engine that it answers for under `query_engine`, or `"*"` for every engine that no
other provider names. `sql_endpoint` works this way: Superset gets Trino on a lake and
phlo-api on a puddle and a pond.
[`engine_roles.py`](../../src/phlo/plugins/discovery/engine_roles.py) binds these when services
are discovered.

Swapping a provider is a selection change. To store the lakehouse in RustFS instead
of MinIO:

```bash
uv run phlo services remove minio
uv run phlo services add --service rustfs
```

Trino, Nessie, Polaris and Dagster then use RustFS without edits.
`object_store` is the first role; others follow the same pattern.

`ingress` is a role that phlo looks for itself, and it has no values. The service with it,
Traefik, serves the services whose compose labels give them a name. phlo puts those names
behind sign-in and lists them in `phlo services ports`.

## Core and API topology

```text
postgres-volume-setup -> postgres ----+
minio-volume-setup ---> minio -------+----> nessie ----> trino ----> dagster
                                     |                     |
                                     +---------------------+
                        minio ----> minio-setup

postgres ---------------------------> phlo-api ----> observatory
```

Setup and companion services can add edges not shown in a package's primary `service.yaml`. The generated compose model is authoritative for a selected package set.

All blessed-core services in this table currently have alpha maturity and blocked release gates. “Blessed core” is a target profile, not a production-readiness claim; see the [support matrix](../reference/support-matrix.md).

Dependencies and ports come from the generated reference above. This table
records state and readiness responsibilities rather than duplicating topology.

| Service | Package owner; target profile | Persistent or mounted state | Health |
| --- | --- | --- | --- |
| `postgres-volume-setup` | `phlo-postgres`; blessed core | Prepares `postgres-data` | One-shot completion |
| `postgres` | `phlo-postgres`; blessed core, default | `postgres-data:/var/lib/postgresql` | `pg_isready` |
| `minio-volume-setup` | `phlo-minio`; blessed core | Prepares `minio-data` | One-shot completion |
| `minio` | `phlo-minio`; blessed core, default | `minio-data:/bitnami/minio/data` | `/minio/health/ready` |
| `minio-setup` | `phlo-minio`; blessed core | Creates required buckets | One-shot completion |
| `nessie` | `phlo-nessie`; blessed core, default | Catalogue state in PostgreSQL; read-only `./nessie` authorisation config; warehouse in MinIO | `/api/v1/config` |
| `trino` | `phlo-trino`; blessed core, default | Generated `./trino` configuration, mounted read/write | `/v1/info/state` must be `ACTIVE` |
| `dagster` | `phlo-dagster`; blessed core, default | `./dagster:/opt/dagster` and project at `/app` | `/server_info` |
| `dagster-daemon` | `phlo-dagster`; blessed core | Shares Dagster home and PostgreSQL run storage | Process/service health from generated compose |
| `phlo-api` | `phlo-api`; blessed core, `api` profile | Read-only project plus writable `.phlo/observatory`, `.phlo/state`, and logs | `/health` |
| `observatory` | `phlo-observatory`; blessed core, `api` profile | No service-owned named volume | `/healthz` |

The principal manifests are [PostgreSQL](../../packages/phlo-postgres/src/phlo_postgres/service.yaml), [MinIO](../../packages/phlo-minio/src/phlo_minio/service.yaml), [Nessie](../../packages/phlo-nessie/src/phlo_nessie/service.yaml), [Trino](../../packages/phlo-trino/src/phlo_trino/service.yaml), [Dagster](../../packages/phlo-dagster/src/phlo_dagster/service.yaml), [API](../../packages/phlo-api/src/phlo_api/service.yaml), and [Observatory](../../packages/phlo-observatory/src/phlo_observatory/service.yaml).

## Optional services

| Support tier | Services and profile | Main dependency or state |
| --- | --- | --- |
| Optional target: supported; current: alpha | `hasura`, `postgrest` (`api`) | PostgreSQL; Hasura metadata and exposed schemas live there |
| Optional target: supported; current: alpha | `oauth2-proxy`, `traefik` (`proxy`) | Identity provider and Docker socket respectively; no state of their own |
| Optional target: supported; current: alpha | `clickhouse` plus setup, `rustfs` plus setup and volume setup | Alternative data services with package-owned volumes |
| Optional target: supported; current: alpha | `clickstack` | Logs, traces and metrics |
| Optional target: supported; current: alpha | `superset` | Superset metadata and application state |
| Optional target: supported; current: alpha | `pgweb` | Direct PostgreSQL browser, read-only with `PGWEB_READ_ONLY`; blocked in regulated mode |
| Preview | `alloy`, `grafana`, `loki`, `prometheus`, `phlo-observer` and DB setup (`observability`) | Metrics, logs, traces, and observer databases/volumes |
| Preview | `kafka`, `polaris` | Alternative data services with package-owned volumes |
| Preview | `openmetadata` plus setup, MySQL, and Elasticsearch (`openmetadata`) | Metadata, search, and database volumes |

Some optional manifests currently say `default: true`, notably Superset and pgweb. That flag affects selection only, not their support tier. Select profiles explicitly and inspect `phlo services list` or the generated compose before deployment.

The generated reference lists optional host-port defaults and their override
variables. Services without a host mapping, such as oauth2-proxy in its primary
manifest, remain reachable only on the Compose network unless another component
publishes them.

## Credentials and network exposure

Bundled manifests require secrets rather than known password fallbacks.
`phlo services init` generates fresh local secrets and preserves existing
values on regeneration. PostgreSQL still defaults to user and database `phlo`,
but its password is required. Dependent services consume the configured
credentials unless service-specific credentials override them. OAuth2 proxy
requires issuer, client, and cookie secrets.

Alloy and Traefik access Docker through package-owned read-only socket proxies
on authored private networks. Alloy depends on both Loki and `alloy-docker`.
Loki's setup dependency must complete successfully before Loki starts.

Do not use shared credentials in production. The production compose renderer removes core host ports and routes and rejects default/shared credentials. Put secrets in the supported credential source, use service-specific principals, enable TLS and backend-native authentication, and expose browser services through the approved ingress. See the [production renderer](../../src/phlo/plugins/compose/generator.py) and [regulated surface inventory](regulated-surface-inventory.md).

## Backup ownership

`phlo backup create` captures the whole lakehouse from the project's resolved Compose files: every PostgreSQL database and role (Dagster, Observatory, Nessie and Hasura state included), every other named volume (MinIO objects, which hold all Iceberg data and metadata, and optional-service volumes), generated secrets, environment layers and read-write project bind mounts. Trino is stateless apart from generated configuration. See [Backup and restore](../reference/backup-and-restore.md).

## Start and stop considerations

`phlo services start` resolves dependencies, starts compose services, waits for health, then runs post-start hooks such as Nessie branch initialisation and dbt compilation. One-shot setup services must complete successfully. Cold Dagster and Trino starts have extended health start periods; do not replace readiness with process-running checks.

Stop the same selected profiles you started. The stop command activates all discovered profiles when it needs to address the full generated project, which prevents profiled containers from being left behind. Normal stop preserves volumes. `phlo services stop --volumes` deletes persistent named-volume data and is not a restart operation. Back up state and confirm the target before using it.

Production generation deliberately changes exposure and credential requirements. Generate and validate the production compose rather than copying the development port and credential assumptions from this page.
