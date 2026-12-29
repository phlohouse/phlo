### Changed
- phlo: CLI commands now use one name per concept, with no aliases for the old names: `phlo catalog tables|describe|history` is `phlo tables list|inspect|history`, and `phlo catalogue` (the phlo-catalog data catalogue) is `phlo catalog`
- phlo: `phlo schema-migrate` is `phlo migrate schema`, beside the other migrations
- phlo: commands that show one item's details use `inspect`: `phlo config inspect`, `phlo products inspect`, `phlo schema inspect`, `phlo lineage inspect` and `phlo plugin inspect` (were `show` or `info`)
- phlo: `phlo wap pending` is `phlo wap list`, and `phlo sling conns` is `phlo sling connections`
- phlo: `phlo validate-schema` is now `phlo schema validate`, which loads the schema and checks its fields; turn checks off with `--no-check-constraints` or `--no-check-descriptions` (those flags did nothing before)
- phlo: `phlo validate-workflow` is gone; `phlo pipeline check` checks the same things and now also accepts a folder

### Fixed
- phlo: `phlo schema validate` found no schemas in files that use `pandera.pandas` models such as `PhloSchema`, and listed imported base classes as schemas
- phlo: `phlo pipeline create` says why it failed when it can't choose an authoring provider (pass `--provider`), instead of only "could not create pipeline"
