### Changed
- development: move `CONTRIBUTING.md`, `SECURITY.md` and `renovate.json` into `.github/`,
  the release procedure and the contributor agreement into `docs/contributing/`, and the
  spelling settings into `pyproject.toml`

### Removed
- development: remove the dev container, which started from a Python version that phlo does
  not support, and the SQL lint check of a root `dbt/` folder that no longer exists
