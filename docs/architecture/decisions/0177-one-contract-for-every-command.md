# ADR 0177: Every command follows one contract, for people and for programs

## Status

Accepted (back-filled 2026-12-24).

- Original decision: September and December 2026
- Evidence: [#919](https://github.com/phlohouse/phlo/pull/919) (2026-09-07); [#1633](https://github.com/phlohouse/phlo/pull/1633), [#1634](https://github.com/phlohouse/phlo/pull/1634) and [#1635](https://github.com/phlohouse/phlo/pull/1635) (2026-12-19)
- Decision owner: Phlo project maintainers

## Context

Commands of different packages used different words for the same thing. Some had `--json`, some `--format json` and 113 had neither. Errors went to different places, so a script could not rely on them.

## Decision

1. **One word for one thing.** `list` shows many and `inspect` shows one, in every group.
2. **Every command takes `--json`.** The answer always has `data`, `warnings` and `errors`, and is all that goes to standard output.
3. **An error is one line on standard error**, with a status other than zero.
4. **A command that destroys something asks first.** `--yes` answers for a script.
5. **Commands that keep running refuse `--json`**, such as `phlo dev` and `phlo monitor`, because they have no single answer.
6. **An old name is removed and not kept as an alias.**

## Consequences

- An agent or a script can call any command in the same way.
- A package that adds a command has to follow the contract. A test goes through the whole tree of commands.
- Scripts that used an old name stopped working in December 2026.

## Alternatives considered

- **Aliases for the old names.** Not kept, in line with [ADR 0100](0100-stability-deprecation-and-upgrade-paths.md) for the time before 1.0.

## Related

- [CLI reference](../../reference/cli.md) and [ADR 0052](0052-domain-vocabulary.md)
