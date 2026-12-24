# ADR 0169: Sign-in and permissions are capabilities, with one set of roles for all backends

## Status

Accepted (back-filled 2026-12-24).

- Original decision: March 2026, extended in September and October 2026
- Evidence: [#290](https://github.com/phlohouse/phlo/pull/290) (2026-03-10, permissions); [#291](https://github.com/phlohouse/phlo/pull/291) (2026-03-11, sign-in); [#292](https://github.com/phlohouse/phlo/pull/292) (2026-03-12, roles compiled for each backend); [#938](https://github.com/phlohouse/phlo/pull/938) (2026-09-12, Postgres, MinIO and Nessie); [#1050](https://github.com/phlohouse/phlo/pull/1050) (2026-10-04, OIDC); [#1144](https://github.com/phlohouse/phlo/pull/1144) (2026-10-19, list of roles)
- Decision owner: Phlo project maintainers

## Context

Trino, Postgres, MinIO and Nessie each have users and rules of their own. If those are kept by hand, they drift apart. Before #938 only Trino followed Phlo's roles, so a table that was closed in Trino could be open in the bucket.

Phlo also has to work with the sign-in that an organisation already has.

## Decision

1. **Who someone is** comes from an authentication provider: fixed tokens for development, a proxy in front of Phlo, tokens for services, or OIDC.
2. **What they may do** comes from an authorisation backend. The built-in one, `default`, uses the roles of the project. With more than one installed, the project has to name one.
3. **Roles are written once**, and compiled into the rules of each backend. `phlo authz plan` shows the differences and `phlo authz sync` applies them.
4. **A rule that a backend cannot carry out is an error.** Phlo does not drop it.
5. **A name sent by a caller is not trusted** unless it comes through a proxy that the project lists.

## Consequences

- The same role gives the same access in SQL, in the bucket and on a branch.
- A new backend needs a compiler before it can take part.
- The core has an adapter for Open Policy Agent, `opa`, that is an example. Only a test uses it.
- A plain new project has no sign-in. It is turned on with an option ([ADR 0086](0086-opt-in-sign-in-for-web-uis.md)).

## Alternatives considered

- **Rules by hand in each system.** The state before #292.

## Related

- [ADR 0047](0047-v1-production-trust-and-readiness.md), [ADR 0060](0060-regulated-mode-and-signed-service-identity.md) and [ADR 0154](0154-roles-start-with-rules.md)
