### Fixed
- phlo: `phlo upgrade plan --released` also takes out a package source that has a table of its own in `pyproject.toml`, and its token is refused when the plan was made without `--released`
