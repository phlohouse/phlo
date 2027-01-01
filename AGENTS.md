# Repository guidance

Run `make setup` before repository-wide checks. Run `make check` for the
baseline and use the [verification matrix](docs/contributing/verification-matrix.md)
to select focused and broader checks for each changed surface.

Use the root [Makefile](Makefile) for canonical commands. Python type-check
scope and rule settings live in [pyproject.toml](pyproject.toml); complexity
thresholds, suppression rationale rules (`# reason:`), commit-identity rules,
and exceptions are documented in [CONTRIBUTING.md](.github/CONTRIBUTING.md).
The verification matrix describes checks that `make check` does not cover.

Read the matching section before these kinds of work:

- Observatory pages: [Observatory in the browser](docs/contributing/verification-matrix.md#observatory-in-the-browser)
- Package contents, entry points or extras: [Installed packages](docs/contributing/verification-matrix.md#installed-packages)
- Core exports, provider contracts or service manifests: [Changing a plugin contract](.github/CONTRIBUTING.md#changing-a-plugin-contract)
- Writing, merging or deleting tests: [Testing standards](.github/CONTRIBUTING.md#testing-standards)
- Speed, memory or a new cache: [Measuring performance](.github/CONTRIBUTING.md#measuring-performance)
- Rewriting or moving docs: [Documentation](.github/CONTRIBUTING.md#documentation)
- Whether a version is really released: [Verify a published release](docs/contributing/releasing.md#verify-a-published-release)
