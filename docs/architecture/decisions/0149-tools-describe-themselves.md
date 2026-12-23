# ADR 0149: Tools describe themselves, and a change is known before it is made

## Status

Accepted (2026-12-23).

- Decision owner: Phlo project maintainers
- Applies to the `tool` block of `service.yaml` and the plugin registry, `phlo services tools`, `phlo services add` and `remove` with `--check`, and Observatory's Tools page.

## Context

People should be able to add Superset or Kafka to a lakehouse without knowing what a service, a profile or a package is. The service list could not help them: it mixes tools with databases and setup jobs, and describes them for engineers.

Adding was also a leap. Nobody could see beforehand which services would restart. A new password made Compose create nearly every container again, because their configuration lists the project's secrets. A tool that kept crashing was reported as started. After a failure, the project kept the package, the settings, and a volume with a password that it no longer knew.

## Decision

1. **A service is a tool because its manifest says so.** The `tool` block has its name, one plain sentence, the group it belongs to, what stays after removal and where to open it. No page or command has a list of tools. The registry carries the same block, so tools that are not installed are listed too.
2. **The plan and the change are the same code.** `--check` works out the stack before and after, and compares them. The change writes that plan.
3. **A tool that is not installed is checked in a throwaway environment.** It has the project's own Phlo versions plus the new package. If the package cannot be downloaded, the answer says that it is incomplete.
4. **Only what is new starts.** Then only the services whose configuration really changed are created again.
5. **A tool that does not start leaves no trace.** Phlo puts back the files and packages, and removes the new containers and the volumes that did not exist before.
6. **Broken is not the same as slow.** A service is broken if it stopped with an error, says it is unhealthy, or restarted five times. Then the change stops at once. A slow service is waited for for five minutes, and then stays, with a warning.
7. **Helpers follow their tool.** A service without a `tool` block that nothing else needs leaves with the tool.

## Consequences

- Adding and removing from a page uses the helper of [ADR 0146](0146-a-helper-on-the-host.md) and the looks of [ADR 0148](0148-backups-and-upgrades-from-a-page.md). Only administrators can do it.
- Removing a tool keeps its volumes and its package.
- On a stack without containers, the tools that need one are listed and cannot be added.
- An answer that another version of Phlo gave is not shown, since its shape can differ.

## Alternatives considered

- **A list of tools in Observatory.** Rejected: a package from someone else could never be in it.
- **Install the package first, then show the plan.** Rejected: looking would then change the project.
- **Keep a tool that failed, so that people can look into it.** Rejected: the project would keep failing for everyone. The last lines of the log are in the answer.
