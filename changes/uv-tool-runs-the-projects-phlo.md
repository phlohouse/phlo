### Added
- cli: after `uv tool install "phlo[puddle]"`, `phlo` in a project runs the project's own phlo,
  and installs the project's packages first if they are missing. You no longer need `uv run` or an
  activated `.venv`
