# ADR 0174: `/api/v1` is the one API for every client

## Status

Accepted (back-filled 2026-12-24).

- Original decision: October 2026
- Evidence: issue [#1035](https://github.com/phlohouse/phlo/issues/1035); the plan `docs/architecture/unified-api-phase-0.md` in [`363d07a0`](https://github.com/phlohouse/phlo/commit/363d07a08cd7439aeae585ae4131be06bb289e69) (2026-10-04); [#1040](https://github.com/phlohouse/phlo/pull/1040) to [#1051](https://github.com/phlohouse/phlo/pull/1051) (2026-10-04); [#1236](https://github.com/phlohouse/phlo/pull/1236) (2026-10-31, agents); [#1433](https://github.com/phlohouse/phlo/pull/1433) (2026-12-08, old routes removed); [#1694](https://github.com/phlohouse/phlo/pull/1694) (2026-12-23)
- Decision owner: Phlo project maintainers

## Context

Observatory had routes of its own under `/api/observatory`, made to fit its pages. Agents used some of those, and other routes had no version at all. Each group had its own errors, its own way to split long lists and its own idea of who may call it.

## Decision

1. **There is one API, `/api/v1`.** Observatory, `phlo-mcp`, scripts and other programs all use it. No client gets private routes.
2. **All routes follow one contract** for errors, long lists, permissions and requests that are sent twice.
3. **An environment is part of the request**, so that a client says where it wants to work.
4. **The API decides who may do something.** A client can hide a button, but that is not the protection.
5. **Agents can do daily work through `phlo-mcp`.** Tools that change something are off until `--enable-write-tools`. Merging a branch, resolving an incident and rolling back a table have no tool, because a person has to confirm them.
6. **Only the check that the service is alive, `/health`, is outside.**

## Consequences

- What Observatory can do, a script can do too.
- A page that needs new data gets a route that others can use, which takes more thought than a private one.
- The routes are part of what 1.0 promises ([ADR 0053](0053-what-1-0-promises.md)), and a check compares them before each release ([ADR 0100](0100-stability-deprecation-and-upgrade-paths.md)).

## Alternatives considered

- **A group of routes for Observatory inside `/api/v1`.** Ruled out in the plan.

## Related

- [HTTP API](../../reference/http-api.md), [ADR 0051](0051-dataset-authority.md) and [ADR 0066](0066-observatory-node-runtime-as-api-adapter-tier.md)
