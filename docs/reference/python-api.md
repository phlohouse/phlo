# Python API reference

The public APIs below are defined in `phlo`, `phlo-dlt`, `phlo-sling`, and `phlo-pandera`.

## phlo.export

`phlo.export` registers one executable capability asset for a complete set of files. The writer accepts `phlo.exports.ExportContext` and returns `None`. The [runnable export guide](../guides/export-files.md) demonstrates discovery, execution, and consumption.

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `name` | `str` | required | Asset key and destination subdirectory. Must be a single non-empty path component. |
| `destination` | `str \| Path` | required | Local parent directory, resolved at declaration time; a relative path is relative to the project folder (`PHLO_PROJECT_PATH`, else the working directory). Remote URLs are unsupported here; use `deliver_to` to send the set elsewhere. |
| `outputs` | `Mapping[str, str]` | required | Artifact names mapped to distinct relative file paths. At least one output is required. Absolute paths, parent traversal, and the reserved `manifest.json` path are rejected. |
| `depends_on` | `Sequence[str]` | `()` | Upstream asset keys registered as orchestration dependencies. |
| `group` | `str` | `"exports"` | Orchestration asset group. |
| `resources` | `Iterable[str]` | `()` | Required runtime resource keys. |
| `max_retries` | `int` | `0` | Retry count passed to `RunSpec`. |
| `retry_delay_seconds` | `int` | `30` | Retry delay passed to `RunSpec`. |
| `deliver_to` | `Sequence[str]` | `()` | Names under `exports.destinations` in `phlo.yaml` to deliver each published set to (a client's bucket, SFTP server or warehouse). See [Deliver exports](../guides/deliver-exports.md). |

Retries are for temporary failures, and only those Phlo recognises are retried: a connection error, a timeout or another network `OSError`, an HTTP 5xx, 408, 425 or 429, a database driver's `OperationalError` or `InterfaceError`, an S3 client connection or timeout error, and `phlo.exceptions.RetryableError`, which an asset can raise (or chain from) for anything else it knows is temporary. Such a failure anywhere in the error's cause chain allows a retry. Every other error fails the asset at once, without its retries, with the original message: an error the same input repeats (`ValueError`, `TypeError`, `KeyError`, `AttributeError`, `NotImplementedError`, a missing or unreadable file, Phlo validation and configuration errors, pandera schema errors, an HTTP 4xx) and any error Phlo does not recognise, such as a crashed worker process. `phlo.exceptions.NonRetryableError` stops a retry even when it wraps a temporary failure. This applies to every asset with `max_retries`, including dlt ingestion.

`ExportContext` contains `staging_dir`, the canonical `run_id`, the orchestrator-neutral `runtime`, and a mutable `upstream_versions: dict[str, str]`. Version keys must be declared dependencies. References describe the data selected by the writer. Missing references mean that the version is unavailable, not that an unversioned source has a fabricated version.

`resolve_export_manifest(destination, name)` reads `current.json` once, then returns the referenced `ArtifactManifest`. Each entry has an absolute local path in `uri`, SHA-256 checksum, byte size, and its artifact name in `metadata["name"]`. Manifest metadata contains `run_id`, `partition_key`, `ref`, and `upstream_versions`.

The materialisation metadata keys are `phlo/export_manifest`, `phlo/export_manifest_path`, `phlo/export_current_path`, and `phlo/export_run_id`, plus `phlo/export_deliveries` (one result per destination) when `deliver_to` is set. Static asset metadata includes `phlo/export_outputs`, `phlo/export_destination` and `phlo/export_deliver_to`.

`resolve_current_export(root)` returns the current manifest and its path for one export folder (`destination/name`).

### Delivery

With `deliver_to`, every named destination is resolved before the writer runs: an unknown name, a missing `${NAME}` secret, a URL no installed export destination recognises, or settings the destination rejects fail the run without doing work. After the local set is published, it is delivered to each destination in order. Every destination is tried; if any refuses, the run fails after the others are done and the local set stays published, so a retry (or `phlo exports deliver`) sends it again. Destinations make a repeated delivery of the same run safe.

### Local publication and retries

Each attempt gets a fresh temporary directory on the destination filesystem. Phlo copies only declared regular files into a separate complete-set directory, computes checksums, and writes its manifest. Symlink outputs and symlink parent directories are rejected. Undeclared scratch files are discarded.

Phlo renames the complete directory to `destination/name/runs/<sha256-of-run-id>` without replacing an existing complete run. It then atomically replaces `destination/name/current.json` with a pointer to that run's manifest. Consumers must reuse one resolved manifest for all files in a read operation.

Writer failures and missing outputs leave current unchanged. A failure to replace current can leave a complete but unreferenced run directory. Retrying the same identity with the same files and manifest metadata reuses that directory and retries the pointer replacement. Different content, different upstream references, or checksum corruption cause an error instead of overwriting the published run.

The canonical runtime routing run ID is required. Dagster step retries retain that ID. Dagster run re-execution uses the root run ID when available. The `phlo/run_id` run tag explicitly overrides the logical identity. A new export set requires a new logical identity, even if a writer would produce different files under a reused ID.

Successful concurrent runs use last-publication-wins at the atomic pointer replacement, not at start time. Prior run directories remain available without automatic deletion. Attempt directories are removed on normal success or exception, but a killed process can leave temporary directories.

The guarantee covers complete-set visibility on a local filesystem with atomic same-filesystem rename and replacement. It is not a power-loss durability guarantee, an object-storage commit protocol, or a guarantee for network filesystems. Files remain immutable through Phlo's API, not through filesystem permissions. External edits can corrupt them, and `verify_manifest_checksums` detects those edits. Workers must close writers before returning and must not mutate files in background tasks.

## phlo.ingest.dlt

`phlo.ingest.dlt` resolves `phlo_dlt.phlo_ingestion`.

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `table_name` | `str` | required | Destination table name. |
| `unique_key` | `str` | required | Merge and deduplication key. History uses explicit identity in `merge_config`. |
| `group` | `str` | required | Asset group. |
| `validation_schema` | `type[Any] \| None` | `None` | Pandera validation schema. |
| `table_schema` | `Any \| None` | `None` | Explicit table-store schema. Declare the source's columns: the load columns every row carries (`_dlt_load_id`, `_dlt_id` and, with `add_metadata_columns`, `_phlo_row_id`, `_phlo_ingested_at`, `_phlo_partition_date`, `_phlo_run_id`) are added unless the schema already declares them or `schema_policy` is `"drop_extra"`. |
| `partition_spec` | `Any \| None` | `None` | Provider partition specification. |
| `cron` | `str \| None` | `None` | Optional schedule expression. |
| `freshness_hours` | `tuple[int, int] \| None` | `None` | Warning and error freshness thresholds. |
| `max_runtime_seconds` | `int` | `300` | Maximum run duration. |
| `max_retries` | `int` | `3` | Maximum retry count for transient errors; see [phlo.export](#phloexport) for which errors are not retried. |
| `retry_delay_seconds` | `int` | `30` | Delay between retries. |
| `validate` | `bool` | `True` | Enable validation. |
| `strict_validation` | `bool` | `True` | Make validation failures blocking. |
| `merge_strategy` | `Literal["append", "merge", "replace", "history"]` | `"merge"` | Append rows, upsert on `unique_key`, replace every row in one commit, or insert immutable versions. |
| `merge_config` | `dict[str, Any] \| None` | `None` | Merge overrides or required [history policy](#immutable-history-mode). |
| `schema_policy` | `Literal["strict", "additive", "drop_extra"]` | `"strict"` | Schema handling for opted-in table stores. See [Iceberg write schema policies](#iceberg-write-schema-policies). |
| `on_schema_change` | `Literal["evolve", "freeze", "discard_columns", "discard_rows"] \| None` | `None` | What happens when the source schema drifts from the table. Enforced with DLT schema contracts and sets `schema_policy`. See [Source schema-change policy](#source-schema-change-policy). |
| `pii` | `Mapping[str, Literal["hash", "drop", "redact"]] \| None` | `None` | Pseudonymise columns before staging. `hash` is a keyed HMAC-SHA256 hex digest using the project secret `PHLO_PII_HASH_KEY`. See [PII pseudonymisation](#pii-pseudonymisation). |
| `change_tracking` | `bool \| Mapping[str, Any] \| None` | `None` | Write only new or changed rows, optionally soft-delete missing keys and keep a current-rows view. See [Change tracking](#change-tracking). |
| `rejected_rows` | `bool \| Mapping[str, Any] \| None` | `None` | Load the rows that pass `validation_schema` and keep the others in `<table>_rejected`. See [Rejected rows](#rejected-rows). |
| `retention` | `Mapping[str, Any] \| None` | `None` | Opt-in [data retention](#data-retention-policy): delete rows older than a window. |
| `add_metadata_columns` | `bool` | `True` | Add Phlo metadata columns. |
| `owner` | `str \| None` | `None` | Owning team. |
| `consumers` | `list[Consumer \| str] \| None` | `None` | Downstream consumers. |
| `sla` | `SLA \| None` | `None` | Service-level expectations. |
| `capabilities` | `dict[str, str] \| None` | `None` | Per-asset capability providers. |
| `partitioned` | `bool` | `True` | Require a partition key at runtime. |
| `quality_checks` | `Sequence[Callable[[pd.DataFrame], str \| None]] \| None` | `None` | Staged-data checks. On a load with no rows they get an empty frame with the table's columns. |
| `allow_empty` | `bool \| None` | `None` | Whether a run whose source returns no rows succeeds as an empty load (status `no_data`, 0 rows, table unchanged, checks still run). Omitted, partitioned and interval ingestion accept it and unpartitioned ingestion fails. Failed DLT loader jobs always fail the run. |

```python
import phlo


@phlo.ingest.dlt(
    table_name="events",
    unique_key="event_id",
    group="csv",
    validation_schema=EventsSchema,
)
def load_events(partition_date: str) -> object:
    return read_events(partition_date)
```

### Immutable history mode

`merge_strategy="history"` inserts only unseen `(entity_key, version_key)` pairs. It skips committed identical versions and identical duplicates within the batch. Any payload conflict rejects the entire batch before a data or metadata commit. Distinct late versions remain stored regardless of arrival order. An identical replay keeps the first committed row, including its original arrival metadata.

| `merge_config` option | Requirement |
| --- | --- |
| `entity_key` | Explicit entity column name. |
| `version_key` | Explicit immutable version column name, distinct from `entity_key`. |
| `payload_columns` | Nonempty list of distinct comparison column names. Mutually exclusive with `payload_hash_column`. Order does not affect the policy. |
| `payload_hash_column` | Column containing a supplied stable string or binary payload hash. Mutually exclusive with `payload_columns`. The project owns hashing and collision risk. |

Every staged file must supply the selected columns. Identity and hash values cannot be null, empty, or non-finite. Identity values must be scalar. Payload values compare after safe schema alignment, with null equal to null and floating-point NaN equal to NaN, including nested values. Reserved `_phlo_` and `_dlt_` columns cannot define history identity or comparison. Other arrival metadata is excluded by selecting only payload fields. No identity generation or latest-version ordering is provided.

All staged files from one ingestion write form one batch. The provider reads them into memory, so batch size must fit available memory. Iceberg pushes exact incoming `(entity_key, version_key)` pairs into its scan predicates, in groups of at most 1,000 distinct pairs. It projects only identity and comparison fields; unrelated entities sharing version IDs are not materialised for comparison. Schema-policy validation applies before the history write. Compatible additions, policy binding, and inserted rows publish in one transaction. A replay with no new versions publishes no schema or policy changes.

`IcebergResource.history_parquet` accepts `table_name`, `data_paths`, a `HistoryPolicy` from `phlo.capabilities.history`, `override_ref`, `schema_policy`, and optional `evidence_context`. The storage helper is `phlo_iceberg.history.history_to_table`. Providers opt in with `TableStoreSupport.supports_history` and the optional `HistoryTableStore` protocol. Existing table-store providers need not implement a new mandatory method. Unsupported providers fail explicitly before table creation or writes.

Successful writes report `rows_inserted`, `rows_skipped`, `rows_conflicting`, and `rows_deleted=0` through operation evidence and materialisation metadata. Counts describe incoming rows, not attempts. For an unseen pair repeated three times, one row is inserted and two are skipped. For a committed identical pair repeated three times, all three are skipped. On conflict, `HistoryConflictError.metrics` reports zero inserted rows and counts all incoming rows belonging to conflicting pairs. Nonconflicting replay or duplicate rows contribute to `rows_skipped`; unseen rows rejected with the batch are not counted as inserted or skipped.

**Concurrency.** PyIceberg 0.11.1 append asserts the original snapshot head, including the absence of a snapshot on an empty table. Lookup is pinned to that head and uses the same loaded metadata as the transaction. A definite commit conflict reloads the table and repeats preparation, policy validation, lookup, comparison, and insertion. There are at most three whole-operation attempts. Append alone is never retried. Retry exhaustion fails explicitly.

An ambiguous commit exception, including a lost transport response, triggers fresh policy and version readback. `HistoryCommitUnknownError` then fails the operation, even if the versions are now present. Evidence records readback under `reconciliation`, with `outcome="unknown"`. Successful readback partitions distinct incoming identity pairs into `versions_present` (matching committed payload), `versions_missing` (absent), and `versions_conflicting` (different committed payload). These counts sum to the number of distinct incoming pairs, not incoming rows. Two duplicate observations of one committed version therefore report `versions_present=1`. Conflicting readback has `state="conflicting"`; unavailable readback has `state="unavailable"` without version counts. This evidence does not invent inserted or skipped counts from an uncertain commit. A subsequent explicit replay performs the complete comparison again.

**Policy metadata and migration.** Iceberg properties `phlo.history.policy` and `phlo.history.policy.sha256` contain the canonical policy and its SHA-256 fingerprint. The definition includes entity and version columns, comparison mode, payload fields, Iceberg field IDs, types, and policy format version. The first nonempty insertion binds these properties atomically. An unmarked nonempty table is rejected rather than adopted. Missing or incompatible policy metadata requires migration.

`phlo_iceberg.history_adoption.validate_history_adoption(table_name, policy, ref="main")` returns a read-only, snapshot-pinned report covering the full schema and every row batch, including malformed identities, duplicate versions, and conflicting payloads. `adopt_history_table` requires the reviewed `expected_metadata_location`, an `operation_id`, `operator`, and `reason`. It repeats validation before publishing the native policy, a durable audit receipt, and a data-preserving snapshot under UUID, schema, and snapshot guards. It does not retry changed revisions. See [Adopt an existing history table](../guides/adopt-history-table.md) for the comparison contract, explicit adoption API, recovery, and incompatible-table copy procedure.

Policy changes require quiesced writers and validated data/schema migration before rebinding the properties. A snapshot guard does not detect property-only changes. Renames, replaced field IDs, changed comparison types, and altered identity or payload selection cannot silently redefine existing history. Migration must validate uniqueness and payload consistency under the new policy. This API provides no live policy-edit or migration bypass.

The uniqueness guarantee applies to cooperating history writers on the same table/ref. Ordinary append, merge, overwrite, rollback, external writers, and independent refs do not enforce history semantics. They must not mutate a table concurrently with history ingestion or migration.

### Iceberg write schema policies

`IcebergResource.ensure_table`, `append_parquet`, `merge_parquet`, and `overwrite_parquet` accept the keyword-only `schema_policy` argument. The storage helpers `ensure_table`, `append_to_table`, `merge_to_table`, and `overwrite_table` accept the same argument. All default to `"strict"`.

| Policy | Extra source columns | Existing columns |
| --- | --- | --- |
| `strict` | Rejected with an actionable schema error. | Validated and aligned to the target. |
| `additive` | New nullable columns are added using native Iceberg type conversion. Required additions are rejected. | No automatic type or nullability changes. |
| `drop_extra` | Discarded explicitly. | The same safety checks as strict mode. |

All three policies order columns by the target schema, fill missing optional columns with typed nulls, and reject missing or null required fields, including metadata fields. Signed integer and floating-point widening are permitted. Numeric narrowing, floating-point-to-integer casts, and string-to-number coercion are rejected, even when current values fit. Integer-to-floating-point casts require Arrow's exact-value safety check. Decimal casts must preserve scale and integer capacity. Timestamp casts preserve timezone semantics and reject lost precision. Nested columns must retain their structure, and required nested values are checked. Unsupported conversions fail before any data write.

Additive schema updates and data changes publish in the same transaction. Existing field IDs remain unchanged, and historical rows read null in added columns. A failed write does not publish staged schema updates. Competing compatible additions refresh and reconcile the complete write, with at most three attempts. Conflicting types or nullability definitions fail explicitly. Ordinary data conflicts without staged additions remain explicit failures.

`ensure_table` validates an existing declaration without evolving it. Actual additive evolution occurs only after the incoming batch passes validation. Declared changes to existing types or nullability require explicit migration. Missing optional source fields do not mean that the target fields are dropped.

Table stores opt in by advertising `TableStoreSupport.schema_policies` and satisfying the optional `phlo.capabilities.SchemaPolicyTableStore` contract. Iceberg advertises all three policies. The mandatory legacy `TableStore` contract is unchanged. Every supported policy-aware write must accept `schema_policy`; ingestion callers check the selected method signatures before any write, because runtime protocol checks validate attributes rather than signatures. DLT passes unprojected Parquet to opted-in stores so they can detect drift. Providers without this opt-in retain their existing default behaviour and reject explicit alternatives to that default.

Data migration specs expose `destination.schema_policy`, defaulting to `strict`. The executor forwards the selected policy for append, merge, and overwrite, including the append calls for later overwrite chunks. Column mapping preserves unmapped columns; use `drop_extra` for intentional projection rather than assuming mapping drops fields. Overwrite validates both replacement and subsequent append policy contracts before the first chunk is written.

### PII pseudonymisation

`pii` on `phlo.ingest.dlt` maps column names to `hash`, `drop` or `redact`. It is validated at decoration: an unknown action, an empty mapping, a dropped `unique_key` or a dropped column that `validation_schema` or `table_schema` still declares raises `PhloConfigError`. At run time Phlo reads `PHLO_PII_HASH_KEY` from the project secrets (decrypting them when they are encrypted) before calling the source; a missing key, an unreadable secrets store or a key shorter than 32 characters raises `PhloConfigError` naming `phlo services start` and `phlo secrets set`. There is no fallback to an unkeyed hash.

The transform is a DLT map step on every selected resource, so it runs before the staging parquet is written. It accepts dict rows, lists of rows, pandas DataFrames and Arrow tables or batches; any other item type raises. `hash` is `HMAC-SHA256(key, value)` as lowercase hex over the UTF-8 text of the value (strings as is, other scalars with `str`, nested values as sorted compact JSON). It is not salted per column, so a value hashes identically wherever it appears. Nulls stay null and the column becomes a string. A policy column absent from an item is ignored. The asset records the policy in `pii` metadata, and the key is never logged or recorded. Each ingestion engine declares `ingestion_support` (`phlo.capabilities.IngestionSupport`): `in_flight` (phlo-dlt), `staged` (phlo-sling) or `none` (phlo-airbyte, and the default for any plugin that does not declare). The shared resolver `phlo.ingest_policies.resolve_ingest_policies` accepts `pii` and `on_schema_change` for `in_flight` and `staged` engines and refuses them for `none` with an error generated from the declaration. A staged Sling load runs Sling `full-refresh` into a private temporary parquet file (any `tgt_conn`/`tgt_object` is ignored), applies `pii` then `on_schema_change` to the Arrow data, commits through the table store (merge on a single `primary_key`, append without one, overwrite for `mode="full-refresh"`) and deletes the staged files. Decision record: [ADR 0081](../architecture/decisions/0081-opt-in-pii-pseudonymisation-at-ingest.md).

### Source schema-change policy

`on_schema_change` on `phlo.ingest.dlt` chooses, per source, what happens when upstream data stops matching the existing table. It wraps DLT's `schema_contract` (`columns` and `data_type`) and does not reimplement it. DLT runs every partition in a fresh pipeline that remembers no earlier load, so Phlo first copies the destination table's columns into the source's DLT schema, then applies the contract to each selected resource. The first load of a table, or a table that does not exist yet, is not constrained: the source defines it.

| Value | New columns | Changed types | DLT contract | Store `schema_policy` |
| --- | --- | --- | --- | --- |
| `evolve` | Added as nullable columns. | Not migrated. DLT's variant column is added as a new column. | DLT default. | `additive` |
| `freeze` | The run fails before anything is written. | The run fails before anything is written. | `freeze` | `strict` |
| `discard_columns` | Values dropped, the rest loads. | Offending values dropped. | `discard_value` | `drop_extra` |
| `discard_rows` | Rows carrying them are dropped, the rest loads. | Offending rows dropped. | `discard_row` | `strict` |

A `freeze` failure raises `SchemaChangeError` naming the table and the offending column, and states that nothing was written. DLT stops at the first violation, so fix or accept one column and re-run to meet the next. The rejected DLT package is dropped, so a corrected re-run of the same partition loads normally. Type changes are never migrated by any value; use an [explicit schema migration](../guides/manage-catalog-branches-and-migrations.md).

`on_schema_change` and `schema_policy` are two layers of one decision. With `on_schema_change` set, the store policy is derived from the table above, so the layers cannot disagree. Combining it with a non-default `schema_policy` raises `PhloConfigError`. Omitted, nothing changes: `schema_policy` alone applies and its default is still `strict`. Note that `evolve` is therefore opt-in, not the default.

For a source with several resources, only the resource named like the destination table (`table_name`) is judged against the table's columns; the others keep DLT's default and the store policy still applies. The ingestion function must return a `@dlt.resource`, a `@dlt.source` or a generator. A resource whose table name is computed per item cannot be enforced and raises `PhloConfigError`. `freeze`, `discard_columns` and `discard_rows` need a table store that can report its columns through the optional `phlo.capabilities.TableSchemaObserver` contract (`observe_table_schema`); Iceberg implements it, and a store without it raises `PhloConfigError` before extraction. Columns that DLT and Phlo add themselves (`_dlt_*`, `_phlo_*`) are outside the contract. The asset records the choice in its `on_schema_change` metadata.

Relationship to schema contracts and migrations: `on_schema_change` governs only drift the source introduces during an ingestion run. The schema registry (`phlo contracts`) records snapshots, and the schema-migration planner classifies and applies deliberate changes. Neither is read or written by an ingestion run, so they cannot contradict it. Use a migration to make a change on purpose, then keep `freeze` to guard against surprises.

`phlo.ingest.sling` honours `on_schema_change` on a staged load (see [PII pseudonymisation](#pii-pseudonymisation)), enforcing it on the Arrow data with the same four values, and the Airbyte connection decorator is refused from its declared `ingestion_support` of `none`, with a `PhloConfigError` rather than a silent ignore. Kafka consumers keep their own `schema_policy`.

Kafka consumer assets already expose `schema_policy`, defaulting to `additive`. Their direct table-store stager now forwards it to opted-in stores. Additive writes add new nullable fields only; an audit-compatible type widening does not authorise migration of an existing field. Invalid batches fail without committing their source offsets. Non-opted-in stores keep Kafka's existing default calls; explicit non-default policies are rejected. This forwarding applies to the table-store path, not the separate snapshot-promotion catalog API.

This replaces Iceberg's previous implicit extra-column dropping and warning-only cast failures. The documented migration path is [`schema_policy="drop_extra"`](../guides/control-how-rows-are-written.md#schema-policy) for intentional projection, plus corrected input types and explicit schema migrations where necessary. `drop_extra` does not permit lossy casts or missing required fields.

### Change tracking

`change_tracking` on `phlo.ingest.dlt` and `phlo.ingest.sling` is a shared ingestion policy (`phlo.capabilities.change_merge.ChangeMergePolicy`). It makes a merge compare rows instead of replacing them:

| Option | Meaning |
| --- | --- |
| `True` | Hash every source column except the key, load metadata (`_dlt_*`, `_phlo_*`) and `hash_exclude` into `_phlo_row_hash`. Only rows whose hash differs from the live row, or that are new, are written. A run where nothing changed commits nothing, so the table's history gains no snapshot. |
| `hash_exclude` | Columns left out of the hash, such as a fetch timestamp that changes on every call. They are still stored when a row changes. |
| `soft_delete` | `True`, or `{"scope": ["parent_id"]}`. Each batch is the full set of live rows: a live key missing from it gets `_phlo_deleted_at`, and a key that comes back is live again. With `scope`, only keys whose whole scope tuple appears in the batch are considered (a null scope value is a scope like any other), so a child table cut from a parent record soft-deletes per parent. A Sling `where` clause (in the decorator or returned per run) narrows the batch, so it needs a `scope` naming the columns it filters on. |
| `current_view` | Keep a `<namespace>_current.<table>` view of the rows where `_phlo_deleted_at` is null, without the store's columns. |

It needs `merge_strategy="merge"` (dlt) and exactly one key column (`unique_key`, or one Sling `primary_key`); anything else raises `PhloConfigError` when the decorator runs. Sling accepts `soft_delete` only with `mode="full-refresh"`, since an incremental batch is not the full set of rows; its run is staged and commits with the change-tracking merge instead of overwriting. A dlt asset with `soft_delete` must return the full set of live rows on every run (the partition key does not narrow it); a load dlt stages as several files is combined into one batch first, so the soft delete sees every key. A run that returns no rows at all deletes nothing: an empty refetch is far more often a source outage than a source that emptied, so it is treated as no data rather than as "every record is gone".

The table store does the work: it declares which parts it can do in `TableStoreSupport.merge_policies` and implements `phlo.capabilities.ChangeMergeTableStore.change_merge_parquet`, which returns `rows_inserted`, `rows_updated`, `rows_unchanged` and `rows_deleted` (rows soft-deleted). Those counts are the run's materialisation metadata. `require_change_merge_support` refuses, before the source is read or anything is written, a store that lacks a part the policy asks for. DuckLake declares all three. The asset records the policy in `change_tracking` metadata. Decision record: [ADR 0132](../architecture/decisions/0132-change-tracking-merge-policy.md).

### Rejected rows

`rejected_rows` on `phlo.ingest.dlt` is a shared ingestion policy (`phlo.ingest_policies.RejectedRowsPolicy`). `True` turns it on, and `{"max_percent": 5}` also fails a load in which more than 5% of the rows are bad. It needs a `validation_schema` and every row checked, so it is refused with `validate=False` or `validation_mode="sample"`.

| Column of `<table>_rejected` | Meaning |
| --- | --- |
| `rejection_id` | Key made from the row's content and partition. |
| `rejected_row` | The row as JSON, without load metadata (`_dlt_*`, `_phlo_*`). |
| `reasons` | JSON list of `{"column", "rule"}`. `column` is null for a rule about the whole row. |
| `partition_key`, `run_id`, `rejected_at` | The load that rejected it. |

The rejected rows are written first, to the same branch as the good ones. A run on its own branch (write-audit-publish) that is held or fails before publication publishes neither. Without one, each table is written straight away, so if writing the good rows then fails, the rejected rows stay; the retry updates them instead of adding them again. The table store must be able to create a table from an Arrow schema (`phlo.capabilities.ArrowSchemaTableStore`), which Iceberg, DuckLake, Delta and ClickHouse can; another store is refused before the source is read. Sling has no row rules to check, so it does not take the argument. The guide is [Load the good rows and keep the bad ones](../guides/control-how-rows-are-written.md#load-the-good-rows-and-keep-the-bad-ones).

### Data retention policy

`retention` is an argument of the ingestion decorators (`phlo.ingest.dlt`, `phlo.ingest.sling` and the Airbyte connection decorator), not a decorator of its own. It is a mapping with these keys:

| Key | Type | Meaning |
| --- | --- | --- |
| `column` | `str` | Date, timestamp or timestamp-with-zone column rows are aged by. |
| `keep` | duration | Rows older than this are deleted. An integer and a unit: `s`, `m`, `h`, `d`, `w`. |
| `snapshots` | duration, optional | Also expire table history older than this, at least `7d`. |

Omitted (the default), nothing is deleted, no job is created and the asset gains no metadata. A policy is validated when the decorator runs; a malformed one raises `PhloConfigError`. The asset records `phlo/retention` metadata with the policy and the tables it applies to. A dbt model opts in with `meta: {"phlo/retention": {...}}`, and `phlo.yaml` takes `retention:` (table name to the same keys) for tables Phlo did not create; one table cannot carry two different policies.

Enforcement uses the table store, found by capability: a `table_store` provider declares `CapabilitySupport.supports_row_delete` and implements the `phlo.capabilities.RetentionTableStore` protocol (`count_rows_older_than`, `delete_rows_older_than`, and for `snapshots` `expire_history` with `supports_snapshot_expiry`). Core never names an engine; with no declaring store the run raises `PhloConfigError` listing what is installed. Iceberg, DuckLake, Delta and ClickHouse declare both. A policy may name its store with `store`; each named store is resolved before any table is touched. `phlo.retention.run_retention` applies policies and returns a report; `phlo retention run [--dry-run] [--json] [--local]` and the daily `phlo_retention_daily` Dagster schedule call it. See [Delete data past its retention window](../guides/retain-data.md).

## phlo.ingest.sling

`phlo.ingest.sling` resolves `phlo_sling.phlo_sling_replication`.

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `stream_name` | `str` | required | Source stream. |
| `table_name` | `str` | required | Destination table. |
| `source_conn` | `str` | required | Sling source connection name. |
| `group` | `str` | required | Asset group. |
| `target_conn` | `str \| None` | `None` | Sling target connection. |
| `mode` | `Literal["full-refresh", "incremental", "snapshot", "backfill"] \| None` | `None` | Replication mode. |
| `primary_key` | `list[str] \| str \| None` | `None` | Primary key fields. |
| `update_key` | `str \| None` | `None` | Incremental update field. |
| `object` | `str \| None` | `None` | Source object override. |
| `select` | `list[str] \| None` | `None` | Selected source columns. |
| `where` | `str \| None` | `None` | Source filter. |
| `source_options` | `dict[str, Any] \| None` | `None` | Source options. |
| `target_options` | `dict[str, Any] \| None` | `None` | Target options. |
| `cron` | `str \| None` | `None` | Optional schedule expression. |
| `freshness_hours` | `tuple[int, int] \| None` | `None` | Warning and error freshness thresholds. |
| `max_runtime_seconds` | `int` | `600` | Maximum run duration. |
| `max_retries` | `int` | `3` | Maximum retry count for transient errors; see [phlo.export](#phloexport) for which errors are not retried. |
| `retry_delay_seconds` | `int` | `30` | Delay between retries. |
| `owner` | `str \| None` | `None` | Owning team. |
| `consumers` | `list[Consumer \| str] \| None` | `None` | Downstream consumers. |
| `sla` | `SLA \| None` | `None` | Service-level expectations. |
| `retention` | `Mapping[str, Any] \| None` | `None` | Opt-in [data retention](#data-retention-policy) for the landed table. |
| `change_tracking` | `bool \| Mapping[str, Any] \| None` | `None` | Staged change-tracking merge on one `primary_key`. See [Change tracking](#change-tracking). |

```python
import phlo


@phlo.ingest.sling(
    stream_name="public.users",
    table_name="users",
    source_conn="PHLO_POSTGRES",
    group="ingestion",
    mode="incremental",
    update_key="updated_at",
)
def replicate_users(context: object) -> dict[str, str]:
    return {}
```

## phlo.quality.pandera

`phlo.quality.pandera` resolves `phlo_pandera.phlo_pandera`.

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `table` | `str` | required | Table or asset relation. |
| `checks` | `List[QualityCheck]` | required | Quality checks to execute. |
| `asset_key` | `Optional[str]` | `None` | Override the asset key. |
| `group` | `Optional[str]` | `None` | Asset group. |
| `blocking` | `bool` | `True` | Fail the asset on a failed check. |
| `partition_aware` | `bool` | `True` | Scope checks to the current partition. |
| `warn_threshold` | `float` | `0.0` | Warning threshold. |
| `partition_column` | `str` | `"_phlo_partition_date"` | Partition column. |
| `rolling_window_days` | `int \| None` | `7` | Rolling evaluation window. |
| `full_table` | `bool` | `False` | Evaluate the full table. |
| `description` | `Optional[str]` | `None` | Asset description. |
| `query` | `Optional[str]` | `None` | Query override. |
| `backend` | `str \| None` | project default | Query engine to run checks on: any installed `query_engine` capability (Trino, ClickHouse, ...) or in-process `duckdb`. Omitted, it uses `capabilities.defaults.query_engine`, the only installed engine, or Trino. |
| `owner` | `str \| None` | `None` | Owning team. |
| `consumers` | `list[Consumer \| str] \| None` | `None` | Downstream consumers. |
| `sla` | `SLA \| None` | `None` | Service-level expectations. |

```python
import phlo


@phlo.quality.pandera(table="raw.events", checks=[NullCheck(columns=["name"])])
def event_quality() -> object:
    return events
```

## phlo.quality.rules

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `table` | `str` | required | Table or asset relation. |
| `rules` | `list[Any]` | required | Provider-neutral quality rules. |
| `provider_name` | `str` | `"pandera"` | Quality provider. |
| `asset_key` | `str \| None` | the asset that writes `table` | Asset that the check is attached to. |
| `blocking` | `bool` | `True` | Fail the run when a rule fails. `False` reports it as a warning. |
| `full_table` | `bool` | `False` | On a partitioned asset, read every row and not only the partition that was loaded. |
| `**kwargs` | `Any` | no default | Additional provider options. |

```python
import phlo


@phlo.quality.rules(
    table="raw.events",
    rules=[phlo.not_null("name"), phlo.unique("event_id")],
)
def event_rules() -> None:
    return None
```

The function names the check, and its body is not used. The rules run after the asset has written the table. See [Add quality checks](../guides/add-quality-checks.md).

## Neutral quality rules

### `not_null`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `columns` | `str` positional, variadic | required | Columns that must not contain null values. |

### `unique`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `columns` | `str` positional, variadic | required | Columns forming a unique key. |

### `freshness`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `column` | `str` | required | Timestamp column. |
| `hours` | `float` keyword-only | required | Maximum age in hours. |
| `reference_time` | `datetime \| None` keyword-only | `None` | Evaluation reference, otherwise the current clock. |
| `require_timestamps` | `bool` keyword-only | `False` | Fail when no usable timestamp exists. |

### `range_between`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `column` | `str` | required | Numeric column. |
| `min_value` | `float \| int \| None` | `None` | Inclusive lower bound. |
| `max_value` | `float \| int \| None` | `None` | Inclusive upper bound. |

### `accepted_values`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `column` | `str` | required | Column to inspect. |
| `values` | `list[Any]` | required | Allowed values. |

```python
rules = [
    phlo.not_null("name"),
    phlo.unique("event_id"),
    phlo.freshness("updated_at", hours=24),
    phlo.range_between("value", min_value=0, max_value=100),
    phlo.accepted_values("status", ["open", "closed"]),
]
```

### `grain` and `reconcile_aggregate`

`phlo.grain(*columns)` requires non-null, jointly unique business identities.
`phlo.reconcile_aggregate(*, name, source, source_column, target_column, ...)`
compares a numeric aggregate across source and target relations through
`phlo.quality.rules`. See [dataset constraints](quality-checks.md#dataset-grain)
for parameters, scope, logical references, and publication-policy semantics.

## phlo.flow decorators

Each decorator registers a declaration about a table: who owns it, who reads it and what they can expect. None of them writes data or appears as an asset you can run. `phlo governance check` reads them, and the function body is not called.

### `publish`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `table` | `str` | required | Published table. |
| `audience` | `list[str] \| None` | `None` | Intended audience. |
| `owner` | `str \| None` | `None` | Owner. |
| `freshness_hours` | `int \| None` | `None` | Freshness expectation. |
| `depends_on` | `list[AssetDependency] \| None` | `None` | Asset dependencies. |
| `group` | `str` | `"publish"` | Asset group. |
| `consumers` | `list[Consumer \| str] \| None` | `None` | Consumers. |
| `sla` | `SLA \| None` | `None` | Service-level expectations. |
| `description` | `str \| None` | `None` | Asset description. |
| `approve` | `bool` | `False` | Hold publication until a person approves the run. See [write-audit-publish](../concepts/write-audit-publish.md). |

```python
@phlo.publish(table="marts.daily_sales", owner="analytics")
def daily_sales() -> None: ...
```

### `observe`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `table` | `str` | required | Observed table. |
| `freshness_hours` | `int \| None` | `None` | Warning freshness threshold. |
| `row_count_change` | `dict[str, float] \| None` | `None` | Row-count movement thresholds. |
| `depends_on` | `list[AssetDependency] \| None` | `None` | Asset dependencies. |
| `group` | `str` | `"observe"` | Asset group. |
| `description` | `str \| None` | `None` | Asset description. |

```python
@phlo.observe(table="marts.daily_sales", freshness_hours=24)
def daily_sales_observation() -> None: ...
```

### `contract`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `table` | `str` | required | Contract table. |
| `owner` | `str \| None` | `None` | Owner. |
| `consumers` | `list[Consumer \| str] \| None` | `None` | Consumers. |
| `pii` | `bool` | `False` | Whether the table contains PII. |
| `freshness_hours` | `int \| None` | `None` | Freshness expectation used to build an SLA. |
| `lifecycle` | `str \| None` | `None` | Lifecycle label. |
| `sla` | `SLA \| None` | `None` | Service-level expectations. |
| `metadata` | `dict[str, Any] \| None` | `None` | Additional metadata. |

```python
@phlo.contract(table="marts.daily_sales", owner="analytics")
def daily_sales_contract() -> None: ...
```

### `access`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `table` | `str` | required | Protected table. |
| `roles` | `list[str]` | required | Roles with access. |
| `pii_columns` | `list[str] \| None` | `None` | PII columns. |
| `policy` | `str` | `"read"` | Access policy name. |
| `metadata` | `dict[str, Any] \| None` | `None` | Additional metadata. |

```python
@phlo.access(table="marts.daily_sales", roles=["analyst"])
def daily_sales_access() -> None: ...
```

### Backfills and schedules

The dormant `phlo.backfill` and `phlo.schedule` decorators were removed in
0.19.0. Launch partition backfills for provider assets with the `phlo backfill`
CLI:

```bash
uv run phlo backfill daily_sales --start-date 2025-01-01 --end-date 2025-01-07
```

Schedule assets through a provider decorator's `cron` argument or native
Dagster schedules:

```python
import phlo
import pandera.pandas as pa


class SalesSchema(pa.DataFrameModel):
    date: str
    sales: int


@phlo.ingest.dlt(
    table_name="daily_sales",
    unique_key="date",
    group="sales",
    validation_schema=SalesSchema,
    cron="0 2 * * *",
)
def daily_sales_source():
    yield {"date": "2025-01-01", "sales": 42}
```

The `publish`, `observe`, `contract`, and `access` declarations feed the governance metadata plane.
No shipped Phlo package currently supplies the `transform` transformation and
asset providers required by `phlo.transform.sql`. Without both providers, it raises
`ModuleNotFoundError` before capturing SQL or registering an asset. Use dbt or
explicit asset-provider declarations instead. A separately installed plugin that
supplies both providers can enable SQL authoring through this decorator.

## Removal schedule

New deprecations use the helpers in `phlo.deprecation` and are recorded in `registry/compatibility/register.json`; the [stability policy](stability-policy.md) lists what is deprecated now and the rules. The tables below are the 0.19.0 removals.

The following deprecated Python names and plugin SDK types were removed in
0.19.0. The `phlo migrate decorators-2026-05 PATH` codemod remains through at
least 0.20.0 to rewrite the removed decorator names. Its C901 exception ends
only when the codemod is removed.

| Removed name | Replacement |
| --- | --- |
| `phlo.phlo_ingestion`, `phlo.ingestion.phlo_ingestion`, and the callable `phlo.ingestion(...)` module | `phlo.ingest.dlt` or `phlo.ingest.provider(name)` |
| `phlo.get_ingestion_assets`, `phlo.ingestion.get_ingestion_assets` | `phlo.ingest.assets("dlt")` |
| `phlo.phlo_quality`, `phlo.quality.phlo_quality` | `phlo.quality.pandera` or `phlo.quality.provider(name)` |
| `phlo.backfill` | The `phlo backfill` CLI for partitioned provider assets |
| `phlo.schedule` | A provider decorator's `cron` argument or native Dagster schedules |
| `SyncToAsyncIngesterAdapter`, `AsyncToSyncIngesterAdapter`, `SyncToAsyncTransformerAdapter`, `AsyncToSyncTransformerAdapter` | Implement the target sync or async contract directly |
| `TransformationPlugin` and the `phlo.plugins.transforms` plugin family | `AssetProviderPlugin` or `TransformationProviderPlugin` |
| Dagster `IngestionEnginePlugin` | Capability specs translated by an orchestrator adapter |

`TransformationProviderPlugin` and `AssetProviderPlugin` remain supported
provider boundaries.

The Observatory production model aliases, the profile `pipeline` field,
production `last_run`, and the Dataset `/api/observatory/pipelines` route were
removed in 0.19.0. The [Dataset production name inventory](public-name-compatibility.md)
lists each replacement. Replacements describe production stages and operations,
not jobs or publication transitions. Existing Jobs UI URLs remain supported.

The compatibility paths below were removed in 0.19.0, together with their
usage counters. Use the replacement.

| Removed compatibility path | Removed counter | Replacement |
| --- | --- | --- |
| `PHLO_REGULATED_MODE` environment fallback, the phlo.yaml `regulated_mode` key, and the aliases `is_regulated_mode_enabled`, `PHLO_REGULATED_MODE_ENV`, `get_regulated_mode_config`, `create_regulated_mode_bridge`, `run_regulated_mode_validation`, and `require_regulated_mode_validation` | `phlo.legacy.regulated_mode_env.uses` | `PHLO_REGULATED` or `regulated: true` in `phlo.yaml`; `is_regulated`, `PHLO_REGULATED_ENV`, `get_regulated_config`, `create_regulated_bridge`, `run_regulated_validation`, and `require_regulated_validation`. A `regulated_mode` key now fails phlo.yaml validation, and a set `PHLO_REGULATED_MODE` raises when neither `PHLO_REGULATED` nor explicit configuration decides regulated mode. |
| Legacy Dagster `.env` and `.env.local` attachment per generated Phlo-dev service | `phlo.legacy.dagster_env_file.uses` | `phlo services migrate` to `overrides/.env` and `secrets/.env`. Generation fails while either legacy file remains; `phlo services migrate` also accepts a project that has only `.env.local`. |
| Legacy MCP JSONL debug tracing (`--trace-file`, `PHLO_MCP_TRACE_FILE`) and its readers `load_spans` and `render_trace_tree` | `phlo.legacy.mcp_jsonl_span.uses` | `OBSERVE_DRAINS` or `OBSERVE_HTTP_ENDPOINT`. Canonical trace queries remain supported. |

## Contracts

### `Consumer`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `name` | `str` | required | Consumer name. |
| `contact` | `str \| None` | `None` | Consumer contact. |
| `usage` | `str \| None` | `None` | Description of use. |

```python
consumer = phlo.Consumer(name="analytics", contact="analytics@example.com")
```

### `SLA`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `freshness_hours` | `int \| None` | `None` | Freshness limit. |
| `quality_threshold` | `float` | `1.0` | Required quality ratio. |
| `max_failures` | `int \| None` | `None` | Allowed failures. |
| `notify` | `list[str] \| None` | `None` | Notification recipients. |
| `freshness_column` | `str \| None` keyword-only | `None` | Data timestamp column for an explicit freshness promise. Requires `freshness_hours`. |
| `freshness_reference_time` | `datetime \| None` keyword-only | `None` | Timezone-aware historical evaluation reference. Requires a column and threshold. |

```python
sla = phlo.SLA(freshness_hours=24, quality_threshold=0.99)
```

Explicit SLA freshness executes when attached to `phlo.quality.pandera`.
Governance declarations alone remain metadata-only. See
[SLA data freshness](quality-checks.md#sla-data-freshness) for timezone, missing-data,
serialisation, and compatibility semantics.

## Helpers and relation references

### `read_dataframe`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `query` | `str \| LogicalRelation` | required | SQL query or logical relation. |
| `params` | `list[object] \| tuple[object, ...] \| None` | `None` | Query parameters. |
| `query_engine` | `Any` | `None` | Query-engine override. |
| `runtime` | `Any` | `None` | Runtime context. |
| `schema` | `str \| None` | `None` | Schema override. |
| `schema_class` | `type[Any] \| None` | `None` | Result schema class. |

```python
frame = phlo.read_dataframe("select * from raw.events")
```

### `synthetic_key`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `dialect` | `str` | required | SQL dialect. |
| `fields` | `Iterable[str]` | required | Fields used in the key. |
| `namespace` | `str \| None` | `None` | Optional key namespace. |

```python
key = phlo.synthetic_key(dialect="trino", fields=["tenant_id", "event_id"])
```

### `quote_identifier`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `identifier` | `str` | required | Identifier to quote. |

```python
quoted = phlo.quote_identifier("event_id")
```

### `LogicalRelation`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `asset_key` | `str` | required | Logical asset key. |
| `catalog` | `str \| None` | `None` | Physical catalog. |
| `schema` | `str \| None` | `None` | Physical schema. |
| `table` | `str \| None` | `None` | Physical table. |
| `relation` | `str \| None` | `None` | Complete physical relation. |
| `metadata` | `Mapping[str, Any]` | `field(default_factory=dict)` | Relation metadata. |

```python
relation = phlo.LogicalRelation(asset_key="dlt_events", schema="raw", table="events")
```

### `ref`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `name` | `str` | required | Asset name. |
| `registry` | `CapabilityRegistry \| None` | `None` | Registry override. |
| `discover` | `bool` | `True` | Discover capabilities before resolving. |

```python
events = phlo.ref("dlt_events")
```

### `source`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `source_name` | `str` | required | Source name. |
| `table_name` | `str` | required | Source table. |
| `registry` | `CapabilityRegistry \| None` | `None` | Registry override. |
| `discover` | `bool` | `True` | Discover capabilities before resolving. |

```python
users = phlo.source("crm", "users")
```
