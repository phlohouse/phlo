### Added
- phlo-api: opt-in durable API audit with `api.audit: true` in phlo.yaml, in any mode. Every access denial and every permitted change is sealed into the metadata audit log, and a permitted change whose record cannot be written is refused with `503`. `phlo services init` generates `PHLO_AUDIT_HMAC_KEY`.
- release: the golden path demonstrates the API's `401`, `403` (with its audit record) and `503` responses, and the Observatory acceptance visits `/reports`.

### Changed
- phlo: maintenance plans expire one hour after they are made, and their confirmation token is a digest of the whole plan. Apply refuses an expired, edited or expiry-less plan.
- phlo: the production preflight audit-key check follows `api.audit` or regulated mode, not whether a key happens to be set.

### Fixed
- phlo: regulated mode now writes API audit to a durable sink; before, it had none, so permitted API changes could not satisfy their durable-audit requirement.
- phlo: the local Observatory development identity (`--observatory-dev`) can read durable run reports, so `/reports` shows them instead of `403`.
- phlo: backup and restore leave `.local` tool state (such as uv's credentials store a root container wrote under `.phlo/dagster`) in place, like `.cache`, so `phlo upgrade rollback` no longer stops on a file the operator cannot remove.
- phlo: telemetry no longer deadlocks when observe-core logs a warning while it starts, such as when it cannot create its spool folder. `phlo materialize` run inside the dagster container with a root-owned home hung before launching the run.
