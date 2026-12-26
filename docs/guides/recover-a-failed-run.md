# Recover a failed run

Find out why a run failed, fix the cause, and run the same work again. Running it again is safe for most assets, because phlo merges rows on their key.

## 1. Find the cause

```bash
uv run phlo why last-failed
```

```text
dlt_events has failed since 2026-12-22 12:22 (1 attempt in the last run, 1 run).

  Cause     PanderaContractValidationError: Pandera contract validation failed: 2 of 3 rows failed
  Effect    dlt_events: no table commit was recorded in this run

  Next      phlo logs --run b38799ab       the full run
            phlo materialize dlt_events    try again
```

**Effect** tells you whether the run changed a table before it stopped. [Monitor and debug](monitor-and-debug.md) explains how to read the full run.

## 2. Check that it is safe to run again

| The asset writes with | Run it again? |
| --- | --- |
| `merge` (the default) | Yes. Rows that already arrived are matched on their key and not duplicated. |
| `append` | Only when **Effect** says no table commit was recorded. Otherwise the same rows are written twice. |
| `history` or a dbt model | Yes. |
| An export | Yes. The previous set stays current until the new one is complete. |

See [Control how rows are written](control-how-rows-are-written.md) for how each one treats a repeated load.

## 3. Run it again

Run the asset for the partition that failed. If you changed the code, the run uses the new version:

```bash
uv run phlo materialize dlt_events --partition 2025-01-15
```

To run the assets that depend on it too, add `+` after the name:

```bash
uv run phlo materialize --select "dlt_events+" --partition 2025-01-15
```

A day that failed stays on **Home** in Observatory until that same day has loaded. If the table loads another day meanwhile, the problem says which days are **Still missing**.

If one cause stopped many tables, you do not have to name them. In Observatory, open **Runs**, choose the cause, then **Try one first**. If it loads, run the rest with one button.

To repeat many days, use a backfill. `--resume` skips the days that already succeeded:

```bash
uv run phlo backfill dlt_events --start-date 2025-01-01 --end-date 2025-01-31
uv run phlo backfill --resume
```

You can also open the run in Dagster at `http://localhost:10006` and select **Re-execute** to repeat only the steps that failed.

## Stop a run that is still going

Open the run in Observatory and choose **Cancel the run**, or open it in Dagster and select **Terminate**. What is loading at that moment may finish first. A run that you stopped has **Run it again** on its page. If a container was killed under a run, you do not need to do anything: phlo notices that its process is gone and marks the run as failed.

## Undo what a run wrote

If a run finished but wrote the wrong data, fix the cause and run the partition again: a merge replaces the wrong values. If rows must go that the source no longer sends, restore the catalog or the whole lakehouse from [a backup](back-up-and-restore.md).

To stop bad data from reaching readers in the first place, publish through [write-audit-publish](../concepts/write-audit-publish.md): each run writes to its own branch, and readers see it only after its checks pass.

## Retry from a script

The phlo API retries and cancels runs, for an incident tool or a coding agent. A call without `"dry_run": false` only checks the request:

```bash
curl -X POST "http://localhost:4000/api/v1/runs/<run-id>/retry?env=sandbox" \
  -H "content-type: application/json" \
  -d '{
    "idempotency_key": "incident-42",
    "expected_status": "FAILURE",
    "reason": "vendor API is back",
    "dry_run": false,
    "confirmed": true
  }'
```

`expected_status` protects you from acting on a run that has moved on, and a repeated `idempotency_key` returns the first answer instead of starting a second run. The retry continues from the steps that failed. A run that was cancelled can run again too, with `"expected_status": "CANCELED"`, and does all of its steps. Use `/cancel` in the same way to stop a run. `<run-id>` is the full id, which `GET /api/v1/runs?env=sandbox` lists, and `env` is an environment from `phlo.yaml`: `sandbox` in a new project.

## Related

- [Monitor and debug](monitor-and-debug.md)
- [Troubleshoot errors](troubleshoot-errors.md) for each `PHLO-` code
- [When the data goes wrong](../learn/when-the-data-goes-wrong.md) for five failures and how each was found
