### Added
- phlo: `phlo share on` also works for a project on a machine from `phlo host add`. It installs Tailscale on
  that machine, shows a link for adding the machine to your network, and gives its Observatory an address there.
  The machine stays awake while somebody uses it.
- phlo: `host.awake` in `phlo.yaml` sets the hours in which the machine of a hosted project stays awake for
  the people it is shared with.
- phlo: `phlo deploy --replace-roles` uses the version's files in `access/`, even where the project's own
  were changed since.
- phlo: a package's private network can also be installed on such a machine, using `InstallsItself`.

### Changed
- phlo: `phlo deploy` keeps roles and rules that were changed in Observatory since the last version, where
  before it refused to continue. When the new version changes the same file, it asks you to merge the
  two.

### Fixed
- phlo: `phlo deploy` can put live a version older than the last one on a machine from `phlo host add`.
  Before, it stopped with "Refusing to create empty bundle".
