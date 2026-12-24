# ADR 0164: Write-audit-publish is a policy of the project, and off by default

## Status

Accepted (back-filled 2026-12-24).

- Original decision: November 2025 (branches), March 2026 (one branch for each run), August 2026 (policy of the project)
- Evidence: [`502d02a7`](https://github.com/phlohouse/phlo/commit/502d02a7c9159a55e59666a83bf72c2ea089bca2) and [`47f18c8c`](https://github.com/phlohouse/phlo/commit/47f18c8cde19ea516eef0a1b235ec65c67b86840) (2025-11-26); [#266](https://github.com/phlohouse/phlo/pull/266) (2026-03-03); [#599](https://github.com/phlohouse/phlo/pull/599) and [#603](https://github.com/phlohouse/phlo/pull/603) (2026-07-18); [#673](https://github.com/phlohouse/phlo/pull/673) (2026-08-05); [#782](https://github.com/phlohouse/phlo/pull/782) (2026-08-25); [#903](https://github.com/phlohouse/phlo/pull/903) (2026-09-06)
- Decision owner: Phlo project maintainers

## Context

Without a holding area, people see new rows before the checks have run. Nessie can hold tables on a branch ([ADR 0160](0160-iceberg-nessie-and-trino-for-the-lake.md)), and the first workflow, in November 2025, used one shared `dev` branch that was merged into `main`.

A shared branch mixes the work of several runs. #266 gave every run its own branch, with sensors that made it, watched the checks and merged it. #599 found that the branch must exist before the run starts, and that an answer lost on the way must not start the run twice or delete a branch in use.

## Decision

1. **A run writes to a branch of its own.** Phlo creates the branch, starts the run on it, waits for the checks and then merges it.
2. **`wap.enabled` in `phlo.yaml` turns it on for the whole project.** It is a policy and not a choice for each run, so nobody can go around it by leaving out an option. #673 replaced the `--wap` option that #599 had added.
3. **It is off by default.** No pull request records why. A new project therefore writes straight to its tables.
4. **The branch comes first.** Phlo makes it before the launch, and asks the orchestrator what happened when an answer is lost.
5. **A blocking check stops the merge, a warning does not** (#782).
6. **The catalogue decides how work is held back.** `strategy: branch` uses Nessie branches. `strategy: snapshot` uses Iceberg snapshots and a pointer, for catalogues without branches (#903).

## Why this makes sense (written afterwards)

No reason was written down at the time. The ones below were worked out on 2026-12-24, from the code, the first commits and a comparison with the alternatives. They explain why the choice makes sense, and are not a record of what was thought then.

For leaving it off by default (decision 3):

- **Data appears later.** Phlo publishes in the background, which can take up to a minute. Someone who tries a first load expects to see the rows at once.
- **A failed check needs a person.** The rows wait on a branch until someone looks at them. That is right when others depend on the tables, and only a burden in a project that one person uses.
- **Dagster's own Materialize button stops working.** A run started there has no branch, so it is refused. Someone who does not know the policy sees a refusal without understanding it.
- **Not every stack can do it.** It needs a catalogue with branches, or one that can promote snapshots. The stacks `puddle` and `pond` have neither, so the same project would behave differently on each stack.
- **It is easy to turn on later**, with one setting and no change to the workflows.

What speaks against it: a new project is not protected from bad rows that only a check on the finished table finds, and its owner may not know that the protection exists. A project with readers should turn it on.

## Consequences

- With the policy on, readers see either the old tables or the checked new ones.
- A run that fails its checks leaves a branch that someone has to look at and discard.
- Later ADRs build on this one: approval by a person ([ADR 0093](0093-approval-before-publish.md)), Airflow ([ADR 0124](0124-write-audit-publish-on-airflow.md)), evidence ([ADR 0125](0125-wap-evidence-follows-the-run.md)) and a target that moved ([ADR 0128](0128-rebase-wap-runs-onto-a-moved-target.md)).
- `phlo init` offers the policy when the project's catalogue declares branches, whichever package provides it, and leaves it off unless the person says yes. `phlo services add` and `phlo doctor` mention it in a project that gains such a catalogue later (December 2026).

## Alternatives considered

- **One shared development branch.** The first version, replaced in #266.
- **An option on each launch.** The version of #599, replaced in #673.

## Related

- [Write-audit-publish: how it works inside](../write-audit-publish.md)
