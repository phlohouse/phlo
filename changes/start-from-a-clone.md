### Added

- `phlo secrets key` shows this machine's public age key, and makes one if it has none, so that somebody can let the machine read a project's secrets

### Fixed

- A project without containers starts from a clone. Before, `phlo services start` stopped with `No such file or directory: .phlo/overrides/.env`
- `phlo services init` and `phlo services start` give a clone the local user's access again. phlo.yaml sets it up and git does not keep the files, so the API refused everybody
