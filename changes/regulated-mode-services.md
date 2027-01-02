### Added
- phlo: let a service say in its `service.yaml` whether it fits in regulated mode and why, with a
  `regulated` block

### Changed
- phlo: regulated mode checks every service in the stack, also those that are on without
  `phlo.yaml` naming them, and says why it refuses one
- phlo: `surfaces.<service>.allow: true` accepts any service that regulated mode refuses, your own
  services in `phlo.yaml` included

### Removed
- phlo: remove `surfaces.<service>.allow_writes` and the lists of service names in
  `phlo.security.gating`; nothing enforced that setting

### Fixed
- phlo: let regulated mode start with phlo's sign-in gateway and proxy, and with RustFS, SeaweedFS,
  the DBOS worker and Traefik. It refuses the local account of `--auth`, unless you accept `dex`
- phlo: let the API start in regulated mode: it refused its own route for the tokens of programs, and
  every rule in `access/policies.yaml` that is about a command
- phlo: say plainly that regulated mode needs a stack in containers, instead of asking a puddle
  for a Compose file
- docs: name the setting `regulated`, not `compliance.regulated`
