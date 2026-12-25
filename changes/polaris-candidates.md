### Fixed

- phlo-polaris: a Kafka record replaces the row that has its key, as it does with Nessie. Updates of an existing key used to be dropped.
- phlo-polaris: Kafka records load into tables with 32-bit and decimal columns, and a record that does not fit says why.
- phlo-polaris: a run can stage a table again after its release. The released candidate used to stay open and could not be promoted.
- phlo-kafka: a field that only some records of a batch have is no longer lost.
