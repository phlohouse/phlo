# ADR 0076: Providers render service files from phlo.yaml, starting with Trino query guardrails

## Status

Accepted (2026-12-03). Extends the service-file contract of `phlo.plugins.compose.service_files`.

- Decision owner: Phlo project maintainers

## Context

Service files were either bundled verbatim or replaced wholesale by a project
override. Optional hardening that changes a native file, such as Trino's
per-query run-time and memory limits and its file-based resource groups, needs
a third path: render the file from a small `phlo.yaml` block, and render
nothing when the block is absent. Replacing `trino/config.properties` by hand
would make users copy the whole bundled file and keep it current.

## Decision

1. **Providers can generate files.** A service plugin may declare
   `file_generator` (or override `ServicePlugin.generate_service_files`). It
   receives the parsed `phlo.yaml` and returns destination to content. A `None`
   value means a previously generated file should be removed.
2. **Absent configuration changes nothing.** A provider returns the bundled
   files untouched, so a plain project renders byte for byte as before.
3. **Explicit overrides win.** A `services.<name>.files` override for the same
   destination replaces the generated content; Phlo logs a warning.
4. **Invalid input fails generation.** The generator raises `ValueError` naming
   the `phlo.yaml` key; `phlo services init` reports it and writes nothing.
5. **Trino query guardrails** (`trino.guardrails`) are the first user. Run-time
   and memory limits are appended to `config.properties`; `resource_groups`
   writes `resource-groups.properties` and `resource-groups.json`. Sessions of
   the pipeline users (`phlo-dagster`, `dagster` by default) go to `pipelines`;
   all others to `interactive`. The read-only `trino-preview` server keeps its
   own fixed limits.

## Consequences

- Hardening of this kind is one `phlo.yaml` block, off by default.
- `phlo upgrade` regenerates generated files, but does not delete group files
  when the block is removed; `phlo services init` does.
- Other providers can adopt the hook without a core change.
