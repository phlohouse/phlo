# ADR 0179: Passwords are generated for each project, and no service has a default one

## Status

Accepted (back-filled 2026-12-24).

- Original decision: October and December 2026
- Evidence: issue [#984](https://github.com/phlohouse/phlo/issues/984); [#1101](https://github.com/phlohouse/phlo/pull/1101) (2026-10-11); [#1320](https://github.com/phlohouse/phlo/pull/1320) and [#1329](https://github.com/phlohouse/phlo/pull/1329) (2026-12-03)
- Decision owner: Phlo project maintainers

## Context

Superset, Hasura and Polaris had passwords in their manifests as a fallback. If a setting was missing, the stack started anyway, with a password that anyone could read in the repository. Passwords were also in the environment of the containers, where `docker inspect` shows them. Two services could use the whole Docker socket, which gives control over the computer.

## Decision

1. **Phlo generates a password for each service of each project**, and keeps them in `.phlo/secrets/`.
2. **A missing password is an error.** No manifest has a fallback.
3. **Passwords reach a container as files** and not as environment variables. A changed password restarts the services that use it.
4. **A container gets as little access as it can work with.** It does not run as root where the image allows that, and a filter stands between it and the Docker socket.
5. **Tools for development, such as the console of Hasura, are only on when asked for.**

## Consequences

- Two projects never share a password, and one that is copied from the documentation opens nothing.
- A tool that can only read environment variables needs a small wrapper.
- Passwords can be encrypted ([ADR 0071](0071-secrets-encrypted-at-rest-with-sops-and-age.md)), changed ([ADR 0106](0106-rotate-generated-credentials.md)) or kept in another system ([ADR 0109](0109-secrets-in-an-external-secret-manager.md)).

## Alternatives considered

- **Defaults for local use.** Rejected in issue #984, because such a stack is easily put on a network.

## Related

- [Manage secrets](../../guides/manage-secrets.md)
