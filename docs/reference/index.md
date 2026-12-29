# Reference

Look things up here: a setting, a command, an option, a rule. These pages do not teach, and you do not read them in order. To learn phlo, take [the course](../learn/index.md). To get one job done, use a [how-to guide](../guides/index.md).

## Look something up

| I want to know | Page |
| --- | --- |
| What a command does, and its options | [Commands](cli.md) |
| What I can write in `phlo.yaml` | [Configuration](configuration.md) |
| What an environment variable does | [All settings](settings.md) |
| What a file in my project is for, and what `phlo init` can start from | [Project files and templates](project-layout.md) |
| Which package to install for a job | [Packages](packages.md) |
| What a page of Observatory is for | [Pages of Observatory](observatory-pages.md) |
| Which port a service uses | [Services and ports](service-topology.md) |

## Write pipelines

| I want to know | Page |
| --- | --- |
| The options of a load, model, check or export in Python | [Python API](python-api.md) |
| What I can write in a SQL model, and how to choose models | [SQL models](sql-models.md) |
| Which small functions phlo has for my Python code | [Helper functions](helpers.md) |
| How rows are kept, matched to the table, hidden or deleted | [Load options in detail](load-options.md) |
| Which checks there are | [Quality checks](quality-checks.md) |
| When a checked run goes live, and why it is held | [Write, audit, publish: the rules](write-audit-publish.md) |
| How to go on with a history table that I already have | [Adopt an existing history table](adopt-history-table.md) |

## Decide who may do what

| I want to know | Page |
| --- | --- |
| How people and programs sign in, and what each may do | [Sign-in and permissions](auth-and-access.md) |
| How to hide columns or rows from some people | [Limit who sees what](access-policies.md) |
| What each security option changes | [How the security options work](security-details.md) |

## Run the servers

| I want to know | Page |
| --- | --- |
| How to stop a query that is too big, and see who asked what | [Trino limits and query log](trino-settings.md) |
| How to change a file that phlo generates | [Change generated files](change-generated-files.md) |
| What a backup holds, and how a restore works | [Backup and restore](backup-and-restore.md) |
| What each step of an upgrade does | [What an upgrade does](upgrade-details.md) |
| Where a puddle or a pond keeps its tables | [DuckLake details](ducklake-details.md) |
| How to run more than one copy of the API | [Run several copies of the API](api-workers.md) |
| How to move tested code from staging to production | [Put tested code live from staging](staging-promotions.md) |

## Build on phlo

| I want to know | Page |
| --- | --- |
| What a plugin can add, and how phlo finds it | [Plugin API](plugin-api.md) |
| How to run my code when a load or check finishes | [Run code when something happens](hooks-and-events.md) |
| Every address of the API | [HTTP API](http-api.md) |

## What you can rely on

| I want to know | Page |
| --- | --- |
| Which packages are supported | [Package support](package-support.md) |
| What stays the same between releases | [Stability and upgrade policy](stability-policy.md) |
| How much data is tested every night | [Tested size](scale-envelope.md) |
| What happens to data when a service dies | [Crash recovery](crash-recovery.md) |
| What must pass before a release, and the proof | [Support matrix](support-matrix.md), [Release qualification](release-qualification.md) |

Words that you do not know are in the [glossary](../concepts/glossary.md).
