# ADR 0075: Notebook kernel network is the project's choice

## Status

Accepted (2026-12-03). Amends the notebook kernel isolation introduced with
Observatory notebooks (the `phlo-notebook-kernels` service), whose "no weaker
mode" rule is replaced by three explicit modes. The default is unchanged.

- Decision owner: Phlo project maintainers

## Context

Notebook kernels run in the `phlo-notebook-kernels` container, one Unix user
per kernel. The kernel host installed `iptables` rules that rejected every
connection from kernel users, probed that at startup and refused to start
otherwise: "There is no weaker mode." That is the right default for notebooks
that run other people's code. It also meant a project that wanted a Python cell
to read from MinIO directly, or to call an external API, had no supported way
to say so. Phlo is a framework; hardening is opt-in and an explicit choice is
warned about, not refused.

## Decision

1. **A phlo.yaml setting.** `notebooks.kernel_network` is `sealed`, `lakehouse`
   or `open`. Absent means `sealed`, so a plain install behaves as before. An
   unknown value is an error naming the allowed values. `phlo services add notebooks`,
   `phlo services init --profile notebooks` and `phlo upgrade`'s derived settings carry it into the kernel container as
   `PHLO_NOTEBOOK_KERNEL_NETWORK`; an explicit `env:` entry wins.
2. **`sealed`.** Today's rules and probe: no kernel connection of any kind.
3. **`lakehouse`.** The container's entrypoint allows kernel users to reach the
   subnets directly attached to the container (its Compose networks) and
   Docker's embedded DNS (`127.0.0.11`), and rejects the network gateway (the
   Docker host), loopback and everything else, so the internet is out. IPv6
   stays sealed. The host probes the narrower policy: a kernel user must reach
   the container's own address and must fail loopback and a public address.
4. **`open`.** No kernel rules. The probe is skipped, the host logs a warning at
   start and the CLI prints one when it writes the setting.
5. **No credentials in any mode.** The container still holds no secret except
   the host's own root-only token. Reachability is not authentication: services
   that require credentials stay closed to kernels. Trino in the default stack
   accepts any user, so `lakehouse` mode lets a kernel query it.
6. **The installer user is unchanged.** Package installs keep their own rules.

## Consequences

- The default needs no setting and changes nothing for existing installs.
- `lakehouse` is a convenience boundary, not a data-loss boundary: DNS lookups
  can carry data out, and Trino access is not scoped to the notebook's author.
  The guide says so.
- The "refuse to start unless sealed" check became a check that the chosen mode
  holds, so a missing `NET_ADMIN` still stops the host for `sealed` and
  `lakehouse`.

## Alternatives considered

- **Resolve and allow named services only.** Rejected: the compose service
  list is not known to the kernel container, and a per-service allowlist would
  go stale as services are added.
- **Allow all private ranges for `lakehouse`.** Rejected: it would reach the
  Docker host and other projects' networks.
- **Inject credentials so kernels can use MinIO or Trino as the user.**
  Rejected for now: it needs a per-user credential design of its own.
