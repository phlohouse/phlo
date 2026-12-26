# ADR 0147: A change to a model is kept apart until it goes live

## Status

Accepted (2026-12-23).

- Decision owner: Phlo project maintainers
- Applies to `phlo.changes`, `phlo change`, `phlo try run --change`, the `changes` block in `phlo.yaml`, `/api/v1/changes`, the change tools of phlo-mcp, `ModelPromotion`, and Observatory's Models and Changes pages.
- Replaces the editor that phlo-transform added to Observatory, and point 4 of [ADR 0122](0122-phlo-api-follows-installed-providers.md).

## Context

Observatory had two ways to write a model. phlo-transform brought an editor of its own, for its own models only. A notebook cell could be written straight into the dbt folder, live from the next run, without a look at what it would do. Neither showed the effect on the tables, and neither could be undone.

`phlo try` ([ADR 0135](0135-try-a-model-on-a-private-copy.md)) already builds a changed model on a private copy. It reads the project's folder, though, so the edit was live code while someone tried it.

## Decision

1. **A change is text beside the project, not in it.** It holds, for each file, what it said when the author started and what it should say. It is in `.phlo/state/changes`. Schedules never read it.
2. **A try of a change runs on a copy of the project** with the change's files in it. The live tables and the live files stay as they are.
3. **The helper on the host puts it live** ([ADR 0146](0146-a-helper-on-the-host.md)), with `phlo change live`. The API's container cannot write a model file. What went live is recorded in `.phlo/changes`, which that container can read and not write.
4. **The host decides what may be written.** Only SQL files, and the YAML and Markdown files beside them, in the folders where the project's transformation provider keeps its models. A path that leaves them, or goes through a link, is refused. So is a file that changed since the author started.
5. **The project has to load with the change in it.** That is checked on the copy, before the first file is written.
6. **Undo writes back the kept text.** It refuses when a file changed again since.
7. **An approval holds for exactly one text.** It names a digest of the files. Another edit needs another look. `changes: {review: required}` makes the approval a condition, checked on the host. It is off by default.
8. **A query becomes a model through the same path.** A transformation provider renders the files (`ModelPromotion.plan`), and they become a change like any other. phlo-dbt and phlo-transform both provide it.

## Consequences

- One way to change a model for every transformation provider, from the page, the terminal, the API and MCP.
- The API no longer mounts a folder of models. `PHLO_NOTEBOOK_MODELS_DIR`, `.phlo/editors` and `/api/v1/notebooks/promote` are gone.
- Someone who may put a change live can run any SQL that the project's models may run. That needs `asset.manage`. A try runs that SQL too, before anyone has read it, so it needs `asset.execute`.
- When a model that is put live fails to build, its file stays written, as it would after an edit by hand. The page offers the undo.
- Undoing a new model leaves its table. Phlo does not delete a table as a side effect.

## Alternatives considered

- **Write to a git branch and open a pull request.** Rejected as the only way: many projects have no remote, and a newcomer has no git. `changes: {commit: true}` commits what goes live, and teams that review in git can keep doing so.
- **Let the API write the model files.** Rejected: a fault in the API could then change the code that the pipelines run.
- **Keep an editor for each provider.** Rejected: each would need its own diff, try, review and undo.
