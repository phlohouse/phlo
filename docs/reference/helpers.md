# Helper functions

<!-- Generated from src/phlo/helpers by scripts/generate_reference_docs.py. Do not edit this page directly. -->

Small functions for the code in your pipelines, so that you do not have to write them yourself. All of them come from one place:

```python
from phlo.helpers import query_scalar, reconcile_counts

loaded = query_scalar("SELECT count(*) FROM raw.orders")
result = reconcile_counts(1200, loaded, tolerance=5)
print(result.passed)
```

They work with the query engine and the table store that the project uses. You need none of them: a load, a model or a check does its job without. The [Python API](python-api.md) has the decorators.

A function that reads or writes also takes `query_engine`, `table_store` or `runtime`. Leave them out, and phlo uses what the project has chosen.

`read_table` and `read_partition` stop after 1,000 rows. Give `limit=None` for all of them.

## Read tables

- `query_exists(sql)`: Return whether a read-only query returns any truthy row/value.
- `query_scalar(sql)`: Execute a query expected to return one scalar value.
- `read_dataframe(query, *, params=None, schema=None, schema_class=None)`: Read a query or logical relation as a DataFrame through the active query engine.
- `read_partition(table_name, partition_key, *, partition_column='_phlo_partition_date', limit=1000)`: Read one table partition.
- `read_table(table_name, *, columns=None, scope=None, limit=1000)`: Read a table through the active query engine.
- `safe_query(sql, *, limit=None, schema=None)`: Execute a read-only query through a query engine.
- `sample_table(table_name, *, limit=20)`: Read a small sample from a table.
- `write_parquet_batch(data, path, *, index=False)`: Write a pandas-like DataFrame or Arrow table to a parquet file.

## Work with days

- `expected_partitions(*, start, end=None, existing=None)`: Compare expected daily partitions with an optional existing set.
- `parse_partition_key(partition_key)`: Parse a daily partition key.
- `partition_key_today(*, timezone=None)`: Return today's daily partition key in the requested timezone, or the project's.
- `partition_range(start, end, *, inclusive=True)`: Return daily partition keys between start and end.
- `partition_scope(partition_key=None, *, partition_column='_phlo_partition_date', start=None, end=None, rolling_window_days=None, full_table=False)`: Build a normalized partition scope.
- `previous_partition(partition_key, *, days=1)`: Return the previous daily partition key.
- `rolling_partition_range(*, days, end=None, timezone=None)`: Return a trailing daily partition range ending at end or today.
- `PartitionScope(partition_key=None, partition_column='_phlo_partition_date', start=None, end=None, rolling_window_days=None, full_table=False)`: Reusable partition scope for reads, checks, and writes.

## Load only what is new

- `changed_keys_since(rows, watermark, *, key_fields, updated_at_field=None, inclusive=False)`: Return unique entity keys changed after a watermark.
- `resolve_watermark(*, column, runtime_value=None, stored_value=None, default=None, lookback=None)`: Resolve a watermark from runtime, stored, or default values.
- `watermark_where_clause(watermark, *, inclusive=False)`: Render a SQL predicate for an incremental watermark.
- `Watermark(column, value, lookback=datetime.timedelta(0))`: Resolved incremental-load watermark.

## Shape records before a load

- `api_paginated_source(fetch_page, *, initial_state=None, max_pages=None)`: Yield records from a callback-based paginated API source.
- `csv_batch_source(paths, *, read_csv_kwargs=None)`: Read and concatenate a batch of CSV files.
- `flatten_json_records(record, *, separator='_', prefix='')`: Flatten a nested JSON-like record using joined key names.
- `records_to_dataframe(records)`: Convert records to a pandas DataFrame.
- `PaginationState(page=1, cursor=None, next_url=None)`: State passed to generic pagination callbacks.

## Write tables

