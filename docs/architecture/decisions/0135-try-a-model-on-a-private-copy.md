# ADR 0135: A model change is tried on a private copy that each store makes its own way

## Status

Accepted (2026-12-22).

- Decision owner: Phlo project maintainers
- Applies to `phlo try`, `phlo.tries`, `phlo.capabilities.lake_copies`, `phlo.capabilities.refs`, the `LakeCopyStore`, `RelationColumnsEngine` and `PrivateRunOrchestrator` capabilities, and the packages that implement them.

## Context

Changing a model that others read was a leap. phlo could run it on another environment, which needs write-audit-publish and a second code location, and `phlo branch diff` names the tables that differ but not the rows. Nobody could see what an edit does to the numbers before it did it.

A write-audit-publish run already builds on a branch, but it exists to be published: it takes part in promotion, approval, alerts and the live tables' run history. It also needs a catalog with branches, which DuckLake does not have.

## Decision

1. **Two copies, one run, one comparison.** A try copies the live tables twice. It builds the model and everything downstream on one copy and never writes the other, which stays what "before" means however long the try is kept. Nothing is ever published from a try.
2. **Core names no store, engine or orchestrator.** `phlo.tries` resolves what is selected and asks what it can do:
   - a table store that implements `LakeCopyStore` copies itself; a store that writes on refs is copied by branching its `VersionedCatalog`;
   - the query engine makes a query catalog per copy (`RefQueryCatalogManager`, which write-audit-publish already used), lists columns (`RelationColumnsEngine`), and rebinds views if it stores catalog names in them (`PublishedViewRebinder`);
   - the orchestrator runs assets on a ref without recording them (`PrivateRunOrchestrator`);
   - an asset takes part only when it carries the tag `phlo/private_run: supported`, a promise that it reads and writes nothing but its run's ref.

   A missing capability is refused before anything runs. There is no fallback, because the only thing to fall back to is the live tables.
3. **Refs say what they are.** `phlo.capabilities.refs` is the one place that knows the `pipeline-run-` and `try-` prefixes. Packages that compared the prefix themselves now ask it. A try's ref carries its creation time, so any store can expire copies without keeping a record of its own.
4. **Hooks opt in.** During a private run the hook bus calls only hooks registered with `private_runs=True`, meaning they record what happened and do nothing else. A new hook is therefore left out of tries until its author says otherwise.
5. **A run on another ref gets its own dbt profile.** The project's `profiles.yml` is shared by every dbt process. A branch run that wrote its catalog there could redirect a live build starting at the same moment. This also applies to write-audit-publish runs.
6. **DuckLake copies its catalogue, not its data.** A copy is a SQLite backup, or a Postgres schema filled in one repeatable-read transaction. It costs the size of the catalogue. While a copy exists, clean-up of the live tables keeps every data file, because the live catalogue cannot tell which ones a copy still reads. Dropping the copy hands its own files to the normal clean-up.

## Consequences

- A store, engine, orchestrator or transform package joins by implementing its capability. DBOS and phlo-transform joined that way, with no change to the commands; Airflow can follow.
- Nessie projects pay for two short-lived branches per try, DuckLake projects for two copies of the catalogue.
- Clean-up frees less while a try is open. Copies expire after 7 days, when the next try starts.
- The comparison runs on the project's query engine with plain SQL, so its cost grows with the size of the tables compared.
- A model that hard-codes the live catalog cannot be tried until it stops doing so.

## Alternatives considered

- **Reuse a write-audit-publish run and never publish it.** Rejected: every part of that path would need to know that this one does not count, and DuckLake would have been left out.
- **Build into a schema with another name.** Rejected: every reference in every downstream model would have to be rewritten, and incremental models would start empty.
- **Compare with the live tables themselves.** Rejected: a scheduled run during or after the try would show up as the edit's doing.
- **Copy the data.** Rejected: a try has to be cheap enough to run on every edit.
