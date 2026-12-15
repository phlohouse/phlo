### Fixed
- phlo: a failed `phlo services start --build` in a project with TLS on no longer
  says Trino's generated files are stale and should be refreshed with
  `phlo services init --force`; the check now compares with the files the
  project's settings generate (TLS variants, backup overlays, generated content)
