# Troubleshoot phlo errors

Start with what went wrong first: later errors are often caused by it.

To see the error of the last run that failed, with the cause:

```bash
uv run phlo why last-failed
```

Many messages say what to do. For those that carry a code such as `PHLO-005`, find the code below.

## When a message has no code

| The message has | What it means |
| --- | --- |
| `PanderaContractValidationError` | Rows break the table's schema. The message names the column, the rule and some values. Correct the data, or [change the schema](evolve-a-schema.md). |
| `DomainQualityValidationError` | A check of your own in `quality_checks` refused the rows. |
| `DltStagingError` | The load could not read its source. Look at the address, the password and what the source answers. |
| `Cron ... is not valid` | A `cron` has a wrong field. It has five: minute, hour, day, month, weekday. |

## All the codes

| Code | What it means | Name in Python |
| --- | --- | --- |
| [PHLO-001](#phlo-001) | Dagster could not discover an asset. | `ASSET_NOT_DISCOVERED` |
| [PHLO-005](#phlo-005) | A setting, or an argument of a decorator, is missing or wrong. | `MISSING_SCHEMA` |
| [PHLO-006](#phlo-006) | An ingestion run failed. | `INGESTION_FAILED` |
| [PHLO-007](#phlo-007) | A table could not be found or changed. | `TABLE_NOT_FOUND` |
| [PHLO-008](#phlo-008) | Infrastructure is unavailable or a capability could not be set up. | `INFRASTRUCTURE_ERROR` |

The names are members of `PhloErrorCode` in `phlo.exceptions`.

## PHLO-001

**Symptom:** Dagster does not load an expected asset.

1. Import the pipeline module directly and fix the first import exception.
2. Run `phlo packages list` and confirm that the package that loads or builds the asset is installed.
3. Check the pipeline path and decorator arguments.
4. Run `phlo doctor` and reload the Dagster code location.

Verify that the asset appears in the Dagster asset graph.

## PHLO-005

**Symptom:** phlo refuses a setting or an argument. The message says which one, and what to write. For a load:

1. Add `validation_schema` or `table_schema` where required.
2. Confirm that `unique_key` names a field in the validation schema.
3. Check merge, partition, and table options against the [Python API reference](../reference/python-api.md).

Verify that the pipeline module imports and appears in the asset graph.

## PHLO-006

**Symptom:** An ingestion run fails after it starts.

1. Inspect the underlying cause and the log of the tool that loads the data.
2. Test source connectivity and credentials from the same execution environment.
3. Check source rate limits, response shape, and the failed partition boundary.
4. Check destination availability, capacity, and write permissions.

Retry only the failed partition, then confirm the run and catalogue snapshot.

## PHLO-007

**Symptom:** phlo cannot find a table, or cannot write to it.

1. Run `phlo tables list` and confirm the namespace and table name.
2. Check the active Nessie reference.
3. Confirm that the upstream asset wrote the expected partition.

Verify the table with `phlo tables inspect <schema.table>` before retrying the operation.

## PHLO-008

**Symptom:** A service is unavailable or phlo cannot initialise a required capability.

1. Run `phlo services status` and `phlo doctor`.
2. Check that the package for the capability is installed and configured.
3. Inspect the affected service's endpoint, port, credentials, health check, and container log.
4. Correct the first failed dependency before restarting the affected service.

Verify that doctor reports no failure for the capability or service.
