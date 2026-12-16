### Fixed

- `phlo services init` on an existing project no longer says it created
  `.phlo/docker-compose.yml` when it kept the shared file. When phlo.yaml (or a
  newer phlo) now generates a different one, it says so and names
  `phlo services init --force` (or `phlo upgrade plan`). The guide for
  `query_auth.users` now says `--force`.