- `append_parquet(table_name, data_path, *, table_store=None, ref=None)`: Append a parquet batch through the active table store.
- `deduplicate_arrow_by_unique_key(arrow_table, unique_key, *, method='last', order_by=None)`: Deduplicate rows sharing the same unique-key value within one batch.
- `empty_table(table_name, *, table_store=None)`: Return whether a table appears to contain no rows.
- `ensure_lakehouse_table(table_name, *, schema, partition_spec=None, table_store=None, ref=None)`: Ensure a table exists through the active table-store capability.
- `load_table_schema(table_name, *, table_store=None)`: Load a table schema using common provider methods.
- `merge_batch(table_name, data_path, *, unique_key, table_store=None, ref=None)`: Merge a parquet batch through the active table store.
- `overwrite_table(table_name, data_path, *, table_store=None, ref=None)`: Overwrite a table with a parquet batch.
- `parse_table_name(name, *, default_namespace=None)`: Parse table, namespace.table, or catalog.namespace.table.
- `qualified_table_name(table, *, namespace=None, catalog=None)`: Build a qualified table name.
- `table_exists(table_name, *, table_store=None)`: Return whether a table exists using common provider methods.
- `table_stats(table_name, *, table_store=None)`: Return table stats when the provider supports them.
- `TableName(table, namespace=None, catalog=None)`: Normalized table identifier.

## Write SQL safely

- `apply_where(sql, *predicates)`: Append helper predicates to a SELECT query.
- `limit_sql(sql, *, limit)`: Apply a LIMIT clause when one is not already present.
- `partition_where_clause(scope)`: Render a full WHERE clause for a partition scope.
- `quote_identifier(identifier, *, quote_char='"')`: Quote one SQL identifier part, rejecting empty names and NUL bytes.
- `render_partition_predicate(scope)`: Render a SQL predicate for a partition scope.
- `synthetic_key(*, dialect, fields, namespace=None)`: Render a deterministic SHA-256 synthetic row-key SQL expression.
- `table_ref_sql(*parts, quote_parts=False)`: Render a table reference from catalog/schema/table parts.
- `validate_read_only_sql(sql)`: Validate that SQL is a single read-only statement.
- `where_and(*predicates)`: Join optional predicates into a WHERE clause body.

## Describe columns

- `normalized_schema(fields, *, required=None, metadata=None)`: Build a NormalizedSchema from simple mappings or FieldSpec objects.
- `schema_field_map(schema)`: Return fields keyed by name.
- `schema_from_arrow(schema)`: Infer a NormalizedSchema from a pyarrow schema.
- `schema_from_dataframe(df)`: Infer a NormalizedSchema from a pandas-like DataFrame.

## Compare two sides

- `compare_partitions(source, target)`: Compare two partition key collections.
- `reconcile_aggregates(source, target, *, tolerance=0.0)`: Compare aggregate metrics by name.
- `reconcile_checksums(source_rows, target_rows, *, columns=None)`: Compare checksum sets for two row collections.
- `reconcile_counts(source_count, target_count, *, tolerance=0)`: Compare source and target row counts.
- `reconcile_key_sets(source_keys, target_keys, *, sample_size=20)`: Compare source and target entity-key sets.
- `row_checksum(row, *, columns=None)`: Return a stable checksum for a row mapping.
- `ReconciliationResult(passed, source_value, target_value, metric, metadata=<factory>)`: Result for a source/target reconciliation.

## Describe checks

- `accepted_values_rule(column, values)`: Generate an accepted-values rule descriptor.
- `freshness_rule_from_sla(sla, *, timestamp_column=None)`: Generate a freshness rule, preserving ingestion-time defaults for legacy SLAs.
- `required_field_null_rules(schema)`: Generate null-check rules for required fields.
- `unique_key_rule(unique_key)`: Generate a uniqueness rule for one or more key columns.
- `validate_unique_key_rows(rows, unique_key)`: Validate uniqueness for in-memory row dictionaries.
- `QualityRule(kind, columns, parameters)`: Provider-neutral quality rule descriptor.

## Check against a reference table

- `assert_reference_unique(rows, contract)`: Return duplicate reference keys for a contract.
- `missing_reference_keys(facts, references, *, fact_fields, reference_fields)`: Return fact keys absent from reference rows.
- `reference_coverage_report(facts, references, *, fact_fields, reference_fields, source_system_field=None)`: Summarize how completely facts are covered by reference rows.
- `reference_key(row, fields, *, separator='|')`: Build a composite reference key.
- `reference_required_field_gaps(rows, contract)`: Return rows missing required reference fields.
- `ReferenceContract(name, key_fields, required_fields=<factory>, effective_start_field=None, effective_end_field=None, metadata=<factory>)`: Descriptor for a reference table used by pipeline facts.

## Look up what was valid on a date

