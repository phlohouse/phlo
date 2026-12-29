### Added
- phlo-seaweedfs (preview, opt-in): SeaweedFS as the stack's object store, in place of MinIO or RustFS. `weed mini` serves the `lake` bucket over signed S3 with a generated secret; only the S3 port is published. `phlo services start --native` runs the same server as a `weed` process on the host, with no container, its data in `.phlo/seaweedfs` and every port on 127.0.0.1. Uploads that a killed writer left unfinished are cleared after a day
- phlo-ducklake: a project that enables an in-stack object store (`services.enabled: [seaweedfs]`, `[rustfs]` or `[minio]`) keeps its DuckLake data there with no `DUCKLAKE_*` settings: the bucket, address and keys come from the store. A lake whose files are already on disk is refused with the two ways to settle it, instead of looking for them in the bucket

### Changed
- phlo: enabling one object store by name in `services.enabled` puts it in place of the bundled MinIO, so `services.disabled: [minio]` is no longer needed, and commands on the host use that store too
- phlo-ducklake: `DUCKLAKE_S3_ACCESS_KEY_ID` and `DUCKLAKE_S3_SECRET_ACCESS_KEY` are read as a pair. With only one set, the lakehouse is refused rather than completing it from the project's `S3_*` secrets

### Fixed
- phlo: a native service's `dev.environment` can now read project values and secrets (`${NAME}`), and a value its environment, command or health check needs but cannot find stops that service's start instead of failing with a traceback. `${NAME:?why}` also refuses an empty value, and an empty value takes the `${NAME:-default}` default, as in Compose
- phlo: `phlo services start --native` runs a service's `post_start` hooks, as starting it in a container does
- phlo: `phlo services status` lists services started with `--native`, and works when no container runtime is installed or running and they are the only ones asked for
