### Changed
- ci: start the Docker services and npm's install beside the Python install, keep the installs that
  uv has to build between jobs, skip npm's own audit, and split the unit tests over four jobs
