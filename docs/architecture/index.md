# Architecture

These pages are for people who change Phlo itself. You do not need them to use it.

- [Decision records](decisions/index.md) say why Phlo is built as it is. Each one covers one decision: the problem, what was chosen, and what follows from it.
- [Service topology](service-topology.md) is a map of the services and how they connect.
- [How a write, audit, publish run is kept safe](write-audit-publish.md) explains what stops a run from publishing the wrong rows.
- [Operation journal](operation-journal.md) explains how Phlo records maintenance, so that a job which stopped halfway is not run twice.
- [Regulated surface inventory](regulated-surface-inventory.md) lists the commands, settings and files that other people depend on. Read it before you change one of them, then read the decision record it names.

To start working on the code, use the [engineering map](../contributing/engineering-map.md).
