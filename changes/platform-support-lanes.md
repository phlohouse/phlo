### Added
- ci: nightly platform lanes run the golden path on arm64 Linux, on rootless Podman and on macOS through Colima, run the workspace tests natively on Apple Silicon macOS, and check that every service image ships linux/amd64 and linux/arm64
- support: the support manifest lists macOS, arm64 Linux and rootless Podman as tested

### Fixed
- phlo: services whose healthcheck runs an inline script (dagster-code, phlo-api, Dagster, the observer and others) turn healthy on Podman: such healthchecks are now rendered as `CMD-SHELL`, because Podman's Docker-compatible API splits exec-form arguments on whitespace
- dev: the development workspace installs on arm64 Linux (pymdx, which has no aarch64 wheel, is skipped there; docs builds install it as a tool)
- dev: the development workspace installs on arm64 Linux (pymdx, which has no aarch64 wheel, is skipped there; docs builds install it as a tool)
- phlo: `phlo services start` on Podman with docker-compose as its compose provider now says to start the Podman API socket instead of failing with a Docker API connection error
