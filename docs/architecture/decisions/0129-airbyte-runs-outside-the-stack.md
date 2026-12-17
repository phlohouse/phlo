# ADR 0129: Airbyte runs outside the stack

## Status

Accepted (2026-12-17).

- Decision owner: Phlo project maintainers
- Changes how `phlo-airbyte` reaches Airbyte; the asset contract follows [ADR 0115](0115-fivetran-connections-as-ingestion-assets.md).

## Context

`phlo services add airbyte` added Airbyte's server, Temporal, manifest server and bootloader images to the project's Compose stack. In a default stack next to Dagster it never started: nothing ran the bootloader, and once it did, Airbyte's migrations collided with Dagster's `jobs` table in the shared database. With its own database the migrations finish, but the Airbyte 2.x bootloader then reads a Kubernetes secret unconditionally and exits. Since Airbyte 1.0, Docker Compose is not a supported way to run Airbyte, and syncs run as Kubernetes pods, so the bundled services could never run a sync. Running Kubernetes inside the stack (k3s or kind) was considered and set aside.

## Decision

1. **phlo starts no Airbyte containers.** The package ships no service definitions. A project uses an Airbyte it runs itself, installed with Airbyte's `abctl` (or Helm), or Airbyte Cloud.
2. **One URL setting.** `AIRBYTE_API_URL` is the base of Airbyte's public API: `https://api.airbyte.com/v1` (Cloud, the default) or `<airbyte url>/api/public/v1`. Services in the stack use it as written; on the host, where `host.docker.internal` does not resolve, that one name is reached on localhost at the same port. Any other address is used as given, so a wrong host fails instead of reaching something else.
3. **Credentials are project secrets.** A connection signs in with an Airbyte application's client id and secret, `${AIRBYTE_CLIENT_ID}` and `${AIRBYTE_CLIENT_SECRET}` unless it names others. Plain values are refused; a missing secret fails naming `phlo secrets set` and `abctl local credentials`. The client exchanges them for a bearer token and renews it before it expires.
4. **Public API only.** Syncs start with `POST /jobs` and are polled with `GET /jobs/{id}`; unknown job states fail the run. The same client works against Cloud and self-managed Airbyte.
5. **Projects that enabled the old services are told.** `phlo services start` names services that `phlo.yaml` enables but no installed package provides, and `phlo services remove <name>` now removes such a name. This is generic, not Airbyte-specific.

## Consequences

- Airbyte's destination must reach the project's object store and catalogue (for the S3 Data Lake destination, MinIO and Nessie). With `abctl` on the same machine, connecting the kind node to the project's network does that.
- A nightly live test installs Airbyte with `abctl` on a GitHub runner and syncs a Faker source into a fresh lakehouse through phlo's asset.
- On Linux without Docker Desktop, the Dagster containers need `extra_hosts: [host.docker.internal:host-gateway]` (a `phlo.yaml` service override) to reach an Airbyte on the host.

## Alternatives considered

- **Kubernetes (k3s) inside the stack.** Plug and play, but needs a privileged container and about 8 GB; set aside.
- **Pin Airbyte 0.63, the last Compose release.** Unmaintained and needs the Docker socket; rejected.
