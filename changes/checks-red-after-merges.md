### Fixed
- phlo-dagster: in a development container, a package that the project does not use no longer registers its plugins. phlo-stencil did, without the libraries it needs, so every files source failed
- phlo-ducklake: a rollback to a version with a column whose name another column has since taken says so, instead of failing with DuckDB's own error
- phlo-transform: a build that is refused shows `PhloConfigError (PHLO-005)` again, as the guides say, instead of an internal name
