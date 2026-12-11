### Added
- phlo-catalog-plugin: `phlo catalogue sync` and the pipeline hook describe each table from the project's asset declarations (the `asset` capability): description, owner, consumers, SLA, layer, retention, dbt column docs, `pii` columns (classification `pii`, tag `pii:<action>`), column masks from `access_policies` and declared upstream assets
- phlo-catalog-plugin: the Observatory catalogue edits a column's classification and tags, and shows the owner and layer declared in code
- phlo-catalog-plugin: a live test runs the catalogue in a fresh lakehouse in the nightly live-packages lane

### Changed
- phlo-catalog-plugin: the pipeline hook sends each run's events as one batch, logs the events the catalogue could not apply, and sends lineage as the full upstream set of each table, so an input a model stops reading leaves the catalogue
- phlo-catalog-plugin: requires phlo-catalog with partial pushes (a field left out keeps its stored value) and metadata schema step 2 (column tags and classification set by people)

### Security
- phlo-catalog-plugin: the catalogue follows the lakehouse's sign-in: with `phlo services init --auth` (or any sign-in provider) it runs hardened, trusting the same identity provider, and stays open otherwise; `PHLO_CATALOG_AUTH_MODE` still sets it explicitly
- phlo-catalog-plugin: `phlo services init` generates `PHLO_CATALOG_INGEST_TOKEN` and `PHLO_CATALOG_PROXY_KEY` (both rotatable with `phlo secrets rotate`); the catalogue accepts pushes only with the token in hardened mode
- phlo-api: the `/api/v1/catalog` proxy no longer forwards the caller's credentials; it signs a 60-second token naming the caller and the action phlo allowed, so the catalogue records who changed what
- phlo: the data catalogue has its own RBAC actions, `data_catalog.read` and `data_catalog.edit`, instead of sharing Nessie's `catalog.read` and `catalog.manage`
