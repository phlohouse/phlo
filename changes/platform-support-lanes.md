### Added
- ci: nightly platform lanes run the golden path on arm64 Linux, on rootless Podman and on macOS through Colima, run the workspace tests natively on Apple Silicon macOS, and check that every service image ships linux/amd64 and linux/arm64
- support: the support manifest lists macOS, arm64 Linux and rootless Podman as tested

### Fixed
- phlo: `phlo services start` on Podman with docker-compose as its compose provider now says to start the Podman API socket instead of failing with a Docker API connection error
