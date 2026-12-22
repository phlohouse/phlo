# Set up Observatory locally

Create a loopback-only Observatory stack with one configured environment.
Install the Phlo API, Observatory, and the service plugins for the generated
stack in your project environment first (all of them are in `phlo[defaults]`).
Run these commands from the project root, not from `.phlo`.

Sign-in is your choice. By default there is none: every request acts as the
local `dev_user`, with the rights listed in step 1. To put every web UI and the
API behind sign-in, add `--auth`; see [Require sign-in](#require-sign-in).

## Generate the development configuration

1. Initialise the services configuration:

   ```bash
   uv run phlo services init
   ```

   In development, with `phlo-api` and `observatory` installed (both are in
   `phlo[defaults]`) and no authentication configured in `phlo.yaml`, this sets
   up the local Observatory by itself, without sign-in.
   `phlo services init --observatory-dev` does the same explicitly, including
   on a project whose stack was generated without the API and UI, and
   `--no-observatory-dev` leaves authentication to you. `phlo services upgrade`
   gives an older development stack the same setup in its reviewed plan. The command enables `phlo-api` and `observatory`, binds host ports to loopback,
   and writes the normal Compose and environment files without development source
   mounts. Use `--dev` separately only when developing Phlo itself. It also writes:

   - `phlo.yaml` with the `static` development provider (`dev_mode: true`),
     required default authorisation, and a single `sandbox` target if no
     environments exist.
   - `.phlo/authorization/roles.yaml` assigning the `admin` role to `dev_user`.
   - `.phlo/authorization/policies.yaml` with discovery and environment-scoped
     reads, plus what a developer does on their own lakehouse: materialize and
     backfill assets, launch, cancel and retry runs, create and merge branches,
     upload CSV files, and edit data products, metric models, drafts, queries
     and notebooks. Admin, service and settings management are not granted.

   Existing authentication, API authorisation, and policy files are not
   overwritten. Review an existing security configuration manually instead.
   With `--production`, pass `--no-auth` to set this up anyway. In a
   non-development `PHLO_ENVIRONMENT` the automatic setup is skipped, but an
   explicit `--observatory-dev` sets it up anyway with a warning and leaves
   `PHLO_ENVIRONMENT` as configured. `--publish-all-interfaces` is allowed.
   Either way init warns that anyone who can reach the ports is signed in as
   `dev_user` with admin rights.

2. Start the configured stack:

   ```bash
   uv run phlo services start
   ```

   No repeated development flag is needed. The saved authentication provider and
   enabled services select the local onboarding flow. The command preserves
   generated files and existing data, starts the required services through the
   normal lifecycle, then checks the actual API identity, environment discovery,
   orchestration, incident storage, overview, and rendered UI. HTTP liveness
   alone is not readiness. Fresh API startup creates its supported schemas.
   Existing constraints that need migration `004` require the explicit upgrade
   procedure below; startup does not apply it.

   Only after these checks pass does the command print `Open Observatory: ...`
   and write `.phlo/observatory-ready.json`. Receipt schema version `1` includes
   `state: ready`, an ISO UTC `observed_at`, `env`, `url`, `capabilities`,
   `verification_method` (`development`, or `local-sign-in` with `--auth`), and
   `browser_login_verified: false`. With `--auth` the checks sign in as the
   local account, as a browser would.
   The receipt records an observation, not a continuing health guarantee. Each
   startup invalidates the old receipt before preflight. The dashboard gate waits
   up to 180 seconds, with a 10-second timeout per HTTP request.
   The Query page works on first start, as described in step 4.
   A readiness failure returns non-zero, preserves services and data, and prints
   diagnostic next steps. Retry ordinary `phlo services start` after repair.

   For an empty project, `phlo services start --observatory-dev` is a noninteractive
   first-run shorthand for the same persisted setup and start flow. It is not a
   separate authentication setting or required on later starts.

3. To inspect setup without starting services:

   ```bash
   uv run phlo services preflight --observatory-dev --json
   ```

   A successful JSON envelope has `data.passed: true` and
   `data.live_dependencies_verified: false`. It checks configuration only.

4. Open the local Observatory address printed after the readiness gate.
   The bundled default publishes port `3001` on loopback, and the API `4000`.

   A backend outage must remain visible. Do not add a dummy environment to hide
   an unavailable target. Additional roles and mutation grants require an
   explicit `phlo authz` setup. `dev_user` has the environment-scoped reads and
   actions listed in step 1.

## Query page

The Query page and notebook SQL cells run read-only on the project's selected
query engine (`capabilities.defaults.query_engine`). On a project made with
`phlo init --stack ducklake` that is DuckDB, inside the API, with nothing to
set up. The rest of this section is about the default Trino stack.

On Trino, the Query page and notebook SQL cells never use the Trino that ingestion
writes through. They use a separate read-only Trino, `trino-preview`, which
`phlo services init` adds whenever `phlo-api` and `trino` are both installed.
There is nothing to configure:

- On start, the API makes a local CA, a TLS certificate for `trino-preview`,
  and one random password per `phlo.yaml` environment. They live in
  `.phlo/query-preview`, readable only by the user the API runs as; the preview server
  gets the certificate and password hashes, never the passwords.
- Each environment has its own identity, `phlo_api_preview_<env>`, which may
  only read its own catalog, `preview_<env>`. That catalog is the main Iceberg
  catalog pinned to the environment's `nessie_ref`, and it is read-only.
- The server applies the preview query budgets (20 s run time, 5 s planning,
  256 MB scanned per query) to every query.
- `phlo services init` records that the generated API runs as one container and
  one process, which the Query page needs.

After you add or rename an environment in `phlo.yaml`, run `phlo services init`
again and restart the API and `trino-preview`.

To run the preview on your own coordinator instead, provision it with
`phlo trino preview provision --help` and set `PHLO_V1_PREVIEW_TRINO_URL` and
the other preview settings in the `env:` block of `phlo.yaml`. phlo then leaves
the preview settings alone. Run `phlo services remove trino-preview` first so the
generated server does not run beside yours. The same command leaves the Query
page off.

## Configure deployed targets

Set stable project-chosen environment IDs in `phlo.yaml`. A single entry is valid:

```yaml
default_environment: sandbox
environments:
  sandbox:
    dagster_location: phlo_dagster.framework.definitions
    nessie_ref: main
    compose_project: my-project
```

Replace `compose_project` with the generated project's name. For an existing
deployment, replace the location and reference with the actual deployed values.
Environment IDs must match `[a-z][a-z0-9_-]{0,62}`. Each target needs a distinct
Dagster location and Nessie reference. Configured Compose projects must also be
distinct. Arbitrary Nessie branches do not become deployed environments.

The API and UI use this same configuration. `default_environment` selects the
initial target even when its backend is unavailable. Without an explicit default,
configuration order selects the first authorised target. A valid selected target
stays selected during an outage. Removed selectors redirect to the configured
default, but a configured selector denied by policy remains an access error.
Zero authorised targets produce an access error, never a fabricated fallback.

The legacy `PHLO_V1_ENVIRONMENTS` runtime variable remains a complete replacement
for the YAML map. It never merges entries. An explicit YAML default must exist in
that replacement. Prefer YAML for human configuration, and remove stale runtime
overrides before changing it.

Names do not grant permissions or select production security mode. Update
environment-scoped policy resources such as `env=sandbox` and `env=sandbox|*`
when adding targets. Deployment security still uses `PHLO_ENVIRONMENT` and
regulated mode. A target's `nessie_ref` binds Observatory reads and governed
operations. It does not itself change the branch-WAP launch and publication
implementation. Review WAP routing separately before using another publication ref.

Authentication belongs to an API deployment, not to a data environment selector.
Separate local and corporate deployments can use different providers. All
nonempty provider selections in `PHLO_AUTHENTICATION_PROVIDER`, legacy
`PHLO_AUTHENTICATION_METHOD`, and `phlo.yaml authentication.provider` must agree.
Conflicts fail startup. Provider-specific process settings override the
corresponding YAML provider fields. A shared API verifies identity before
environment-scoped authorisation. Changing `?env=` never changes the verifier,
signs anyone in, or forwards credentials to another deployment.

For cross-environment promotion, configure distinct source and target IDs:

```yaml
promotion:
  source_environment: sandbox
  target_environment: warehouse
```

Both IDs must exist in `environments`. Existing promotion worktree, reference,
signature, check evidence, and protected-mutation requirements still apply.
Legacy `prod` and `staging` maps retain their existing promotion roles when no
explicit promotion configuration exists. A single target has no promotion source.

## Build an authoring-enabled API image

The published API image installs the default stack's providers. `phlo services
init` writes `PHLO_API_EXTRAS` for your project from the extras phlo-api
publishes: one for each selected table store, catalogue and query engine, each
installed query engine, ingestion and transformation provider (for example
`phlo-dlt`, `phlo-transform` or `phlo-dbt`), and each running service the API
reads through (Dagster, MinIO, ClickStack). Install the package, then rebuild:

```bash
uv run phlo services init
uv run phlo services start --build
```

To choose the extras yourself, set `PHLO_API_EXTRAS` in `phlo.yaml` `env:`;
that value wins. Setting it on an already-built container does not install
providers. A build that asks for an extra the installed phlo-api does not
publish fails; in a development stack (`phlo services init --dev`) the mounted
workspace installs such extras when the container starts.

Install `phlo-dlt` in the Dagster code-location and run images too. The unlocked
Dagster image installs it through `phlo[defaults]`. For a lock-aware project,
declare `phlo-dlt` in the project's runtime dependencies, update its lockfile,
and rebuild Dagster. API-only installation cannot register an uploaded workflow
in another process.

The Python `phlo-transform` provider is not the native engine. In a project
that uses phlo-transform, the package compiles the engine into the Dagster and
API images. To use an approved prebuilt engine instead, stage the executable
inside the generated `.phlo` build context and provide its separately verified
SHA256:

```bash
export PHLO_TRANSFORM_BINARY=bin/phlo-transform
export PHLO_TRANSFORM_SHA256=REPLACE_WITH_VERIFIED_EXECUTABLE_SHA256
uv run phlo services start --build
```

Use the executable's checksum, not its download archive's checksum. Select an
engine for the image architecture. The API uses the same Debian GNU-libc base
as Dagster, matching the portable Linux GNU releases. The build checks the
checksum and runs `phlo-transform --version` inside the final runtime. An
incompatible engine fails the build. Alternatively, mount an approved engine
under `.phlo/bin` read-only and verify its version inside the running image.
The build cannot validate a binary supplied only by a later runtime mount.

Native model discovery also runs in the Dagster code location. Declare
`phlo-transform` in that project's runtime dependencies, update its lockfile,
and rebuild and reload the location. Give its runtime access to the approved
GNU-compatible engine, `transforms/phlo.toml`, and the model source tree.
Installing the API extra alone does not declare models in Dagster. Discovery
and draft storage do not require a configured query endpoint; compilation and
preview do.

`phlo services init` and `start` prepare four private authoring directories:
`.phlo/uploads`, `.phlo/editors` (drafts of editors that packages add, such as
phlo-transform's), `contracts/uploads`, and
`workflows/uploads`. The API mounts only these subtrees writable in addition to
its existing state, audit, settings, and log directories. The project root and
unrelated workflow and contract files remain read-only. Existing directory
permissions and ownership are not changed. Symlinked authoring directories are
rejected. Do not replace these mounts with a writable project-root mount.

On Linux, generate and start services as the account that owns the project.
The API and Dagster use that host UID and GID, so both can read private retained
bytes and generated definitions. If a remote code location runs as another
identity, provision access explicitly rather than making uploads world-readable.
Keep the same project-tree paths visible to its code-location and run containers.
After destination preparation, Dagster must reload the configured location to
discover `workflows/uploads/<id>.py` and its generated contract.

The API's candidate client connects to `trino:8080` inside Compose. Override
`PHLO_API_TRINO_HOST` and `PHLO_API_TRINO_PORT` for a different internal primary
coordinator. Native development retains `127.0.0.1` and the published
`TRINO_PORT` (default `10005`). These settings do not replace the separate
read-only preview binding. For native compilation, configure
`PHLO_TRANSFORM_ADAPTER=trino` and the transform preview endpoint, catalog, user,
password, and trusted CA to match the API preview binding. Keep candidate writes
on the writable primary coordinator. `CREATE CATALOG` writes on that coordinator;
the API does not need a writable catalog-directory mount.

### Check the installed-image authoring boundary

From a source checkout with `make setup` complete, run the bounded local probe
against the image you built:

```bash
uv run --locked python scripts/verify_observatory_authoring_image.py \
    --image YOUR_AUTHORING_API_IMAGE
```

The probe creates a disposable project and uses the generated API mounts under
the current UID. It retains and verifies two asymmetric CSV rows, authors the
contract and workflow, saves and reads a native SQL draft, and rejects unrelated
definition writes. A second installed container reads the retained CSV and
imports the generated ingestion module. To check your actual Dagster image's
provider installation, add `--worker-image YOUR_DAGSTER_IMAGE`.
The final output is `PASS: installed-image authoring boundary` with an explicit
reminder that this is not full service acceptance. The probe uses process-local
test settings storage, not production persistence.

### Complete a disposable service acceptance journey

Before enabling authoring for operators, use a disposable authenticated stack
with Postgres, writable Trino, Nessie, object storage, and a reloadable Dagster
location. Configure preview credentials, server-enforced preview limits, policy
grants, and the native engine before starting. Do not weaken those controls to
make this check pass.

1. Upload `id,label` with rows `7,retained` and `19,synthetic` in **Assets**.
   Verify the retained original bytes and review `id` as integer, `label` as
   string, with both non-nullable.
2. Prepare a unique destination. Verify the immutable contract and workflow in
   the shared project tree, and confirm the Dagster location reload succeeds.
3. Plan the candidate load. Review and confirm its current recipe and plan hash.
   Wait for the isolated Dagster run to finish, then preview the candidate.
4. Verify exactly those two rows, a real table snapshot, and `main_unchanged`.
   Read the candidate through the configured query engine and confirm the
   primary reference did not acquire the candidate table.
5. Open an existing native SQL model, change its SQL, and save a draft. Reload
   the revision and verify the saved SQL while the original source is unchanged.
   When preview is configured, compile and query it through the preview binding.

Record the installed image IDs, engine version, selected environment, candidate
reference, run ID, snapshot ID, and row readback without credentials. A container
health check or the bounded image probe does not establish these remote outcomes.
Production serving also has a separate executable check: from the Observatory
app directory, run `npm run build && npm run test:cache`. CI runs this HTTP suite
after its production build to cover cache headers and request-body limits.

## Upgrade an existing incident and query database

Fresh database schemas accept bounded environment IDs. Existing databases with
the old `prod` and `staging` CHECK constraints need the API's
`configurable_environments` schema step (step 5 of the `phlo-api` component,
formerly migration `004`). It rewrites constraints that writers rely on, so
the API never applies it at startup: it refuses to start until the step has
run.

`phlo upgrade apply` runs it for you. If you upgraded the packages another way,
run from the project directory:

```bash
uv run phlo migrate database status
uv run phlo migrate database apply
```

`apply` takes and verifies a lakehouse backup, stops the stack, applies every
pending metadata schema step in one transaction with only Postgres running and
starts the services again. Where CLI authorisation is enforced, it needs an
identity authorised for `migrate.database`. Inside a generated API container
the same check is `python -m phlo.metadata_schema --check --json`
(`python -m phlo_api.migrations` still works and runs the same command). It
exits 0 when the schema is current, 1 when a step is pending and 2 on any other
problem, and never prints the database URL. Its `state` is `current`, `pending`
(only additive steps, which each store applies when it first connects, so a
fresh lakehouse often shows this) or `migration-required` (a step that needs
writers stopped). Only `migration-required` stops the Observatory development
start and makes `phlo migrate database status` exit 1.

The step replaces provider-owned environment constraints transactionally,
validates existing rows, and preserves keys and identity strings. A lock timeout
or invalid row aborts the transaction. Restore the backup if recovery requires
reverting schema and data. Reverting code alone does not undo the migration.

## Require sign-in

```bash
uv run phlo services init --auth
uv run phlo services start
```

`--auth` puts every web UI and the API behind sign-in. A small identity
provider, Dex, runs in the stack with one generated account, and a sign-in
gateway publishes Observatory, the API, Dagster and the other web UIs on their
usual loopback ports only after you sign in. The API verifies the same signed
tokens it would get from your own identity provider. `phlo.yaml` gets `jwt`
authentication and the `oauth2-proxy`, `dex` and `gateway` services, and the
`admin` role goes to the generated account instead of `dev_user`. Use the local
account on a trusted development machine only; for a shared deployment,
configure your own identity provider as described in
[Secure the stack](secure-the-stack.md).

The browser goes to the local sign-in page first. Sign in as
`admin@phlo.localhost` with the password in `PHLO_SIGN_IN_PASSWORD` in
`.phlo/secrets/.env`:

```bash
grep PHLO_SIGN_IN_PASSWORD .phlo/secrets/.env
```

One sign-in covers every UI the gateway publishes on this machine: the API
on `4000`, Dagster on `10006`, the MinIO console on `10002`, and pgweb,
Grafana or Prometheus when you add them. The session lasts while you use it
at least once a week (`PHLO_SIGN_IN_SESSION_IDLE`, default `168h`).

Scripts send the identity provider's access token as
`Authorization: Bearer <token>`. Without one, the gateway answers `401`; a
browser is sent to the sign-in page instead. The `phlo` CLI signs in as the
local account by itself when it talks to these ports, for example in
`phlo status` and `phlo logs`.

Set `PHLO_SIGN_IN_EMAIL` in the `env:` block of `phlo.yaml` to sign in with
another address, and run `phlo services init --auth` again. Databases, the S3
API, Trino and Nessie are for programs, not browsers: they stay on loopback
with their own generated credentials and are not behind the gateway.

To add sign-in to a stack set up without it, add `--auth` to both the plan and
the apply of `phlo services upgrade`, or remove the `authentication` and `api`
sections from `phlo.yaml`, delete `.phlo/authorization/`, and run
`phlo services init --force --auth`. `phlo services upgrade` never adds or
removes sign-in by itself.
