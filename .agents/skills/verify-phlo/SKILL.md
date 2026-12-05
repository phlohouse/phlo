---
name: verify-phlo
description: >-
  Prove this Phlo framework checkout by scaffolding an example lakehouse
  (csv-batch), building and starting it with services init --dev, and
  exercising user CLI paths end to end. Use when a change in this monorepo
  needs a running generated project rather than mocked unit tests.
---

# Verify this Phlo checkout

This repository is the **Phlo framework** (CLI, plugins, generated Compose,
Observatory). It is not a lakehouse. The skill's job is to take **this
checkout's code**, scaffold or reuse an **example project**, and run that
project end to end so a framework change is proved on a generated stack
rather than on mocks or previously published images.

The default example is the `csv-batch` init template (same seed as
quickstart). Mission Control (`scripts/observatory_demo.py`) is a heavier
source-build path that needs a native transform binary; do not use it
unless the change is that example.

Interview summary (re-check if the repo moved):

- **Surface (primary):** `phlo` CLI against a generated project (`init`,
  `services`, `materialize`, `catalog`, `trino`, `doctor`).
- **Other surfaces:** Observatory web UI; Phlo API; Dagster UI.
- **Run (framework developer path):** the bundled-stack harness, Dagster
  README, and Mission Control README all use
  `phlo services init --dev --phlo-source <repo>` then
  `phlo services start --build`. `--dev` bind-mounts this checkout at
  `/opt/phlo-dev` for Python `phlo_dev` services (Dagster, Phlo API),
  drops published **first-party** image pins (including Observatory,
  whose plugin `build.context` is `source`), and sets `PHLO_DEV_MODE`.
  The portable `.phlo/docker-compose.yml` still records the release tag;
  `.phlo/overrides/compose.host.yaml` blanks `image` so `start --build`
  builds the plugin Dockerfile from this checkout. Do not launch against
  a running `ghcr.io/phlohouse/phlo-{dagster,api,observatory}:<release>`
  container. Third-party plugin images stay upstream (see
  [Plugin images](#plugin-images)).
- **Drive:** CLI, `phlo doctor --json`, curl `/health` and `/healthz`,
  `agent-browser` for Observatory. Prefer CLI for core proofs.
- **Observe:** CLI argv/stdout/stderr/exit, catalog JSON, Trino CSV,
  HTTP JSON, Observatory screenshots. Never copy `.phlo/secrets/.env`.
- **Isolate:** Compose project name is the directory from `phlo init`.
  Default host ports collide. Two instances need distinct names and
  ports. Never drive a stack this run did not start.

Read [features/README.md](features/README.md) before picking a journey.

## Launch

Helper (preferred):

```bash
.agents/skills/verify-phlo/helpers/verify-phlo launch
```

On a laptop with Docker Desktop or OrbStack, that command is enough:
Launch probes a disposable user-bridge container against PyPI and leaves
host sysctl/iptables/`gai.conf` unchanged when the probe succeeds.
`--nested-docker` forces the workaround; `--no-nested-docker` skips it.
See [Troubleshooting: nested Docker](#troubleshooting-nested-docker-and-cloud-vms).

What it does, from an empty data dir:

1. Requires Docker Compose v2 and `uv` on `PATH`. Applies host NAT /
   IPv4 `gai.conf` only when the user-bridge PyPI probe fails (or when
   `--nested-docker` is set). The probe is recorded in
   `evidence/<run-id>/nested-docker.json`.
2. Runs `uv sync --locked` at the repository root so
   `.venv/bin/python -m phlo.cli.main` is **this checkout**.
3. Creates `/tmp/phlo-verify-<run-id>/` and
   `phlo init <that-dir> --template csv-batch`. Seed data is
   `data/events.csv` (`id,name,value` / `1,alpha,10` / `2,beta,20`) plus
   `workflows/ingestion/csv/events.py` (`dlt_events`). Then `uv lock` in
   that project (host network) so `services init` can stage lock metadata
   and image builds set `PHLO_UV_LOCKED`. The generated `pyproject.toml`
   stays in place.
4. In the new project:
   `phlo services init --dev --phlo-source <repo-root>`.
   That enables Observatory + Phlo API and loopback `dev_user` (admin),
   mounts this checkout, and stages lock metadata for image builds.
5. Writes unique host ports into `.phlo/overrides/.env`.
6. Runs `phlo services start --build` and waits until start prints
   `Phlo infrastructure started.` **and** these readiness signals:
   - Dagster HTTP `200` at `http://127.0.0.1:$DAGSTER_PORT/`
   - Observatory `GET /healthz` JSON `{"status":"ok"}`
   - `phlo doctor --json` with `summary.fail == 0` except
     `live.services` naming only `pgweb` and `superset` (see
     [Gotchas: pgweb and Superset](#gotchas-pgweb-and-superset))
   - Dagster and Phlo API have `PHLO_DEV_MODE=true` and mount
     `/opt/phlo-dev`; Observatory is **not** a published
     `ghcr.io/phlohouse/phlo-observatory:<release>` tag (Compose built
     `packages/phlo-observatory`)

Manual equivalent:

```bash
uv sync --locked
RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)-manual"
PROJECT="/tmp/phlo-verify-${RUN_ID}"
REPO=<absolute-path-to-this-checkout>
"$REPO/.venv/bin/python" -m phlo.cli.main init "$PROJECT" --template csv-batch
cd "$PROJECT"
uv lock
"$REPO/.venv/bin/python" -m phlo.cli.main services init --dev --phlo-source "$REPO"
# then remap ports in .phlo/overrides/.env, then:
"$REPO/.venv/bin/python" -m phlo.cli.main services start --build
"$REPO/.venv/bin/python" -m phlo.cli.main doctor --json
```

Ready means doctor reports zero unexpected failures, Dagster answers
HTTP 200, Observatory `/healthz` is `ok`, and first-party containers
are **dev builds of this checkout**, not released `phlo-*` tags. A
container `healthy` flag during Postgres init is not enough.

Host Node.js 24 is required only for Observatory **frontend unit** work
(`make setup-js`). The running Observatory is the image Compose built
from `packages/phlo-observatory` for this project.

State: `.agents/skills/verify-phlo/.run/current.json` (gitignored).
Evidence: `.agents/skills/verify-phlo/evidence/<run-id>/` (gitignored).

Teardown is [Cleanup](#cleanup). If launch fails part-way, run cleanup
for that run-id so ports and containers are not stranded.

## Plugin images

`--dev --build` is for **this repo's first-party runtimes**. Plugin
packages that only wrap an upstream image are not rebuilt from checkout
source; treating them as unpublished Phlo images is a false gap.

| Compose service | Plugin package | What runs |
| --- | --- | --- |
| `dagster`, `dagster-code`, `dagster-daemon` | `packages/phlo-dagster` | First-party. `--dev` drops the published `phlo-dagster` tag, builds the generated Dockerfile, mounts this checkout at `/opt/phlo-dev`. |
| `phlo-api` | `packages/phlo-api` | First-party. Same `phlo_dev` mount and generated Dockerfile. |
| `observatory` | `packages/phlo-observatory` | First-party UI. `build.context: source` points at the plugin tree. `--dev` drops `ghcr.io/phlohouse/phlo-observatory:<release>` so Compose builds that Dockerfile. |
| `minio` | `packages/phlo-minio` | **Third-party (upstream MinIO).** The plugin Dockerfile vendors a pinned MinIO/mc release from `github.com/minio/minio`; it is not Phlo application code. Dev stacks may use the published `phlo-minio` wrapper image. Do not treat that tag as a checkout-source gap. |
| `postgres` | `packages/phlo-postgres` | Third-party `postgres` image. |
| `nessie` | `packages/phlo-nessie` | Third-party `ghcr.io/projectnessie/nessie`. |
| `trino` | `packages/phlo-trino` | Third-party `trinodb/trino`. |
| `pgweb` | `packages/phlo-pgweb` | Third-party `sosedoff/pgweb`. |
| `superset` | `packages/phlo-superset` | Third-party `apache/superset`. |

## Gotchas: pgweb and Superset

csv-batch **does** generate `pgweb` and `superset` (`default: true` in
those plugins). They are not missing from the template.

This skill's Launch path runs `services init --dev`, which enables
Observatory. `phlo services start` then uses Observatory onboarding:
`prepare_observatory_start` narrows Compose `up` to `observatory`,
`dagster`, `dagster-daemon`, `nessie`, plus `services.enabled`, and
their `depends_on` (postgres, minio, trino, phlo-api). **pgweb and
Superset are omitted on purpose** on that path. `phlo doctor`
`live.services` may still name them because they remain in
`docker-compose.yml`. That is expected, not a csv-batch start failure.

They do start on the ordinary path: any generated project **without**
`services.observatory.enabled`, then `phlo services start` (no service
filter). csv-batch is that template if you skip Observatory onboarding
(`services init` without enabling Observatory). On this skill's stack
you can also start them explicitly:

```bash
.agents/skills/verify-phlo/helpers/verify-phlo cli --log-name pgweb-start -- \
  services start --service pgweb --service superset
```

Do not treat “not in the onboarding start list” as “cannot start”.

## Doctor

```bash
.agents/skills/verify-phlo/helpers/verify-phlo doctor
```

Read-only. Exit 0 only when every check is ok. It records
`evidence/<run-id>/doctor.json` and checks:

- Repo `.venv/bin/python` exists (this checkout).
- `phlo doctor --json` from the recorded project dir: `summary.fail == 0`,
  except `live.services` naming only `pgweb` and/or `superset` (see
  [Gotchas: pgweb and Superset](#gotchas-pgweb-and-superset)).
- `phlo services status --json` lists `postgres`, `minio`, `nessie`,
  `trino`, `dagster`.
- `docker ps` containers carry
  `com.docker.compose.project=<recorded compose project>`.
- Dagster HTTP 200, Observatory `/healthz` `ok`, API `/health` `healthy`.
- Checkout runtime: Dagster and Phlo API have `PHLO_DEV_MODE=true` and
  `/opt/phlo-dev`. Observatory, Dagster, and Phlo API must not be a
  published `ghcr.io/phlohouse/phlo-{observatory,dagster,api}:<release>`
  tag. MinIO may still be `ghcr.io/phlohouse/phlo-minio:<release>`
  (upstream MinIO; not a gap).

Run doctor first whenever anything looks off. If it fails, do not drive.

## Drive

Always `doctor` first. Drive through the helper so cwd, interpreter, and
logs stay bound to the run:

```bash
.agents/skills/verify-phlo/helpers/verify-phlo cli -- <phlo-args>
# examples
.agents/skills/verify-phlo/helpers/verify-phlo cli --log-name materialize -- \
  materialize dlt_events --partition 2025-01-15
.agents/skills/verify-phlo/helpers/verify-phlo cli --log-name catalog -- \
  catalog tables --format json --ref main
.agents/skills/verify-phlo/helpers/verify-phlo cli --log-name trino -- \
  trino query --catalog iceberg "SELECT event_id, name, value FROM raw.events"
.agents/skills/verify-phlo/helpers/verify-phlo cli --log-name dry-run -- \
  materialize dlt_events --partition 2025-01-15 --dry-run --json
```

Stable CLI handles (do not invent flags):

| User action | Command |
| --- | --- |
| List templates | `phlo init --list-templates` |
| Diagnose | `phlo doctor --json` |
| Service table | `phlo services status` |
| Ports | `phlo services ports --json` |
| Materialise CSV day | `phlo materialize dlt_events --partition 2025-01-15` |
| Plan without running | `phlo materialize dlt_events --partition 2025-01-15 --dry-run --json` |
| List tables | `phlo catalog tables --format json --ref main` |
| Describe table | `phlo catalog describe raw.events --ref main` |
| Query rows | `phlo trino query --catalog iceberg "SELECT event_id, name, value FROM raw.events"` |

Partition `2025-01-15` is the csv-batch seed. Daily partitions reject
**today**; do not substitute the current date.

Observatory (secondary). Base URL
`http://127.0.0.1:$OBSERVATORY_PORT/` (loopback `dev_user`, no password).
Stable routes from `nav-items.tsx`: `/` Overview, `/assets` Assets,
`/pipelines` Pipelines, `/query` Query, `/branches` Branches,
`/settings` Settings. Assets page: heading `Assets`, table
`aria-label="Assets"`, filter `aria-label="Filter assets"`. Drive with
`agent-browser` (pinned in CI as `agent-browser@0.38.1`); snapshot ARIA
and screenshot. Sidebar: `aria-label="Primary navigation"`, identity
`aria-label="Signed-in identity"`.

Dagster UI is `http://127.0.0.1:$DAGSTER_PORT/` (asset `dlt_events`). CLI
materialise is the user-facing default; the UI is an alternate entry.

Feature recipes: [features/](features/).

## Evidence

Write under `.agents/skills/verify-phlo/evidence/<run-id>/` (created by
launch). Keep secrets out: never copy `.phlo/secrets/.env` or
`phlo secrets export` into evidence.

Minimum for a proof:

- Launch log, `ports.json`, doctor JSON (before the action).
- The **action**: full CLI argv, stdout, stderr, exit code (helper
  `--log-name`).
- The **resulting state** from a second user-facing read (catalog JSON,
  Trino rows, Observatory ARIA/screenshot, Dagster asset colour).
- Side effects: `raw.events` exists only after a real materialise; dry-run
  must **not** create it (compare catalog before/after).
- Cleanup marker `cleanup-survived.txt` after teardown.

Proof standards:

- Use the real user path (`phlo materialize`, Observatory nav, Trino
  query). Do not poke Dagster GraphQL internals, test-only endpoints, or
  Python setters to mark an asset done.
- Capture action **and** result, not only the final screen.
- Verify side effects (catalog table, query rows, files under `.phlo/`
  other than secrets).
- Mock only at production boundaries already isolated (do not stub Docker
  or Dagster for this skill).
- `--dry-run` on `phlo materialize` must print a planned command / JSON
  `status: planned` and leave `phlo catalog tables` unchanged. Confirm by
  listing the catalog, not by trusting the flag name.
- A framework proof of ingestion is a **real** materialisation: `raw.events`
  present (or Trino rows). Dry-run alone does not prove the checkout's
  write path.

## Cleanup

```bash
.agents/skills/verify-phlo/helpers/verify-phlo cleanup
```

Stops **this run's** Compose project with `phlo services stop --volumes`
from the recorded project directory, then deletes that project directory
if launch created it. It does **not** `pkill phlo`, `docker kill` by image
name, or stop containers that lack this run's
`com.docker.compose.project` label. If containers remain, it refuses and
leaves them for inspection.

Evidence stays in `evidence/<run-id>/`. After cleanup, that directory must
still exist (the helper writes `cleanup-survived.txt`).

## Helpers

All of these are executable. Run them from any cwd; they locate the repo
through their own path.

```bash
.agents/skills/verify-phlo/helpers/verify-phlo launch
.agents/skills/verify-phlo/helpers/verify-phlo doctor
.agents/skills/verify-phlo/helpers/verify-phlo cli -- materialize dlt_events --partition 2025-01-15
.agents/skills/verify-phlo/helpers/verify-phlo cleanup
```

Optional: `--run-id <id>` if several runs exist; default is
`.run/current.json`. Launch auto-detects nested-Docker NAT; override
with `--nested-docker` or `--no-nested-docker` (see Troubleshooting).

Maintenance of this map: `/maintain-verification-skill`.

## Troubleshooting: nested Docker and cloud VMs

Launch **auto-detects** this. Default `verify-phlo launch` (no flags):

1. Creates a temporary user-defined Docker bridge, reads its subnet, and
   `wget`s `https://pypi.org/simple/pip/` from `alpine:3.24.1` on that
   network (8s timeout).
2. Lists `iptables` and `iptables-legacy` `POSTROUTING` MASQUERADE
   sources. Nested Docker is detected when the probe subnet is
   masqueraded in nft **but not** in iptables-legacy, while legacy still
   has other Docker NAT rules (forwarded packets hit the empty legacy
   table).

It does **not** look at hostnames, cloud metadata, or “are we in CI?”.

- Docker Desktop / OrbStack (not Linux) or a unified iptables host
  where the probe succeeds: **no-op**. No sysctl, no extra NAT, no
  `gai.conf`.
- Probe fails or NAT tables are split: apply the workaround
  (idempotent: existing MASQUERADE and matching sysctl values are left
  alone), mount IPv4-first `gai.conf` into Dagster/API, and log
  `nested-docker: applying host NAT/gai.conf (source=probe; …)`.
- `--nested-docker` forces apply; `--no-nested-docker` forces skip.
  Evidence: `nested-docker.json`.

Do not copy those sysctls into `services init`. They are a host
networking workaround, not a Phlo product default.
