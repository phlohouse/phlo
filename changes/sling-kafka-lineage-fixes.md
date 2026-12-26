### Added

- phlo-lineage: `phlo lineage export` writes one asset with everything before and after it, and refuses a name that it does not know

### Fixed

- phlo-sling: a database address stored with `phlo secrets set NAME` works as a connection
- phlo-kafka: a project without PostgreSQL keeps its place in Kafka in `.phlo/state/kafka/checkpoints.sqlite`; before, a load on a puddle failed
- phlo-lineage: the address of its database can be in `phlo.yaml` or a secret, as `LINEAGE_DB_URL`
- phlo-lineage: `phlo lineage inspect` and `impact` join a load, its table and the models that read it; before, the chain ended at the table
- phlo-lineage: a load that no model reads yet shows with its table, also when Sling made it
