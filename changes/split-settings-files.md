### Added
- phlo: let `phlo.yaml` and `phlo.toml` include other files. Commands and
  Observatory change a setting in the file that has it
- phlo: read `access_policies` from every file in `access/tables/`
- phlo-transform: read contracts from every file in `contracts/`

### Changed
- phlo: keep roles and their rules in `access/roles.yaml` and
  `access/policies.yaml`, where git sees them, instead of in
  `.phlo/authorization/`. `phlo services upgrade` moves them
- phlo: with `--json`, commands that change settings list each file that
  changes
- phlo: refuse to write a settings file that was edited since it was read
