# Observatory assets

The user opens this checkout's Observatory in a browser, signed in as
loopback `dev_user`, and finds the ingestion asset / table on the Assets
page. Proof is the Assets heading and a row that names `dlt_events` or
`raw.events` after a real materialisation — not an empty fixture page.

## Sub-features

- `observatory-health` — `/healthz` returns `{"status":"ok"}`.
- `observatory-overview` — `/` shows heading `Overview`.
- `observatory-assets` — `/assets` shows heading `Assets` and the table
  named `Assets`.
- `observatory-asset-row` — the materialised asset is visible in that table.

## How to get to it (user POV)

- Open `http://127.0.0.1:$OBSERVATORY_PORT/` (port from `ports.json`).
- Development stacks sign the user in as `dev_user` on loopback; there is
  no password prompt.
- Primary navigation: link **Assets** (route `/assets`), or Overview `/`.
- Environment pill in the sidebar is the configured env (default
  `sandbox` after observatory-dev onboarding).

## Driving it with agent-browser

Preconditions:

- `verify-phlo doctor` reports `ok: true`, including `observatory_healthz`.
- Materialise `dlt_events` for `2025-01-15` first if the claim is
  "populated Assets". An empty Assets table on a fresh stack is a valid
  empty state; do not treat it as proof that ingestion worked.

Use a dedicated session name, for example `phlo-verify-<run-id>`.

- **Health.** `curl -sf "http://127.0.0.1:$OBSERVATORY_PORT/healthz"` →
  `{"status":"ok"}`. Save the body.
- **Open Overview.**
  `agent-browser --session <id> open "http://127.0.0.1:$OBSERVATORY_PORT/?env=sandbox"`
  then snapshot. Heading `Overview` is visible. Identity control
  `aria-label="Signed-in identity"` is present.
- **Open Assets.** Click the `Assets` navigation link
  (`aria-label="Primary navigation"`). URL path `/assets`. Heading
  `Assets`. Table `aria-label="Assets"`.
- **Filter (optional).** Textbox `aria-label="Filter assets"`; type
  `dlt_events` or `events`.
- **Proof.** Screenshot
  `evidence/<run-id>/observatory-assets.png` and ARIA snapshot
  `observatory-assets.aria.txt`. After materialise, the snapshot names
  `dlt_events` or `events`. A success toast without the row is not proof.
  Confirm independently with `phlo catalog tables`.

## Gotchas

- Proof must be against the Observatory **built from this checkout**
  (`packages/phlo-observatory`, Compose `build.context: source`). A
  running `ghcr.io/phlohouse/phlo-observatory:<release>` tag is not this
  feature. `verify-phlo doctor` `checkout_dev_runtime` must pass.
- Observatory and Phlo API are profile `api` services. Launch's
  `services init --dev --phlo-source` enables them and loopback
  `dev_user`. If `/healthz` never becomes `ok`, report that; do not skip
  to Dagster UI and call Observatory verified.
- pgweb and Superset are not started by Observatory onboarding. That
  does not block this feature; see the skill Gotchas for those
  third-party UIs.
- `agent-browser` is what this repo's acceptance scripts use. If it is
  not installed, install the version CI pins (`agent-browser@0.38.1`) or
  record the Observatory feature as blocked.
- Do not call internal `/api/observatory` legacy routes (removed on the
  0.20 line). Stay on the UI and `/api/v1/` if you must use HTTP.
- Credentials in identity menus are still secrets; crop them from
  screenshots.
