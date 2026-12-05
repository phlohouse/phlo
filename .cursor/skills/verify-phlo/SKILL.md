---
name: verify-phlo
description: >-
  Drive a real Phlo lakehouse (CLI first, Observatory web UI and HTTP API
  second) the way a user does. Use when proving behaviour against a running
  stack, not mocked unit tests: launch a disposable csv-batch project from
  this checkout, doctor it, exercise a mapped feature, capture evidence, and
  tear down only what this run started.
---

# Verify Phlo

Phlo is a plug-and-play Python lakehouse. Users author decorated workflows,
generate a Docker Compose stack with `phlo services`, and operate it through
the `phlo` CLI. Observatory (web) and the Phlo API sit behind that stack.
This skill proves behaviour on a **running** instance created from **this
checkout**, not on PyPI wheels and not through pytest fakes.

Interview summary (re-check if the repo moved):

- **Surface (primary):** `phlo` CLI in a generated project (`phlo init`,
  `phlo services`, `phlo materialize`, `phlo catalog`, `phlo trino`,
  `phlo doctor`).
- **Other surfaces:** Observatory at `/` (Overview, Assets, Pipelines, …);
  Phlo API (`/health`, `/api/v1/…`); Dagster UI on the Dagster port.
- **Run:** documented path is `phlo init <dir> --template csv-batch`,
  `uv sync`, `phlo services init`, `phlo services start`, `phlo doctor`.
  From this monorepo, skip the generated project's `uv sync` (it would pull
  PyPI) and run the CLI from the repo virtualenv. Default launch uses the
  service images declared by this checkout. `PHLO_VERIFY_DEV=1` adds
  `phlo services init --dev --phlo-source <repo>` so containers bind-mount
  local packages; that needs PyPI from inside Docker.
- **Drive:** existing harnesses are the CLI, `phlo doctor --json`,
  `phlo services status --json`, curl-able `/health` and `/healthz`, and
  `agent-browser` (used by Observatory acceptance scripts). There is no
  Playwright suite. Prefer CLI for core lakehouse proofs.
- **Observe:** CLI stdout/stderr/exit codes, JSON doctor/status, HTTP JSON
  bodies, catalog listings, Trino CSV, Observatory screenshots/ARIA via
  `agent-browser`, Compose logs. Do not copy `.phlo/secrets/.env`.
- **Isolate:** Compose project name is the `name` in `phlo.yaml` (directory
  name after `phlo init`). Default host ports collide
  (`POSTGRES_PORT` 10000, MinIO 10001/10002, Nessie 10003, Trino 10005,
  Dagster 10006, Observatory 3001, API 4000). Two instances **can** run
  side by side only when names and host ports differ. Never drive a stack
  this run did not start.

Read [features/README.md](features/README.md) before picking a journey.

## Launch

Helper (preferred):

```bash
.cursor/skills/verify-phlo/helpers/verify-phlo launch
```

What it does, from an empty data dir:

1. Requires Docker Compose v2 (`docker info` and `docker compose version`)
   and `uv` on `PATH`.
2. Runs `uv sync --locked` at the repository root so
   `.venv/bin/python -m phlo.cli.main` is this checkout.
3. Creates `/tmp/phlo-verify-<run-id>/` and
   `phlo init <that-dir> --template csv-batch`. Seed data is
   `data/events.csv` (`id,name,value` / `1,alpha,10` / `2,beta,20`) plus
   `workflows/ingestion/csv/events.py` (`dlt_events` asset). The helper
   then moves `pyproject.toml` aside and writes
   `.phlo/overrides/compose.yaml` so Dagster containers prepend this
   checkout's `phlo` and `phlo-dagster` sources on PYTHONPATH (verification
   scaffolding: the host CLI may call modules the tagged image does not
   ship; `--dev` is the supported alternative when containers can reach
   PyPI).
4. In the new project: `phlo services init` (or `PHLO_VERIFY_DEV=1` for
   `--dev --phlo-source <repo>`). Development onboarding enables
   Observatory + Phlo API and signs in as loopback `dev_user` (admin).
   Secrets are generated into `.phlo/secrets/.env` (gitignored; no default
   passwords).
