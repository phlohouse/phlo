# ADR 0172: Phlo builds images only for its own code

## Status

Accepted (back-filled 2026-12-24).

- Original decision: August 2026, one exception in October 2026
- Evidence: [#687](https://github.com/phlohouse/phlo/pull/687) and [#688](https://github.com/phlohouse/phlo/pull/688) (2026-08-10); [#1080](https://github.com/phlohouse/phlo/pull/1080) (2026-10-08)
- Decision owner: Phlo project maintainers

## Context

Phlo used to rebuild the images of the tools in its stack, such as Trino, Postgres and Grafana. Each came with a Dockerfile, checksums, scans and exceptions for known vulnerabilities, all to be kept up to date by Phlo.

## Decision

1. **Phlo builds an image only if its own code is in it.** These are the images of the API, the notebook kernels, Observatory and the orchestrators.
2. **All other services use the image of their maker**, pinned to an exact digest that covers both processor types.
3. **MinIO is the exception.** The image it used before was no longer maintained, so Phlo builds one from source with a checked checksum, and ships the licence and the source with it (#1080).
4. **A new exception needs the same reason**: nobody else maintains an image that can be used.

## Consequences

- Security fixes of a tool arrive with a new digest, and not with a new build.
- Phlo cannot add a helper to such an image. The health check of Loki was given up for that reason.
- For MinIO, Phlo has to follow security fixes itself.

## Alternatives considered

- **Keep building all images.** Rejected in #688, which removed 16 Dockerfiles.

## Related

- [ADR 0063](0063-dependency-and-container-vulnerability-policy.md) and [ADR 0121](0121-packages-extend-service-images.md)
