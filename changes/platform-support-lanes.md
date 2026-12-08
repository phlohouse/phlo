### Added
- ci: nightly platform lanes run the golden path on arm64 Linux and on rootless Podman, start a fresh project's services on macOS through Colima, run the workspace tests natively on Apple Silicon macOS, and check that every service image ships linux/amd64 and linux/arm64
- support: the support manifest lists macOS, arm64 Linux and rootless Podman as tested
- phlo: `phlo services start --ready-timeout SECONDS` waits longer for services to turn ready on slow hosts, such as a small container VM

### Fixed
- phlo: services whose healthcheck runs an inline script (dagster-code, phlo-api, Dagster, the observer and others) turn healthy on Podman: such healthchecks are now rendered as `CMD-SHELL`, because Podman's Docker-compatible API splits exec-form arguments on whitespace
- phlo: `phlo services start` on Podman with docker-compose as its compose provider now says to start the Podman API socket instead of failing with a Docker API connection error
- phlo: when `phlo services start` timed out while inspecting the containers, it reported every service as "not created"; it now reports the last state it saw
- dev: the development workspace installs on arm64 Linux (pymdx, which has no aarch64 wheel, is skipped there; docs builds install it as a tool)
- tests: the backup archive digest test runs the shell digest under the C locale, as the helper container does, so it holds on macOS
