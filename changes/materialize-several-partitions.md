### Added
- phlo-dagster: `phlo materialize` builds several partitions in one call, in the order given (`--partition a,b`
  or `--partition-range START..END`), loading the definitions once; it stops at the first failure unless
  `--keep-going` is passed, and reports each partition's outcome (also in `--json`)
