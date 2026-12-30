### Fixed

- phlo: `phlo migrate domains` and `phlo upgrade` leave the files alone that an install in a container wrote as root, such as `<project>.egg-info`. They stopped halfway with "Permission denied". Other files that you may not change are now named before anything moves, with the command that makes them yours.
