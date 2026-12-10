### Added
- phlo-files: new package that makes files a first-class source. `phlo.ingest.files` catalogues files from folders, SFTP, S3, Azure, GCS and IMAP mailboxes, extracts text and rows into tables with lineage to the exact file version, and reruns on change through a sensor. Parsers plug in through the `phlo.file_parsers` entry point. The Observatory Sources page offers a Files source when the package is installed (phlo-api extra `files`).
- phlo: `RunSpec.watch` (`WatchSpec`) lets an asset declare a change check that the Dagster adapter turns into a sensor.
- phlo: ingestion providers can declare that they load Python rows (`build_row_asset`), so other packages can write tables without depending on a specific provider. phlo-dlt implements it.
