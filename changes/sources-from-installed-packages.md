### Changed
- phlo-observatory: build the Add a source options from the source kinds that installed ingestion packages declare, and remove the hard-coded tiles (lab systems, databases, folders, email) that could not be used
- phlo-sling: name the replication source fields `table_name` and `unique_key` like every other source kind (`target_table` and `primary_key` are still accepted)
- phlo: the API image gets an extra for every installed ingestion provider it has one for (`sling`), so installing phlo-sling adds its source kind to the Sources page

### Added
- phlo-api: `GET /api/v1/authoring/source-kinds` lists the source kinds the installed packages can add
- phlo-dlt: declare the reviewed CSV upload as a source kind, so the upload option appears only when a package provides it

### Fixed
- phlo: creating a source from Observatory works in a fresh lakehouse. The local development user may write source files into its own project, and the API mounts `workflows/ingestion`, `workflows/schemas` and `tests` writable (the rest of the project stays read-only)
- phlo-api: development mode runs the workspace phlo-pandera, so created source files are validated
- phlo-dlt: the REST API scaffold no longer fails when the project's `pyproject.toml` is read-only, and counts packages a `phlo[...]` extra already brings in
- phlo-sling: generated assets pass `update_key` (incremental replication failed to load without it), and incremental mode without one is refused before any file is written
- phlo-observatory: only the files a provider names are validated after creating a source, instead of every Python file under `workflows/`

### Security
- phlo-dlt: refuse REST API base URLs that carry credentials, query parameters or fragments when writing workflow files
- phlo-sling: write people's values into generated workflows as Python string literals and YAML instead of splicing them into code
