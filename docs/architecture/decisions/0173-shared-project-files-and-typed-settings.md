# ADR 0173: Shared project files are apart from private ones, and every setting has a type and an owner

## Status

Accepted (back-filled 2026-12-24). Extends [ADR 0045](0045-package-settings-and-cli-extraction.md).

- Original decision: September and October 2026
- Evidence: [#923](https://github.com/phlohouse/phlo/pull/923) (2026-09-09); issue [#1012](https://github.com/phlohouse/phlo/issues/1012); [#1094](https://github.com/phlohouse/phlo/pull/1094) and [#1103](https://github.com/phlohouse/phlo/pull/1103) (2026-10-10)
- Decision owner: Phlo project maintainers

## Context

`.phlo/` holds what Phlo generates, such as the Compose file. It also held passwords and one person's changes, so a team could not simply put the folder in Git.

Settings had a similar problem. Code all over the packages read `PHLO_*` variables by itself. There was no full list of them. The count for issue #1012 came to 103 different names in 77 files.

## Decision

1. **`.phlo/` is shared, except for two folders.** `.phlo/overrides/` is for one person's changes and `.phlo/secrets/` for passwords. Git ignores both, and also logs, data and other things made while running.
2. **Git sees only files on a list.** A new kind of generated file stays private until someone adds it.
3. **Layers apply in a fixed order**: shared, operating system, computer, person.
4. **Every setting is a field of a typed model** in the package that uses it. Its description is what the settings reference shows.
5. **A test fails if code reads a `PHLO_*` variable by itself.**

## Consequences

- A colleague who clones a project gets the same stack, and makes their own passwords.
- `phlo services migrate` moves an older project to this layout.
- A new setting needs a field and a description before the code can use it.

## Alternatives considered

- None are recorded.

## Related

- [Project layout](../../reference/project-layout.md), [Settings](../../reference/settings.md) and [process settings](../../contributing/process-settings.md)
- [ADR 0150](0150-settings-describe-themselves.md)
