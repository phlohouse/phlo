# ADR 0110: Files as a first-class source

## Status

Accepted (2026-12-10).

- Decision owner: Phlo project maintainers
- Builds on [ADR 0093](0093-approval-before-publish.md) (approval), [ADR 0083](0083-opt-in-data-retention.md) (retention) and the ingestion policy contract in `phlo.ingest_policies`.

## Context

Much of an organisation's data arrives as files: PDFs, spreadsheets, scanned images, emails with attachments, instrument and application logs. They land in a shared folder, an SFTP site, a bucket or a mailbox. Phlo could load a CSV through DLT or Sling, but a file itself was not something phlo knew about: there was no catalogue of which files exist, no way to get text out of a PDF or a Word document, no lineage from a row back to the file it came from, and nothing ran again when a file changed.

The answer must stay domain-neutral. Formats that belong to one field (flow cytometry, plate readers, a vendor's log) are packages of their own, not part of phlo.

## Decision

1. **One opt-in package, one decorator.** `phlo-files` adds the ingestion provider `files`, so a source is declared with `@phlo.ingest.files(name=..., location=...)`. `phlo.ingest` now resolves any installed provider by name, so core names no provider for it. Nothing changes for a project that does not install the package.
2. **Locations.** A folder (relative paths are inside the project, so a fresh project needs no mount or setting), `s3://`, `gs://`, `az://` and `sftp://` through DLT's filesystem layer (fsspec), and `imaps://`/`imap://` mailboxes through the standard library. Mailboxes are opened read-only and messages are fetched with `BODY.PEEK`, so nothing on the server changes. Credentials are `${NAME}` references to project secrets, read when the run starts; nothing is assumed when they are missing and a password in the URL is refused. Plain `imap://` must upgrade with STARTTLS unless `options={"tls": "none"}` says otherwise.
3. **Two tables per source.** `<name>_files` is the catalogue: one row per file, email attachment and archive member (with `parent_file_id`), carrying the file's sha256 `version`, size, modified time, media type, the parser that read it, its metadata as JSON and a status (`parsed`, `unparsed`, `error`, `too_large`, `deleted`). `<name>_file_content` holds what was extracted: text parts (pages, paragraphs, slides, bodies, log lines) and records (CSV, spreadsheet and JSON rows, as JSON), each row naming `file_id` and `file_version`. Content rows are keyed by file version, so earlier versions stay until retention removes them and every row traces back to the exact bytes it came from.
4. **Parsers plug in by entry point.** A parser declares `extensions`, `media_types` and a `priority` and implements `parse(data, file) -> Parsed(metadata, parts, children)`. Parsers load from the `phlo.file_parsers` entry point group; the highest priority match wins, an extension match beats a media-type match, and `parsers={"glob": "name"}` overrides the choice. Built in: text, logs, CSV/TSV, JSON/JSONL, HTML, PDF, Excel, Word, PowerPoint, images (size, format, EXIF), email (.eml) and zip. A file nothing reads is still catalogued.
5. **Loading goes through an engine chosen by capability.** Ingestion providers gain an optional `build_row_asset(RowAssetRequest)`: build, without registering, an asset that loads the rows a Python function returns into a table with a given pyarrow schema. phlo-dlt implements it; phlo-files picks the installed engine that does (or the one `engine=` names) and never imports it. So `pii`, `retention`, `approve`, WAP, quality checks and run evidence behave exactly as for `phlo.ingest.dlt`. Column policies apply to whichever table has the column.
6. **Only changes are loaded.** Each source keeps a small state file per table under `.phlo/state/files/`. A file whose size and modified time match is not read; one whose bytes hash to the same version is not parsed. Deleted files get a `deleted` catalogue row. State moves only after the table write succeeded, so a failed run is retried in full. The tables are the record; a full refresh (`phlo/full_refresh_asset`) reads every file again and repairs a lost state or a rejected WAP candidate.
7. **Runs start when files change.** `RunSpec.watch` (`WatchSpec`) is a new orchestrator-neutral contract: a function that returns a key naming pending changes, or None. phlo-dagster turns it into a running sensor that requests one run per distinct key, covering the catalogue and content assets together. The files catalogue watches every minute by default (`watch=` changes or disables it). Like `cron`, a watch does not launch runs in WAP projects, which need launches the CLI prepares.
8. **Bounded work.** Files over `max_file_bytes` (100 MiB) are catalogued without being read; content stops at `max_parts_per_file`; containers nest three levels at most and yield at most 1,000 children.
9. **Sources page.** phlo-files declares a source-stage workflow contribution (`files.source`) and the workflow authoring provider that writes it, so the Observatory Sources page offers a Files tile only where the package is installed. The form's values are written as Python literals, and credentials must be `${NAME}` secret references. phlo-api gains the `files` extra so the API image carries the package when the project has it.

## Consequences

- A domain format is one small package with an entry point; it needs no change to phlo or phlo-files.
- Text in images needs an OCR parser package; none ships with phlo.
- The state lives beside the project; backups include it, but a restore older than the tables only causes a re-read, never lost rows.
- The sensor lists the location every interval. Large buckets should use a longer `watch` or `cron`.
- Sling cannot run Python parsers, so it is not offered as an engine for files.

## Alternatives considered

- **One table with everything.** Rejected: catalogue rows and extracted parts have different grains, and the catalogue must stay small enough to query on every change.
- **Reading state back from the tables.** Rejected for now: it would need a query engine that every table store can be read through, including WAP branches. The state file is a shortcut the tables can always rebuild.
- **A dedicated writer instead of an ingestion engine.** Rejected: it would duplicate every ingestion policy and the WAP lifecycle.
