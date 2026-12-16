### Fixed
- services: disabling a service also leaves out the default and profile
  services that depend on it. Disabling `minio` for RustFS kept `minio-setup`,
  whose dependency brought MinIO back into the stack
