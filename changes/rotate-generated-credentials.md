### Added
- phlo: add `phlo secrets rotate`, which replaces generated credentials in the project's secrets and in the services that keep them (PostgreSQL role, Superset, Grafana, OpenMetadata, Polaris), restarts and checks the stack, and undoes everything if a step fails; works with encrypted secrets
- services: each generated secret declares how it rotates (`rotate:` in the service manifest: restart, apply/verify functions, or refuse with a reason)

### Fixed
- phlo-superset: re-encrypting stored connection secrets under a new key finds Superset 6's encrypted columns
