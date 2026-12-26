### Added
- phlo-kafka: read from a broker outside the stack with `KAFKA_BOOTSTRAP_SERVERS`, over TLS
  and with a name and password (`PLAIN` or `SCRAM`) or a client certificate

### Fixed
- phlo-kafka: work without phlo-postgres, by keeping the positions in the project
- phlo-kafka: `phlo kafka status` and `phlo kafka topics` fail with the broker's reason
