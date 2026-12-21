### Fixed
- ci: the nightly and release rehearsal issues now close themselves when a scheduled run, or a manual run on main, is green, and the arm64 smoke issue closes when the arm64 smoke passes in a later release promotion, instead of staying open until closed by hand
- phlo-api: a notebook kernel that takes longer than a second to start (a busy or slow host) is no longer reported as dead; the gateway waits while the kernel process is still running and reports a failure only once it has exited or the start timeout passes
- renovate: the pin that keeps CI's Python on the supported version now matches setup-python's `python-version`, so the weekly update no longer moves it to an unsupported Python

### Security
- phlo: hold orjson below 3.12 in the phlo workspace lock, every example lakehouse and the `pyproject.toml` that `phlo init` writes for new projects (a `[tool.uv] constraint-dependencies` line the project can drop), since 3.12.0 and later add PYSEC-2026-4404 (heap overflow in `dumps`) and no fixed release exists yet
- ci: the introduced dependency risk check no longer blocks moving a package to a version with the same or fewer known advisories in the same lockfile when the new version replaces the old one outright (such as a patch release of a line with no fix yet); a version with any advisory the old one lacked still blocks
