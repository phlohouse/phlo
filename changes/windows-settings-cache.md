### Fixed
- config: with pydantic-settings 2.16 or later on Windows, settings read a
  second time in the same environment missed every case-sensitive variable
  (such as `PHLO_PROJECT_PATH`), so API audit records from other processes
  were written under the working directory instead of the project
