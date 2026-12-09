### Changed
- phlo-observatory: build the Add a source options from the source kinds that installed ingestion packages declare, and remove the hard-coded tiles (lab systems, databases, folders, email) that could not be used
- phlo-sling: name the replication source fields `table_name` and `unique_key` like every other source kind (`target_table` and `primary_key` are still accepted)

### Added
- phlo-api: `GET /api/v1/authoring/source-kinds` lists the source kinds the installed packages can add
- phlo-dlt: declare the reviewed CSV upload as a source kind, so the upload option appears only when a package provides it

### Security
- phlo-dlt: refuse REST API base URLs that carry credentials, query parameters or fragments when writing workflow files
