### Added
- phlo: a service definition can say `internal: true`

### Fixed
- phlo: containers reach MinIO, RustFS, SeaweedFS, Polaris and ClickHouse on the port they listen on, also when the published port is another one

### Security
- phlo: `--production` closes the ports and routes of ClickHouse, RustFS, SeaweedFS and Polaris too, and its checks look at them. It knew only Postgres, MinIO, Nessie and Trino