- `assert_no_reference_gap(facts, references, *, fact_key, reference_key, fact_time)`: Return facts that lack an effective reference row.
- `effective_join(facts, references, *, fact_key, reference_key, fact_time, prefix='ref_')`: Join facts to reference rows valid at each fact's event time.
- `reference_snapshot(rows, *, as_of, key_field, start_field='valid_from', end_field='valid_to')`: Return effective reference rows keyed by key field.
- `row_effective_at(row, as_of, *, start_field='valid_from', end_field='valid_to')`: Return whether a row is effective at a point in time.

## Ask what was known at a time

- `as_of_query_scope(*, partition_scope=None, bitemporal_scope=None, predicates=())`: Render one predicate body for partition, valid-time, and observed-time scopes.
- `bitemporal_predicate(scope)`: Render a combined bitemporal predicate.
- `observed_at_predicate(value, *, start_column='observed_from', end_column='observed_to')`: Render a system-observation-time predicate.
- `valid_at_predicate(value, *, start_column='valid_from', end_column='valid_to')`: Render an effective-time predicate.
- `BitemporalScope(valid_at=None, observed_at=None, valid_from_column='valid_from', valid_to_column='valid_to', observed_from_column='observed_from', observed_to_column='observed_to')`: Scope records by business validity and system observation time.

## Follow corrections

- `correction_chain(rows, *, original_id, id_field='record_id', corrects_field='corrects_record_id')`: Return a correction chain starting at an original record ID.
- `invalidated_record_filter(rows, *, invalidated_field='invalidated')`: Return rows that are not marked invalidated.
- `latest_records(rows, *, key_fields, order_field, include_invalidated=False, invalidated_field='invalidated')`: Return the latest record for each business key.
- `supersession_key(row, *fields, separator='|')`: Build a stable business key for supersession/correction groups.

## Work with events

- `event_lag_seconds(event, observed_at)`: Return ingestion/observation lag for one event.
- `event_record(*, entity_key, event_type, event_time, source_system=None, event_id=None, actor=None, **metadata)`: Create a normalized event record.
- `event_sequence_gaps(records, *, entity_key_field='entity_key', sequence_field='sequence')`: Find missing or duplicate integer sequence numbers per entity.
- `events_from_rows(rows, *, entity_key_field, event_type_field, event_time_field)`: Build event records from mappings.
- `latest_event_per_key(events)`: Return the latest event for each entity key.
- `state_transition_counts(events)`: Count adjacent event-type transitions per entity.
- `EventRecord(entity_key, event_type, event_time, source_system=None, event_id=None, actor=None, metadata=<factory>)`: Normalized operational event record.

## Check the order of states

- `assert_valid_transition(previous_state, next_state, rule)`: Return whether a transition is allowed.
- `invalid_transitions(events, *, entity_field, state_field, order_field, rule)`: Return adjacent state transitions that violate a rule.
- `terminal_state_filter(rows, *, state_field, terminal_states)`: Return rows in terminal states.
- `StateTransitionRule(allowed, terminal_states=<factory>)`: Allowed state transitions for one state-machine surface.

## Match ids between systems

- `build_crosswalk(rows, *, source_system_field='source_system', source_id_field='source_id', canonical_id_field='canonical_id', confidence_field='confidence')`: Build crosswalk entries from row dictionaries.
- `canonical_groups(entries)`: Group source identifiers by canonical identifier.
- `crosswalk_coverage_report(observed, entries)`: Summarize mapped, unmapped, and colliding source identifiers.
- `crosswalk_lookup(entries)`: Return lookup keyed by `(source_system, source_id)`.
- `detect_crosswalk_collisions(entries)`: Find source IDs that map to multiple canonical IDs.
- `map_source_id(entries, *, source_system, source_id, default=None)`: Map one source identifier to a canonical identifier.
- `unmapped_source_ids(observed, entries)`: Return observed source identifiers missing from a crosswalk.
- `CrosswalkEntry(source_system, source_id, canonical_id, confidence=1.0, metadata=<factory>)`: Mapping from one source-system identifier to one canonical identifier.

## Handle errors

- `classify_exception(exc)`: Classify common lakehouse exception families.
- `collect_errors(items, fn)`: Run an operation across items and collect partial failures.
- `failure_hint(exc, *, operation=None)`: Return suggested actions for a failure.
- `retry_transient(fn, *, attempts=3, delay_seconds=0.25, retry_categories=None)`: Retry a callable for transient exception categories.

