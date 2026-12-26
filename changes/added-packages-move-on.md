### Fixed
- phlo: a package that `phlo services add` or `phlo plugin install` adds to a project is no longer pinned to one version in `pyproject.toml`; the lock holds the exact version. The pin stopped an update of a project whose phlo comes from GitHub, and kept the package behind in others
