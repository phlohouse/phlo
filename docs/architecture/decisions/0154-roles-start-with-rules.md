# ADR 0154: Roles start with rules

## Status

Accepted (2026-12-24). Amends [ADR 0047](0047-v1-production-trust-and-readiness.md), section 3.

- Decision owner: Phlo project maintainers
- Applies to `phlo.rbac.starting_rules`, the `policies.yaml` that Phlo writes, and the scope check of the API.

## Context

Observatory lets an administrator give someone a role such as viewer or operator. In a new lakehouse only the admin role had rules, so the other roles allowed nothing. The person could sign in and then every page refused them, until somebody learned the rule format and wrote rules by hand.

Two more things stood in the way. Some routes also ask for a scope such as `lakehouse:operate`. No sign-in service gives such a scope by itself, and only the admin role counted for one, so an operator could not start a load even when the rules allowed it. And `phlo authz plan` and `sync` refused the rules that Phlo itself wrote, because they name routes and not tables.

## Decision

1. **Phlo writes starting rules for viewer, analyst, developer and operator.** They go in the same file as the rules of the first administrator, and only when Phlo wrote that file. The reference says what each role may do.
2. **A role is no use until somebody gives it.** The rules give nobody a role. Only administrators reach the lakehouse's computer, its settings, its passwords and who has access.
3. **What somebody removed stays removed.** Phlo adds the rules when the file has none of them. After that it adds only what a new environment needs. A role that has other rules, or that `roles.yaml` lists, is left alone.
4. **Scopes limit tokens, and rules limit people.** A token that names a scope of Phlo can do no more than that scope. For everyone else, a role counts for every scope but `admin` while the project's rules are in force. The rules then decide each request, as they already did. Without rules in force, a role counts for no scope.
5. **A rule about the API is not for the other services.** `phlo authz` passes by a rule whose pattern names what a route is for, such as `env=sandbox`. No table has such a name.

## Consequences

- In a project where groups of the sign-in service are called `viewers`, `analysts`, `developers` or `operators`, their members can work as soon as the rules are there. Until now they could sign in and do nothing.
- A token with a scope of Phlo no longer gets more from the admin role of its owner.
- Someone who removes every starting rule has to list the roles in `roles.yaml`. Otherwise Phlo cannot tell that from a file that never had them.
- The service role still starts with nothing, because what a program needs differs each time.

## Alternatives considered

- **Leave it to the user.** Rejected: a role with a name that allows nothing looks broken.
- **Ask during `phlo init`.** Rejected: most people do not have others to give a role to yet.
- **Keep the rules in the code and out of the file.** Rejected: people could then not see or change what a role allows.
