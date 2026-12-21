### Added
- phlo: support Python 3.14 (tested nightly with 3.13 next to the 3.12 PR lane)

### Changed
- phlo: `phlo init` projects declare `requires-python = ">=3.12,<3.15"`, so uv picks a supported Python when the machine's default is 3.15; `phlo doctor` warns on Python 3.15 and names the supported range
- phlo: the repository pins its development Python to 3.12 in `.python-version`, matching CI and the service images

### Fixed
- phlo: close urllib HTTP errors after handling them, which Python 3.14 reports as leaked temporary files
- phlo: the settings reference inventory reads class annotations through `inspect`, so it works with Python 3.14's lazily evaluated annotations

### Security
- phlo-superset: install orjson 3.11.8 with the Trino driver instead of 3.13.0, which carries PYSEC-2026-4404 that phlo holds back from everywhere else; existing Superset volumes get the new pins on the next start
