### Fixed

- phlo-trino: the wheel now ships the `tls/` folder, so `phlo services init --tls` and `--query-auth` work from a PyPI install (#1537). A test now checks that every `source:` file in every package's service definitions, overlays included, is matched by that package's package data.
- phlo: a service file missing from an installed package now stops `phlo services init` with the package and file named, instead of being skipped with a log line.
