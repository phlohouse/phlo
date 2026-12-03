# ADR 0073: Versioned phlo.yaml formats with checked rewrites

## Status

Accepted (2026-12-03). Adds a step to the apply order in [ADR 0070](0070-in-place-lakehouse-upgrade.md) §5: the phlo.yaml rewrite runs after packages are installed and before generated files change.

- Decision owner: Phlo project maintainers

## Context

Releases remove and rename `phlo.yaml` keys. 0.19.0 removed `regulated_mode`
in favour of `regulated`, and an existing file with the old key stopped
validating. The operator found out when a command failed, then edited the
file by hand. `phlo upgrade` (ADR 0070) could upgrade packages, files, images
and databases, but not the project's own configuration, so an upgrade that
crossed such a release failed after the backup instead of at plan time.

Nothing in the file said which format it was written in, so a release could
not tell an old file from a broken one, and an older release could not refuse
a file written by a newer one.

## Decision

1. **A format number.** `phlo.yaml` carries a top-level `format_version`. A
   file without one is format 1, which every earlier release wrote.
   `phlo init` writes the current format. A release reads only formats it
   knows: a newer number is refused with "written by a newer phlo".
2. **One step per format change.** Each release that removes or renames a key
   adds a `ConfigStep` in `phlo.config.migrations` that rewrites format
   `n - 1` into `n`. A step has a data transform (the specification), a text
   edit that makes the same change while keeping comments and layout, and
   blockers for what it cannot decide (for example `regulated_mode` and
   `regulated` disagreeing).
3. **Checked rewrites.** After each text edit the result is parsed and must
   equal the transform's output exactly. If it does not, the step reports a
   blocker naming the change to make by hand, and nothing is written.
4. **Older files fail closed, with the command to fix them.** Loading a file
   in an older format that a step would change refuses with the step's summary
   and `phlo migrate config --write`. An older file that no step changes (only
   the number differs) is read as is.
5. **`phlo migrate config`.** Without `--write` it shows the diff and exits 1
   when a rewrite is pending. `--write` needs mutation authorisation, keeps the
   old file under `.phlo/config-backups/`, and replaces `phlo.yaml` atomically
   with the same file mode.
6. **Upgrades rewrite the file.** `phlo upgrade plan` computes the rewrite and
   shows its diff, and its blockers block the plan. The plan's dry run of the
   generated-file upgrade reads the older file in memory as the new format.
   `phlo upgrade apply` runs `phlo migrate config --write` with the planned
   content's SHA-256 after installing packages and before replacing generated
   files, so a file changed since the plan is refused. `phlo.yaml` is in the
   upgrade's file snapshot, so rollback restores it.

## Consequences

- Format 2 renames `regulated_mode` to `regulated` (or drops it when both keys
  hold the same value).
- A key removal is now a release step with a test, not a validation error the
  operator meets after upgrading.
- `phlo config upgrade` stays as the command that adds the default
  `infrastructure` section. It writes optional defaults and is not a format
  migration.
- Files are forward only. Going back is `phlo upgrade rollback`, or the copy
  under `.phlo/config-backups/`.

## Alternatives considered

- **Re-dump the parsed YAML.** Rejected: it loses the operator's comments and
  ordering, which is most of what makes `phlo.yaml` readable.
- **Read every old format forever through compatibility aliases.** Rejected:
  ADR 0065 removes aliases on a schedule, and silent aliases hide which key is
  in force.
- **Reuse `phlo config upgrade`.** Rejected: it adds defaults rather than
  rewriting removed keys, and it re-dumps the file.
