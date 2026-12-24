# ADR 0156: Settings can be split over several files

## Status

Accepted (2026-12-24).

- Decision owner: Phlo project maintainers
- Applies to `phlo.yaml`, `phlo.toml`, `contracts/` and `access/`.

## Context

Everything about a project went into two files. `phlo.yaml` held its settings and the rules about who sees which data, and `phlo.toml` held the settings of its SQL models and a contract for each one. Contracts and access rules grow with every table, so both files kept growing. New projects had a `contracts/` folder that Phlo did not read contracts from.

Roles and their rules were in `.phlo/authorization/`, next to generated files that git ignores. A change to who may do what was therefore not part of the project's history.

## Decision

1. **Both files can include others, by one set of rules.** `include` is a list of files or patterns at the top of the main file. Every file has the same keys as the main one, and together they are one document. A single file keeps working.
2. **A setting is in one file only.** The same setting in two files is an error that names both. An order in which one file wins would let a second file weaken a contract without anyone seeing it.
3. **What grows with every table or person has a folder that is always read.** Those are `contracts/` for contracts, and `access/` for roles (`roles.yaml`), what they may do (`policies.yaml`) and who sees which data (`tables/`). Lists of `access_policies` from several files are joined, because each entry is a rule of its own. Other settings are short, so `include` is enough for them.
4. **An entry that finds no file is an error, and so is a path outside the project,** also when a link leads there. Only the main file can include.
5. **A command changes a setting in the file that has it.** One module reads and writes all of them, `phlo.config.project_file`. It keeps comments, compares the result with what was asked, and refuses when a file was edited since it was read.
6. **The transform engine follows the same rules for `phlo.toml` by itself**, so its own commands need no help from Phlo.

## Consequences

- Reports of a settings change list the files that change, where they had one before and after.
- `phlo services upgrade` moves roles and rules from `.phlo/authorization/` to `access/`. The old place is not read.
- `access/` and the contracts are in git, so a review can cover them.
- A model change from Observatory cannot write a file that `phlo.yaml` includes, also when the file is in a model folder.

## Alternatives considered

- **Later files win over earlier ones.** Rejected: which value counts would depend on file names.
- **A folder such as `phlo.d/` that is always read.** Rejected: it adds a place to look in every project, while `include` says in the main file what else there is.
- **Merge every list.** Rejected: for most lists, such as the services that are on, two halves in two files are a mistake.

## Related

- [ADR 0173](0173-shared-project-files-and-typed-settings.md) says which project files are shared and which are private. This changes one part of it: roles and their rules are no longer in `.phlo/`.
