### Changed

- `phlo services start` starts Dagster's code server and webserver while Nessie and Trino start, instead of after both are healthy. Loading definitions and serving the UI touch neither; the Dagster daemon, which runs schedules, sensors and queued runs, still waits for them, and `phlo services start` still waits for every service before it reports success. In a medium lakehouse (25 dlt assets, 50 dbt models) the Dagster UI was healthy at 36 s instead of 47 s, and the whole start finished in about 71 s instead of 78 s.

### Fixed

- Trino's healthcheck now also waits for Trino to finish starting. Trino reports `ACTIVE` while it is still loading its catalogues, and a query sent then fails with "Trino server is still initializing". Until now the Dagster services happened to start only after Trino and hid this; `phlo upgrade` checking table counts right after a start could hit it.
