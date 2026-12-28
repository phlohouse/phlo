### Added
- phlo: `phlo share on` also works for a project on a machine of `phlo host add`. It installs Tailscale on
  that machine, shows the link that adds it to your network, and gives its Observatory an address there.
  The machine stays awake while somebody uses it.
- phlo: `host.awake` in `phlo.yaml` names hours in which the machine of a hosted project stays awake for
  the people it is shared with.
- phlo: `phlo deploy --replace-roles` uses the version's files in `access/`, also where the project's own
  were changed since.
- phlo: a private network of a package can be brought to such a machine too, with `InstallsItself`.

### Changed
- phlo: `phlo deploy` keeps roles and rules that were changed in Observatory since the last version, where
  it refused to go on before. When the new version changes the same file, it asks you to bring the two
  together.

### Fixed
- phlo: `phlo deploy` can put an older version than the last one live on a machine of `phlo host add`,
  where it stopped with "Refusing to create empty bundle".
