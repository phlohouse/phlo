### Changed
- phlo: enabling one in-stack object store by name (`services.enabled: [rustfs]`) puts it in MinIO's place, for the stack's services and for phlo's own code; MinIO no longer has to be disabled as well
- phlo-iceberg, phlo-nessie, phlo-polaris: `ICEBERG_S3_ACCESS_KEY` and `ICEBERG_S3_SECRET_KEY` are the only key settings; `AWS_*`, `S3_*` and `MINIO_ROOT_*` are no longer read under Iceberg's name, so a shell's AWS keys are never sent to the project's store, nor the project's keys to a shell's `S3_ENDPOINT`
- phlo-delta: `DELTA_S3_*` are the only S3 settings on the host; `AWS_*` is read only in the stack's own containers
### Fixed
- phlo-iceberg, phlo-delta, phlo-nessie, phlo-polaris: commands run on the host reach table files on any S3 object store. The endpoint and keys come from the selected store's provider instead of MinIO's setting names, and the address a catalogue server returns for the stack's own network no longer replaces the host's
- phlo-api: the API container gets the selected object store's address and keys, so it reads table files on RustFS or a bucket outside the stack, not only on MinIO
- phlo: `phlo services upgrade` and `phlo upgrade` refuse to move a service with `image_change: same-major` (PostgreSQL, RustFS) back to an older release, which may not read data the newer one wrote
- phlo: a service listed under both `services.enabled` and `services.disabled` is disabled everywhere; `phlo services init` and `start` used to treat it as enabled
