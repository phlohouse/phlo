### Changed
- phlo-trino: run Trino 484. The `trino` and `trino-preview` services start Trino's own launcher (484 removed `run-trino`), `node.properties` names the node after the container hostname, and the healthchecks and entrypoint scripts no longer need `grep`, `sed` or `awk`, which the hardened 484 image does not ship. Query-usage ingest now accepts Trino 484 events. Trino 484 keeps the case of user names in `GRANT` and `REVOKE`.

### Fixed
- phlo-trino: with `tls` on, the read-only preview Trino behind Observatory's Query page now trusts the stack CA, so its queries reach Nessie instead of failing with "Cannot obtain metadata".
