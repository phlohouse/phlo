### Added
- phlo-seaweedfs (preview): SeaweedFS as the stack's object store, in place of MinIO or RustFS. `weed mini` serves the `lake` bucket over signed S3 with a generated secret; only the S3 port is published. `phlo services start --native` runs the same server as a `weed` process on the host, with no container, its data in `.phlo/seaweedfs` and every port on 127.0.0.1

### Fixed
- phlo: a native service's `dev.environment` can now read project values and secrets (`${NAME}`), and a value it needs but cannot find stops that service's start instead of failing with a traceback
