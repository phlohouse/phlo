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
  `/opt/phlo-dev`, drops published service image pins so Compose **builds
  the generated Dockerfiles**, and sets `PHLO_DEV_MODE`. That is how the
  running containers execute **current** framework code. Do not launch
  against tagged `ghcr.io/phlohouse/*` images from an older release.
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

What it does, from an empty data dir:

1. Requires Docker Compose v2 and `uv` on `PATH`. On Linux the helper
   also keeps Compose east-west traffic working
   (`net.bridge.bridge-nf-call-iptables=0`), MASQUERADEs user-bridge
   ranges in iptables-legacy when nft/legacy are split, and prefers IPv4
   inside Dagster/API (`gai.conf`). That is host Docker networking, not
   a framework skip.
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
   - `phlo doctor --json` with `summary.fail == 0` (see Doctor for the
     optional preview-service exception)
   - Dagster containers have `PHLO_DEV_MODE=true` and mount `/opt/phlo-dev`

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
HTTP 200, and the stack is a **dev build of this checkout**, not a
released image tag. A container `healthy` flag during Postgres init is
not enough.

State: `.agents/skills/verify-phlo/.run/current.json` (gitignored).
Evidence: `.agents/skills/verify-phlo/evidence/<run-id>/` (gitignored).

Teardown is [Cleanup](#cleanup). If launch fails part-way, run cleanup
for that run-id so ports and containers are not stranded.

Host Node.js 24 is required only for Observatory **frontend unit** work
(`make setup-js`). The running Observatory is the container image built
for this project.

## Doctor

```bash
.agents/skills/verify-phlo/helpers/verify-phlo doctor
```

Read-only. Exit 0 only when every check is ok. It records
`evidence/<run-id>/doctor.json` and checks:

- Repo `.venv/bin/python` exists (this checkout).
- `phlo doctor --json` from the recorded project dir: `summary.fail == 0`,
  except `live.services` naming only `pgweb`, `superset`, or `trino-preview`
  (generated into Compose but not started by csv-batch `services start`).
- `phlo services status --json` lists `postgres`, `minio`, `nessie`,
  `trino`, `dagster`.
- `docker ps` containers carry
  `com.docker.compose.project=<recorded compose project>`.
- Dagster HTTP 200, Observatory `/healthz` `ok`, API `/health` `healthy`.
- Checkout runtime: Dagster-family containers have `PHLO_DEV_MODE=true`
  and a bind mount at `/opt/phlo-dev`. Fail if they are running a
  published `ghcr.io/phlohouse/phlo-dagster:<release>` tag without that
  mount.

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
`.run/current.json`.

Maintenance of this map: `/maintain-verification-skill`.