5. Writes unique host ports into `.phlo/overrides/.env`.
6. Runs `phlo services start` and waits until start prints
   `Phlo infrastructure started.` **and** these readiness signals (usable,
   not merely a listening port):
   - Dagster HTTP `200` at `http://127.0.0.1:$DAGSTER_PORT/`
   - Observatory `GET /healthz` JSON `{"status":"ok"}`
   - `phlo doctor --json` with `summary.fail == 0`

Manual equivalent (same invariants):

```bash
uv sync --locked
RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)-manual"
PROJECT="/tmp/phlo-verify-${RUN_ID}"
uv run --locked python -m phlo.cli.main init "$PROJECT" --template csv-batch
cd "$PROJECT"
# Use the repo interpreter, not `uv sync` in the generated project.
REPO=<absolute-path-to-this-checkout>
"$REPO/.venv/bin/python" -m phlo.cli.main services init
# then remap ports in .phlo/overrides/.env, then:
"$REPO/.venv/bin/python" -m phlo.cli.main services start
"$REPO/.venv/bin/python" -m phlo.cli.main doctor --json
```

Ready means `phlo doctor` reports zero failures **and** Dagster answers
HTTP 200. A container `healthy` flag during Postgres init is not enough
(the Postgres healthcheck is TCP `pg_isready`; doctor still waits on the
generated long-running services).

State: `.cursor/skills/verify-phlo/.run/current.json` (gitignored).
Evidence: `.cursor/skills/verify-phlo/evidence/<run-id>/` (gitignored).

Teardown is [Cleanup](#cleanup). If launch fails part-way, run cleanup for
that run-id so ports and containers are not stranded.

Host Node.js 24 is required only for Observatory **frontend unit** work in
this repo (`make setup-js`). The running Observatory is the container
image; host Node version does not gate CLI proofs.

If Compose services cannot reach each other, Docker bridge forwarding is
broken (common when `net.bridge.bridge-nf-call-iptables=1` fights nft).
Fix the host firewall/bridge; do not disable Compose networking.

## Doctor

```bash
.cursor/skills/verify-phlo/helpers/verify-phlo doctor
```

Read-only. Exit 0 only when every check is ok. It records
`evidence/<run-id>/doctor.json` and checks:

- Repo `.venv/bin/python` exists (this checkout, not an unrelated install).
- `phlo doctor --json` from the recorded project dir: `summary.fail == 0`,
  except `live.services` naming only `pgweb`, `superset`, or `trino-preview`
  (generated into Compose but not started by csv-batch `services start`).
- `phlo services status --json` lists `postgres`, `minio`, `nessie`,
  `trino`, `dagster`.
- `docker ps` containers carry
  `com.docker.compose.project=<recorded compose project>` — the ports are
  ours, not a neighbour's stack on the default 10000-range.
- Dagster HTTP 200, Observatory `/healthz` `ok`, API `/health` `healthy`.

Run doctor first whenever anything looks off. If it fails, do not drive.

## Drive

Always `doctor` first. Drive through the helper so cwd, interpreter, and
logs stay bound to the run:

```bash
.cursor/skills/verify-phlo/helpers/verify-phlo cli -- <phlo-args>
# examples
.cursor/skills/verify-phlo/helpers/verify-phlo cli --log-name materialize -- \
  materialize dlt_events --partition 2025-01-15
.cursor/skills/verify-phlo/helpers/verify-phlo cli --log-name catalog -- \
  catalog tables --format json --ref main
.cursor/skills/verify-phlo/helpers/verify-phlo cli --log-name trino -- \
  trino query --catalog iceberg "SELECT event_id, name, value FROM raw.events"
.cursor/skills/verify-phlo/helpers/verify-phlo cli --log-name dry-run -- \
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

Write under `.cursor/skills/verify-phlo/evidence/<run-id>/` (created by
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

## Cleanup

```bash
.cursor/skills/verify-phlo/helpers/verify-phlo cleanup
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
.cursor/skills/verify-phlo/helpers/verify-phlo launch
.cursor/skills/verify-phlo/helpers/verify-phlo doctor
.cursor/skills/verify-phlo/helpers/verify-phlo cli -- materialize dlt_events --partition 2025-01-15
.cursor/skills/verify-phlo/helpers/verify-phlo cleanup
```

Optional: `--run-id <id>` if several runs exist; default is
`.run/current.json`.

Maintenance of this map: `/maintain-verification-skill`.
