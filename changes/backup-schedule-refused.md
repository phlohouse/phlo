### Fixed

- `phlo backup schedule enable` no longer writes `backup.schedule` to `phlo.yaml` when the schedule cannot be installed, and says at once that a project without containers is backed up by copying its folder.
