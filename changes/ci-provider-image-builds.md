### Changed
- development: the installed-package checks build images with Docker's own builder,
  which saves over a minute of copying them

### Fixed
- development: a check that sets up Docker twice no longer fails because systemd
  refuses to start it again so soon
