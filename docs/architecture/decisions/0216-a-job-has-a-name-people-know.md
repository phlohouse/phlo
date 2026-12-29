# ADR 0216: A job has a name that people know

## Status

Accepted (2026-12-28).

- Decision owner: phlo project maintainers
- Applies to `phlo.orchestrators.job_names`, `descriptions/jobs/`, `phlo.descriptions`, `GET /api/v1/jobs`, `POST /api/v1/jobs/{job_id}/description`, Ask phlo, `phlo monitor`, and every page of Observatory that shows a job.
- Follows [ADR 0215](0215-a-limit-is-set-where-it-shows.md), which keeps what a page can change in `descriptions/`.

## Context

An orchestrator names the jobs that phlo makes: `materialize`, `schedule_0_6_*_*_*`, `phlo_group_shop_3f2a`. Observatory turned some of these into "Every day at 06:00", which says when a job runs and not what it builds. Two jobs with the same schedule looked the same. Nobody could change a name, and Ask phlo could not say whether that was possible.

## Decision

1. **A job has an id and a name.** The id is the orchestrator's. It stays in addresses, runs and commands. The name is for people.
2. **Without a name of its own, a job goes by what it builds and when,** such as "orders and payments, every day at 06:00". The words are made in one place, and each orchestrator says which tables and which times go in. The job that builds whatever it is asked for is "Selected tables".
3. **`descriptions/jobs/<job>.yml` may say `name` and `description`,** for the job whose id is in `job`. It wins over phlo's own words and over a job in the project's code. Observatory writes it as a change, with the same review and undo as the words about a table.
4. **It is read when it is asked for.** A new name shows at once and in past runs too, without a build or a restart.
5. **A job in the project's own code keeps its name.** On Dagster, the tag `phlo/name` gives it another one.
6. **Ask phlo reads the jobs and phlo's settings,** next to the actions and commands that it already knew. So it can say yes or no to "can phlo do this", and offer the change in the same answer.

## Consequences

- The same name shows in Observatory, the API, Ask phlo and `phlo monitor`. The pages of Dagster and Airflow keep showing their ids.
- A schedule's id comes from its times. When someone changes the times in the code, that is another job, and it needs its name again. The same goes for a move to another orchestrator.
- A name need not be unique. Observatory shows the id when someone points at a name.

## Alternatives considered

- **Change the ids.** Rejected: runs, addresses, incidents and scripts refer to them, and Dagster allows only some signs in them.
- **A `name` argument on the decorators.** Rejected: one schedule builds many tables, so several decorators would have to agree on it, and a page could not change it.
- **Keep the names in the API's database.** Rejected: they would be missing from Git, from a review and from a copy of the project.
