### Added
- phlo-observatory: a page under Upgrades moves the lakehouse to a smaller or larger stack, shows first what would be different, and goes back
- phlo: `phlo migrate stacks` shows which stack a project is on and what moving to each of the others takes

### Changed
- phlo-observatory: Tools, Backups and Upgrades show their list and the picked entry side by side, and the address keeps what you picked
- phlo: moving a stack that runs Observatory to a puddle keeps Observatory
- phlo: a move builds all of the new stack's own images before it copies tables, so a build that fails no longer costs a copy

### Fixed
- phlo: when building an image fails, phlo shows what the failed step said instead of a piece of the Dockerfile
- phlo: SQL with a name that only DuckDB puts in quotes, such as the schema `default`, is no longer reported as not working on Trino
- phlo: `phlo services add --check` and `remove --check` write nothing at all, also in a project with TLS or a uv lockfile, and a failed `add` takes the certificates and build inputs it wrote away again
- phlo: `phlo services add --check` with `--profile` and a service that is not installed names the services of the profile too
- phlo: `phlo services add` no longer stops halfway when the containers cannot be inspected in time
- phlo: the Tools page opens a tool at the port that `phlo.yaml` gives it
