### Changed
- phlo: `--no-color` and `--non-interactive` work after any command (`phlo services list --no-color`), not only right after `phlo`. Root help lists them under Global Options; every other help page points there
- phlo: `--no-color` (and the `NO_COLOR` environment variable) now turn off colour in phlo's own output too, not only in Rich tables

### Removed
- phlo: `phlo --quiet`, which never changed any output
