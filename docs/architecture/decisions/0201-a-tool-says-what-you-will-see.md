# ADR 0201: A tool says what you will see, and brings what it needs

## Status

Accepted (2026-12-27). Amends [ADR 0149](0149-tools-describe-themselves.md) and [ADR 0197](0197-a-package-without-a-service-is-a-tool-too.md).

- Decision owner: phlo project maintainers
- Applies to the `tool` block of service manifests and of the plugin registry, `phlo services add`, the Tools page of Observatory, and the services that read the computer's Docker.

## Context

A tool had one sentence about what it is for. Someone who added phlo-observe then looked for it in Observatory, where nothing changes. Most tools are like that: they have a website of their own, or no page at all. Several do nothing until someone signs in, describes a load or publishes a table, and nothing said so.

Trying the tools showed worse. Grafana draws what Prometheus and Loki collect, and names both in `depends_on`. But a dependency whose package is not in the project is left out without a word, so adding Grafana to a new lake gave empty charts. Alloy came without Loki in the same way. A button to open Hasura led to an error, because its web page is off.

Alloy, Prometheus and Traefik also listed every container on the computer, so they took in the logs, measurements and pages of other projects.

## Decision

1. **The card says what someone sees and does.** `shows` says what appears in Observatory or the browser, also when that is nothing. `first` says what to do before the tool is of use, and `first_command` is the one `phlo` command that does it. Every tool of phlo has `shows`, and a test checks it.
2. **The page and the command say the same.** Observatory shows both parts before and after a tool is added, and runs `first_command`. `phlo services add` prints them, also with `--check`.
3. **A tool brings the tools it is of little use without.** `brings` names them. Their packages are installed with the tool, and `--check` lists them. A service names them in `depends_on` too, which starts them.
4. **Each project's tools see only that project.** The read-only proxies in front of Docker list only the containers of their own Compose project.

## Consequences

- Grafana starts Prometheus, Loki, Alloy and the PostgreSQL exporter, so it needs more memory than before.
- Removing Grafana stops what only it needed. The packages stay in the project.
- Someone who used one Alloy or Prometheus for several projects now adds it to each.

## Alternatives considered

- **Install the package of every name in `depends_on`.** Rejected: many services name a part that only some stacks have. Airflow would bring Trino and Nessie to a pond.
- **Dependencies between the packages.** Rejected: a package would then come with others in projects that chose something else.
- **Only a link to a guide.** Rejected: people decide on the page, before they read a guide.
