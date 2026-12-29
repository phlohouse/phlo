# ADR 0130: The Monitor's Screen Is a Compiled Program Fed by phlo

## Status

Accepted (2026-12-17). Amended 2026-12-18 and 2026-12-26: see the amendments at the end.

- Decision owner: phlo project maintainers

## Context

`phlo monitor` is a live terminal view of a lakehouse: its services with CPU, memory, network and disk, its assets and their freshness, its pipelines and their runs, and the run journal. It should feel like a well-made terminal monitor: one bar a cell high, rows that glide when the order changes, numbers that ease to new readings, colors drawn from the terminal's own theme. The reference is the agent monitor in rex-stack (MIT), which has its own cell canvas, raw terminal handling and OKLab palette in Go.

A Python terminal UI framework could not match that finish without rebuilding the same canvas, and it redraws more slowly. Everything the monitor reads (the container runtime, phlo-api, the run journal) is already reached through phlo's Python code, with phlo's settings, credentials and backend selection.

## Decision

1. **Two processes.** The screen is a Go program, `phlo-monitor`, that only draws. `phlo monitor` starts it, and it starts `phlo monitor --feed` as its child. The feed (`phlo.monitor.feed`) reads the sources and writes one JSON message per line; the screen writes requests back on the feed's stdin. A quit or Ctrl-C on the screen ends both.
2. **Nothing changes without a confirmation.** An action (restart, materialize, launch, pause or resume a schedule, cancel, retry) is a `plan` request first. The feed answers with what will happen and a single-use token, the screen shows it, and only `y` sends `do` with that token. Actions go through the same phlo-api and `phlo services` paths as the CLI, with the same authorization.
3. **The screen ships in a wheel, for every platform.** The `phlo-monitor` package builds one `py3-none-any` wheel that carries the screen compiled for Linux, macOS and Windows on amd64 and arm64, so the release still has one wheel per package and installing phlo needs no Go. CI and the release build compile with the Go version in `go.mod` and fail when the wheel lacks any platform's screen.
4. **A core package, not core itself.** phlo-monitor depends on phlo and contributes the `monitor` command through the `phlo.plugins.cli` entry point, so core never imports it. It is in the blessed core and in `phlo[defaults]`, so a generated project has `phlo monitor` without another install. The feed and its sources stay in core (`phlo.monitor`), next to the run journal and container runtime code they read.
5. **Source builds stay installable.** A wheel built from source without Go has no screen, so container images that install phlo from source keep building. `phlo monitor` then says the screen is missing and how to get it. A checkout (editable install) compiles the screen on first use into the user's cache when Go is installed.
6. **rex-stack code is kept with its license.** The canvas, palette and terminal code reused from rex-stack keep their attribution, and the package carries rex-stack's MIT notice.

## Consequences

- The monitor redraws at 20 frames a second without loading the Python process that reads the sources.
- Contributors who change the screen need Go 1.24 or newer; the Go code has its own `go test` and `go vet` steps in CI.
- The phlo-monitor wheel is about 7 MB, as it holds six binaries.
- Anything a later screen (a web view, an editor panel) needs can come from the same feed.

## Amendment (2026-12-18): plain and quick over motion

People found the first screen laggy and hard to read: rows glided and numbers counted up to readings that were already two to four seconds old, and the default view was a ranking of containers by CPU. The screen now:

- opens on an overview of what needs a person (runs in progress, failed runs with their error, stale assets, services that are down), with plain tables for runs, assets, pipelines and services on tabs, in an order that does not move while you read it;
- draws readings as they arrive, with no glide, fade or count-up, and redraws ten times a second for the clock and spinners;
- uses one key scheme on every tab (`enter` opens, `r` runs again, `c` cancels, `p` pauses a schedule), all lower case.

The feed reads services every second from a container runtime's kept-running `stats` (the `ContainerUsageStream` capability, which Docker and Podman have), instead of a two second one-off reading each time. A runtime without it is read one-off, as before.

## Amendment (2026-12-26): only a changed screen needs Go

An install from GitHub compiled the screen for all six platforms when it found Go, which took most of a minute, and a Go that did not work stopped the whole install. Without Go it had no screen. This replaces decision 5:

- A source build never runs Go. The wheel records a digest of the Go source instead of carrying a screen. Release and CI builds set `PHLO_MONITOR_COMPILE_SCREENS=1`, which compiles every platform's screen into the wheel and fails without a working Go.
- Each version of the Go source on `main` is compiled once and published as `ghcr.io/phlohouse/phlo-monitor-screen`, tagged with that digest (`monitor-screen.yml`). A published tag is never replaced.
- `phlo monitor` downloads this machine's screen on first use, checks it against the registry's checksum and keeps it in the user's cache.
- A checkout whose Go source was changed has no published screen, so it compiles its own. That is the only case that needs Go.

The first `phlo monitor` after an install from GitHub needs to reach ghcr.io. A released wheel does not.
