### Added

- Added `scripts/pytest_shuffle.py` (`--shuffle-files` / `--shuffle-seed`) to randomize test file execution order while preserving intra-file fixture ordering.
- Wired shuffled file order into the Nightly workspace suite and added a `nightly / process leak check` job running `scripts/pytest_leaks.py` over verified leak-free core and DuckLake suites.
