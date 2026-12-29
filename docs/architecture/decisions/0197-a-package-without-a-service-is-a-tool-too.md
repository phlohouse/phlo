# ADR 0197: A package without a service is a tool too

## Status

Accepted (2026-12-26). Amends [ADR 0149](0149-tools-describe-themselves.md).

- Decision owner: phlo project maintainers
- Applies to the `tool` block of the plugin registry, `phlo services tools`, `add` and `remove`, the Tools page, and how packages are installed into a project.

## Context

A tool was a service with a `tool` block. Fivetran, Airbyte, Sling, the files source, the warehouses, OpenTelemetry and the MCP server run no service, because pipelines do their work. So the Tools page left out nine things that people look for there, and did not say so. Its heading also counted the tools that cannot work in the project as ones to choose from.

A project whose phlo comes from a git repository got such packages from PyPI. They were older than its phlo, and some were not there at all.

## Decision

1. **The registry describes a package that runs nothing.** Its `tool` block has `only_package: true`, and `guide`, the address of the page that says how to use it. There is no service manifest that could hold the block.
2. **The commands stay the same.** `phlo services add` and `remove` take these names, with `--check`. Adding one installs the package and restarts the services that read the project's packages. Removing one takes the package out, because the package is all there is.
3. **A package that another one brought stays.** Only what `pyproject.toml` names can be taken out.
4. **The page says what is not on it.** Parts of the stack, and what every project has, are changed elsewhere, and the list ends with where.
5. **Packages come from where phlo came from.** For a phlo from a git repository, first-party packages are installed from the same repository and branch, and the lock keeps them at the same commit.

## Consequences

- A test compares the packages in the repository with the list. A new package is either on it or named as part of the stack.
- Pipelines that use a removed package stop working. The check says so. phlo does not look for them.

## Alternatives considered

- **Only a sentence that names `phlo plugin install`.** Rejected: people who use the page would still have to know which package they need.
- **A separate page for packages.** Rejected: someone who wants Fivetran or Kafka does not know which of them runs a service.