## Log, measure and alert

- `alert_on_failure(title, exc, *, severity='critical')`: Send a failure alert through the active alert sink when available.
- `emit_metric(name, value, *, unit=None, payload=None, backend=None)`: Emit a canonical metric and forward it to a legacy backend if present.
- `log_asset_event(logger, event, *, asset_key=None, partition_key=None, level='info', **metadata)`: Log a structured asset event.
- `run_timer(name, *, logger=None, metric_name=None, **metadata)`: Time a pipeline block and emit logs/metrics.

## Record what was read and written

- `emit_input_output_lineage(inputs, outputs, *, asset_keys=None, metadata=None, sink=None)`: Emit lineage edges through the active lineage sink when available.
- `lineage_context(*, sink=None, metadata=None)`: Collect lineage in a block and emit it on success.
- `lineage_summary(edges)`: Summarize lineage edges into upstream/downstream table lists.
- `row_id_columns()`: Return standard phlo lineage metadata column names.
- `LineageCollector(inputs=<factory>, outputs=<factory>)`: Collect input/output table edges for a pipeline block.

## Sum up a run

- `collect_pipeline_evidence(*, name, inputs=None, outputs=None, checks=None, lineage_edges=None, artifacts=None, decisions=None, metadata=None)`: Build an evidence summary for a pipeline action.
- `evidence_passed(summary)`: Return whether all check payloads in an evidence summary passed.
- `render_evidence_table(summary)`: Render evidence summary sections as rows for docs, APIs, or logs.
- `EvidenceSummary(name, generated_at=<factory>, inputs=<factory>, outputs=<factory>, checks=<factory>, lineage_edges=<factory>, artifacts=<factory>, decisions=<factory>, metadata=<factory>)`: Serializable evidence summary for a pipeline or publish action.

## Publish tables

- `create_api_view(name, sql, *, target=None)`: Create or update an API-ready view when the target supports it.
- `governance_publish_readiness(table_name)`: Return whether a table can be published under declared governance rules.
- `publish_eligibility_report(*, checks=None, required_states=(), current_state=None, policy_results=None, reference_reports=None)`: Summarize whether a pipeline output is eligible to publish.
- `publish_many(tables, *, target=None, mode='replace', require_governance=False)`: Publish many tables and collect per-table results.
- `publish_table(table_name, *, target_table=None, target=None, mode='replace', require_governance=False, **options)`: Publish a lakehouse table through a publish target provider.
- `require_governance_ready(table_name)`: Raise if a table has governance warnings that should block publishing.
- `resolve_publish_target(name=None)`: Resolve a publish target provider.

## Mask and check access

- `audit_event(action, *, resource, actor=None, **metadata)`: Build a structured audit event payload.
- `classify_columns(columns)`: Classify likely sensitive columns by name heuristics.
- `mask_columns(columns, *, strategy='redact')`: Return a simple masking policy mapping.
- `policy_check(principal, table_name, action, *, backend=None)`: Check an access policy, denying when no backend can enforce it.

## Write, audit, publish in code

- `abort_candidates(namespace, *, catalog=None)`: Abort a candidate namespace so its snapshots can never be promoted.
- `branch_for_run(asset_key, run_id, *, prefix='phlo')`: Return a deterministic branch name for a pipeline run.
- `candidate_namespace_for_run(logical_run_id, *, prefix='phlo_candidates')`: Return the deterministic candidate namespace for a logical run.
- `ensure_branch(branch, *, from_ref='main', catalog=None)`: Ensure a versioned catalogue branch exists.
- `ensure_candidate(*, table_name, run_id, catalog=None)`: Ensure a run-scoped candidate exists for `table_name` and return it.
- `promote_snapshots(namespace, checks, *, release_id, expected_revision=None, catalog=None, tables=None)`: Promote audited candidate snapshots only when all checks pass.
- `publish_branch(branch, *, target_ref='main', catalog=None, commit_meta=None)`: Merge a staged branch into the target ref, recording `commit_meta` when given.
- `publish_if_checks_pass(branch, checks, *, target_ref='main', catalog=None)`: Publish a branch only when all checks pass.
- `resolve_snapshot_promotion_catalog(name=None)`: Resolve a snapshot-promotion catalogue provider, failing closed.
- `snapshot_write_audit_publish(*, run_id, tables, catalog=None)`: Context manager that opens run-scoped candidates and promotes on success.
- `write_audit_publish(*, asset_key, run_id=None, target_ref='main', catalog=None)`: Context manager that creates a staging branch and publishes on success.
- `StageDiff(source_ref, target_ref, tables_changed=<factory>, metadata=<factory>)`: Compact branch/table stage diff summary.

