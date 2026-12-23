### Added
- phlo: `phlo services add observatory` gives a puddle its Observatory without Docker. The web server, the
  API, PostgreSQL and the worker run as processes on this machine, and `phlo services` starts, stops and
  shows them. New puddles are set up for it; in an older one, set `infrastructure.container_backend: none`
  in `phlo.yaml` first
- phlo: `infrastructure.container_backend: none` runs a project's services as processes. A package takes
  part through the `dev` section of its service manifest
- phlo-postgres: the `native` extra brings the PostgreSQL server as a Python package
- phlo-observatory: the published package carries the built web server, and the `native` extra brings Node.js
- phlo-api: `PHLO_API_DB_URL` names the database for the API's own records when run evidence is kept elsewhere

### Fixed
- phlo: image builds no longer read the project's tables, database, credentials and logs from `.phlo`
- phlo: a service started as a process is refused when another program uses its port, and is no longer
  waited for after it has ended
- phlo-dlt: projects and users on the same machine no longer share one temporary folder for the files of a
  load, which could fail with "Permission denied" or mix the files of two projects with the same table
