### Changed
- ci: start the Docker services and npm's install beside the Python install, keep the installs that
  uv has to build between jobs, and split the unit tests over four jobs instead of three
