### Added
- phlo-observatory: stop and start a single service from the Services page, which first
  names the other services that need it. It never offers to stop what Observatory itself
  needs. A plugin's service says that Observatory's pages come through it with
  `carries_pages: true`.

### Fixed
- phlo: a service that someone stopped is shown as stopped, and no longer as failed when
  its program ends with an error on the way out, or as gone when it ran as a process.
- phlo: `phlo services start --service` and `phlo services restart --service` bring a
  service that was started with `--native` back as a process, and not as a container.
