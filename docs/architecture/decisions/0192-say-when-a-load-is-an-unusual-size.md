# ADR 0192: Say when a load is an unusual size

## Status

Accepted (2026-12-25)

- Decision owner: Phlo project maintainers
- Applies to `phlo.load_sizes`, `alerts` in `phlo.yaml`, and Home and the table pages in Observatory.
- Builds on [ADR 0104](0104-alerts-from-one-setting.md).

## Context

A source can send far too few rows while every run and check passes. Home marked such a load, but nobody heard about it unless they looked. It compared a load with the others of the last week, so it called the first quiet Sunday strange. That is fine for a mark, and too often for a message.

`row_count_change` on `@phlo.observe` needs a person who knows the limits and writes them down for each table. It stays as it is, for tables where a jump should stop the run.

## Decision

1. **Phlo learns what is usual, for every table, with no setting for each.** `load_unusual` is an event of `alerts:` like the others: sent by default once alerts are on, and never stopping a run.
2. **One answer for alerts and pages.** The size of a load is judged once, when it loads, and kept with it in `.phlo/state/load-sizes/`. Home, the table pages and alerts read the same line.
3. **The usual size is a range of earlier loads.** Phlo takes the loads of the last 100 days, without the smallest and the largest. Where there are five loads of the same weekday and hour it compares only those, else those of the same hour, else all. An hour earlier or later is the same hour, because a schedule can run late. A load is unusual at less than half of the lowest or more than one and a half times the highest. Small counts get more room, because they vary by chance.
4. **It says nothing for two weeks**, so that weekends are known. A partition belongs to its own day, so loading a month of old days teaches it at once.
5. **What is unusual does not become normal by itself.** Something that happened three times in the last 100 days is no surprise, such as a peak at each month end. Five unusual loads in a row over four days are a new normal, and Phlo learns again.
6. **One message for several unusual loads in a row.** Reloading an old day sends none.
7. **A table whose tool does not say how many rows it wrote is counted.** Phlo does that only when alerts ask for it, because it costs a query for each load. Views are not counted.
8. **A failure here never fails a load.** It is logged, and the load goes on.

## Consequences

- It works the same on Dagster, DBOS and Airflow, because they share the code that reports a load and the code that collects alerts.
- A table that varies wildly still gives a message now and then. `ignore_unusual_loads` leaves it out.
- A table that loads less than five times in 100 days takes five loads to learn.
- After a new normal, Phlo says nothing about that table for two weeks.

## Alternatives considered

- **A forecasting model**, as Snowflake uses. Rejected: a large dependency, and nobody can say why it called a load strange. "Usually 900 to 1,100" explains itself.
- **Mean and standard deviation.** Rejected: one very large first load widens them for months, and most tables are not evenly spread.
- **Read the run journal each time.** Rejected: it keeps two weeks, which is too short for weekdays.
- **Count every table after every load.** Rejected: hundreds of extra queries for people who asked for no alerts.
