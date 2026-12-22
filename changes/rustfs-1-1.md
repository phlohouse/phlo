### Changed
- phlo-rustfs: run RustFS 1.1.0 (was 1.0.0-beta.11), wait for `/health/ready` (storage quorum and IAM loaded) before dependants start, and upgrade existing RustFS stores in place within a major version
### Fixed
- phlo: `phlo upgrade` no longer lets a service with `image_change: same-major` but no `major_change` reload move to a new major version