## Plan a load of past days

- `build_backfill_plan(asset_key, *, start, end, parameters=None)`: Build a daily partition backfill plan.
- `dry_run_backfill(plan)`: Return a serializable dry-run summary.
- `BackfillPlan(asset_key, partitions, parameters=<factory>)`: A lightweight partition backfill plan.

## Look after tables

- `maintenance_policy(**overrides)`: Build a maintenance policy with explicit overrides.
- `maintenance_recommendations(stats, *, policy=None)`: Recommend maintenance actions from table stats.
- `optimize_table(table_name, *, table_store, policy=None)`: Run supported maintenance operations for a table.
- `MaintenancePolicy(snapshot_retention_days=7, snapshot_retain_last=5, orphan_retention_days=3, compact_small_files=True, target_file_size_mb=512, metadata=<factory>)`: Table maintenance policy descriptor.

## Name places in a bucket

- `default_object_store_layout(*, bucket='lake')`: Return phlo's default lakehouse object-store layout.
- `ensure_bucket_layout(layout=None, *, provider=None)`: Ensure the default bucket/prefix layout when a provider exposes setup methods.
- `list_partition_files(root, *, partition_key)`: List local files under a Hive-style partition directory.
- `object_store_url(bucket, *parts, scheme='s3')`: Build an object-store URL.
- `stage_path_for_run(asset_key, *, run_id=None, partition_key=None, layout=None)`: Return a deterministic stage path for a pipeline run.
- `temporary_staging_path(asset_key, *, run_id=None, root='.phlo/tmp')`: Create a local temporary staging directory for a pipeline block.
- `ObjectStoreLayout(bucket='lake', warehouse_prefix='warehouse', stage_prefix='stage', tmp_prefix='tmp', checkpoints_prefix='checkpoints', metadata=<factory>)`: Canonical lakehouse object-store layout.

## List files with their checksums

- `artifact_manifest_to_table_rows(manifest, *, include_manifest_metadata=True)`: Render manifest entries as lakehouse-ready row dictionaries.
- `file_checksum(path, *, algorithm='sha256')`: Return a checksum for a local file.
- `manifest_from_paths(name, paths, *, checksum=True)`: Build an artifact manifest from local paths.
- `manifest_summary(manifest)`: Return a compact serializable manifest summary.
- `verify_manifest_checksums(manifest)`: Verify local artifact checksums when checksums are present.
- `ArtifactEntry(uri, checksum=None, size_bytes=None, media_type=None, metadata=<factory>)`: Manifest entry for a file or object-store artifact.
- `ArtifactManifest(name, artifacts, metadata=<factory>)`: Collection of artifact entries for a pipeline output or source extract.

## Turn addresses into connections

- `as_dbt_profile(connection, *, target_name='dev')`: Build a minimal dbt profile target mapping.
- `as_sling_connection(connection)`: Convert a connection object or mapping to Sling connection config.
- `as_sqlalchemy_url(connection)`: Return a SQLAlchemy URL from a connection config.
- `connection_from_url(url, *, name='connection', kind=None)`: Parse a database URL into a normalized connection config.
- `redact_connection_config(config)`: Redact secrets in a connection config.
- `redacted_url(url, *, replacement='<redacted>')`: Return a URL with the password component redacted.
- `resolve_database(name=None, *, capability_type='query_engine', env_prefix=None)`: Resolve a database-like connection from capability metadata or env vars.
- `ConnectionConfig(name, kind, config=<factory>)`: Normalized connection configuration for pipeline helpers.

## Test without a stack

- `assert_materialize_result(result, *, status=None)`: Assert a MaterializeResult-like object has expected status.
- `FakeRuntimeContext(run_id='test-run', partition_key=None, tags=<factory>, resources_value=<factory>, logger_value=None)`: Minimal RuntimeContext-compatible object for unit tests.
