# ADR 0207: Many days are one load, and its runs say so in their tags

## Status

Accepted (2026-12-27).

- Decision owner: phlo project maintainers
- Applies to `phlo.orchestrators`, phlo-dbos, phlo-dagster, phlo-airflow, phlo-api and Observatory.

## Context

Loading two years of days starts hundreds of runs. Observatory listed each of them. Somebody who asked what was running got 410 lines that said the same, and none said how far the load was or when it would end.

The three orchestrators keep this differently. DBOS has one launch with many runs. On Dagster and Airflow a command starts a run for each day, one after the other, and it alone knows the days to come.

## Decision

1. **Each run carries the load's identity.** The tags `phlo/backfill` and those that start with it hold the load's ID, how many days it has, its first and last day, and when it was asked for. `phlo.orchestrators.backfills` writes and reads them, and each orchestrator adds them to its runs.
2. **phlo-api puts the runs together.** A load is one entry in the list of runs, in the counts and in what is running now. It is worked out from the runs each time and is stored nowhere.
3. **A day counts as its latest run went.** A day that failed and then loaded has loaded. Trying a day again keeps the tags, so the load is whole again after that.
4. **A load is stopped as one.** phlo-api cancels the runs that wait first, so that none of them starts, and then those that run. Where a command starts the days one by one, phlo-api leaves a note in `.phlo/state/backfills`, and the command, which looks there twice a second, ends as with Ctrl-C. It leaves the same note when it ends by itself, so days it did not start count as not loaded.
5. **A resumed load is the same load.** `phlo backfill --resume` gives its runs the tags of the load it goes on with.

## Consequences

- Another orchestrator gets all of this when it adds the tags to its runs.
- Runs from before this change have no tags on Dagster and Airflow and stay single lines. On DBOS the launch itself tells them.
- How long is left comes from the pace of the last 30 days that ended. It is not shown before three have ended.

## Alternatives considered

- **Group runs of the same table that were asked for together.** Rejected: two loads at the same time would become one, and runs that Dagster starts one by one were asked for hours apart.
- **Keep a table of loads in phlo-api.** Rejected: it would have to follow what the orchestrator already knows, and a load that was started from the command line would be missing. The note in `.phlo/state` holds only when a load was stopped and when it went on.
