# ADR 0118: Connect tools outside the stack

## Status

Accepted (2026-12-12).

- Decision owner: Phlo project maintainers
- Amended by [ADR 0184](0184-tools-connect-through-what-the-stack-has.md): a tool can have several ways to connect, and packages add ways to tools that phlo knows.
- Builds on [ADR 0116](0116-opt-in-query-engine-sign-in.md) (opt-in query engine sign-in) and [ADR 0080](0080-internal-tls.md) (internal TLS).

## Context

Most companies already run a BI tool (Power BI, Tableau, Looker, Metabase) or an engine (Spark, Databricks, Snowflake, DuckDB) and want it to read the lakehouse. The stack already serves Trino SQL and Nessie's Iceberg REST catalogue, but nothing told a user which host, port, catalogue, user and certificate each tool needs, and three things stopped tools working even with the right values:

- Trino answered clients that send no TLS server name (the Java and ODBC drivers connecting to `localhost`) with its self-signed internal certificate, so they failed certificate checks.
- Iceberg clients (PyIceberg, Spark, iceberg-go) let the object store address in a table's catalogue config win over their own setting, and Nessie gives its internal one (`minio:9000`), which no machine outside the stack can reach.
- There was no read-only way in: without query sign-in Trino checks nothing, with it every tool used `admin`, and the catalogue lets anyone who reaches it change every table.

## Decision

1. **`phlo connect` and the Connect page.** `phlo connect` lists the endpoints and the tools that can use them; `phlo connect TOOL` prints the values, steps and a snippet. Observatory's Connect page (`GET /api/v1/connect`) shows the same. Recipes name secrets (`<TRINO_READER_PASSWORD>`) and never hold them; `--show-secrets` fills them in on the project's machine only.
2. **Capabilities, not engine names.** Packages describe endpoints through the `connect_endpoint` capability (Trino SQL, Nessie Iceberg REST, MinIO/RustFS S3, DuckLake) and may add tools through `connect_client`. Core matches each tool to the first endpoint protocol it can use, read-only endpoints first, and says why a tool cannot connect.
3. **An opt-in read-only identity for SQL.** `phlo connect --reader on` records `connect.reader`; Trino's manifest declares a `phlo-reader` query identity `when: connect.reader`, with a generated, rotatable `TRINO_READER_PASSWORD` and `SELECT` only. It needs query sign-in, so a password never crosses the network in clear text.
4. **An opt-in read-only catalogue for engines.** `phlo connect --catalog on` records `connect.catalog`, which adds `nessie-reader`: a second Nessie server on the same version store whose only authorization rule allows reads, and which gives clients the object store's published address through Nessie's `external-endpoint`. Object store providers declare that address as `host_endpoint` (and `tls_host_endpoint`) on the `object_store` role. The stack's own catalogue is unchanged, so the stack's PyIceberg, Sling and Trino clients keep the internal address.
5. **Fixes found on the way.** Trino's TLS overlay gives its internal communication the stack certificate (and `node.internal-address=trino`), so every client gets a certificate it can check. Rotating a secret, and switching the reader, now recreate services (`--force-recreate`): Compose does not recreate a service when only a config's content changes, so new identities and passwords never reached a running Trino. The API installs the object store package of the stack it serves, so Observatory shows the storage endpoint.

## Consequences

- A plain `phlo init` is unchanged: no identity, service or setting takes effect until a user turns it on.
- Engines still read table files with the object store's own keys, which can change files directly. The read-only catalogue stops changes through the catalogue, not through the object store; a read-only object store key per tool is future work.
- Checked live against a fresh lakehouse: the Python `trino` client, the Trino JDBC driver and Metabase as `phlo-reader` (writes refused), DuckDB, PyIceberg and Spark 3.5 with Iceberg 1.10 through the read-only catalogue (writes refused), over TLS. Power BI, Tableau, Looker, Databricks and Snowflake recipes follow vendor documentation and are not verified live.
- Tools on other machines need `connect.host`, ports published beyond `127.0.0.1`, and `NESSIE_READER_S3_ENDPOINT` set to the object store address they reach.
