### Changed

- `phlo materialize`, `phlo backfill` and `phlo logs` no longer import Dagster on the host. The `phlo_dagster` package now loads its public names on first use, and the default partition key is worked out without building Dagster's partition definition. A `phlo materialize` spends about 0.7 s less before it reaches the container (2.1 s to 1.45 s on a 4 vCPU machine).
