### Fixed
- phlo: a lake or pond installed from GitHub builds its service images from the installed
  commit, instead of starting the containers of the last release with newer settings
- phlo: `phlo services start` uses a port or other `env:` setting that changed in `phlo.yaml`,
  which reached the containers only after `phlo services init`
