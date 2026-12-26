### Fixed
- phlo-minio: a rule that `phlo authz sync` copies also covers the files of Delta and DuckLake tables, wherever their folder is
- phlo-minio: a rule that would open another table store's folder is refused, and a bucket name may have a hyphen
- phlo: regulated mode no longer reports every access rule as missing from every service at startup, and names a rule that a service refuses

### Removed
- phlo-trino: the code that wrote grants in Trino, which takes none for the tables that phlo makes, so it never worked. `access_policies` hide rows and columns there
