# Load files: documents, spreadsheets, emails and logs

Point phlo at a folder, a bucket, an SFTP site or a mailbox and it keeps two tables up to date: a catalogue of every file, and the text and rows extracted from each one. Every extracted row names the exact file version it came from, and the source runs again by itself when a file is added, changed or deleted.

This guide adds a files source to a project, queries the result, and shows how to add a parser for a format phlo does not read.

## Before you start

- A project and its stack (`phlo init`, `phlo services start`).
- The `phlo-files` package: `uv add phlo-files` in the project, then `phlo services restart` so the pipeline containers install it. It is opt-in; nothing changes until a workflow declares a source.

## 1. Declare a source

Create `workflows/ingestion/documents.py`:

```python
import phlo


@phlo.ingest.files(name="documents", location="inbox")
def documents():
    """Documents dropped into the inbox folder."""
```

Or open **Sources → Add a source → Files** in Observatory: the tile appears once phlo-files is installed, and its form writes the same module.

A relative `location` is a folder inside the project, so `inbox/` works with no mount or setting. Create it, copy some files in, and run the source once:

```bash
mkdir -p inbox && cp ~/Downloads/*.pdf ~/Downloads/*.xlsx inbox/
uv run phlo materialize --select "files_documents+"
```

From now on the change sensor checks the folder every minute and runs both assets when something changed. Nobody needs to start a run.

## 2. Query the tables

The source writes two tables in the `raw` namespace:

| Table | One row per | Key columns |
| --- | --- | --- |
| `documents_files` | file, email attachment or archive member | `file_id`, `path`, `version` (sha256), `media_type`, `parser`, `metadata` (JSON), `status`, `parent_file_id`, `first_seen_at`, `changed_at`, `deleted_at` |
| `documents_file_content` | page, paragraph, slide, email body, log line, or table row | `file_id`, `file_version`, `kind` (`text` or `record`), `section`, `position`, `text`, `record` (JSON) |

`status` is `parsed`, `unparsed` (no installed parser reads the format), `error` (the parser failed; `error` says why), `too_large` or `deleted`.

```sql
-- Every PDF page that mentions a batch number, with the file it came from
select f.path, c.position as page, c.text
from raw.documents_file_content c
join raw.documents_files f on c.file_id = f.file_id and c.file_version = f.version
where f.parser = 'pdf' and c.text like '%BN-%';

-- Rows of every sheet called Orders, one JSON object per row
select f.path, json_extract_scalar(c.record, '$.order_id') as order_id
from raw.documents_file_content c
join raw.documents_files f on c.file_id = f.file_id and c.file_version = f.version
where c.section = 'sheet:Orders';
```

Content rows are kept per file version. Joining on `file_version = version`, as above, gives the current content; older versions stay until [retention](retain-data.md) removes them.

## 3. Read from somewhere else

Credentials are always `${NAME}` references to project secrets, set with `phlo secrets set NAME`. Phlo reads them when the run starts and assumes nothing when they are missing.

```python
# SFTP
@phlo.ingest.files(
    name="partner",
    location="sftp://partner@sftp.example.com/outgoing",
    credentials={"password": "${PARTNER_SFTP_PASSWORD}"},  # or key_filename
)
def partner(): ...


# S3 or any S3-compatible store
@phlo.ingest.files(
    name="landing",
    location="s3://landing-bucket/incoming",
    credentials={
        "access_key_id": "${LANDING_KEY_ID}",
        "secret_access_key": "${LANDING_SECRET}",
        "endpoint_url": "https://s3.eu-west-2.amazonaws.com",
    },
)
def landing(): ...


# An email mailbox: each message is a file, attachments are its children
@phlo.ingest.files(
    name="reports",
    location="imaps://reports@mail.example.com/INBOX",
    credentials={"password": "${REPORTS_MAIL_PASSWORD}"},
)
def reports(): ...
```

| Location | Credentials |
| --- | --- |
| folder path | none |
| `s3://` | `access_key_id`, `secret_access_key`, `session_token`, `region`, `endpoint_url`, `profile`; omitted, the standard AWS credential chain applies |
| `gs://` (`uv add 'phlo-files[gs]'`) | the service account's fields, or `service_account_json` |
| `az://` (`uv add 'phlo-files[az]'`) | `account_name` with `account_key` or `sas_token` |
| `sftp://user@host[:port]/path` | `password`, or `key_filename` and `key_passphrase` |
| `imaps://user@host/mailbox`, `imap://...` | `password` |

Mailboxes are opened read-only: phlo never marks a message read, moves or deletes it. `imap://` upgrades the connection with STARTTLS and refuses a server that cannot; pass `options={"tls": "none"}` to allow an unencrypted connection on a trusted network.

## 4. Choose what is read

```python
@phlo.ingest.files(
    name="documents",
    location="inbox",
    include=["**/*.pdf", "**/*.xlsx"],  # globs on the path or the file name
    exclude=["tmp/*"],
    parsers={"*.txt": "log"},  # override the parser for some files
    max_file_bytes=200 * 1024 * 1024,  # larger files are catalogued, not read
    watch=300,  # check every 5 minutes; False to turn it off
    cron="0 6 * * *",  # run on a schedule as well
)
def documents(file, metadata):
    # Optional: return extra metadata for each file, such as a customer from the path.
    return {"customer": file.path.split("/")[0]}
```

`pii`, `retention` and `approve` work as on every ingestion decorator. A column policy applies to the table that has the column, so `pii={"text": "redact"}` redacts extracted text and `retention={"column": "extracted_at", "keep": "400d"}` ages out old content.

## 5. Formats

| Parser | Files | Metadata | Content |
| --- | --- | --- | --- |
| `pdf` | `.pdf` | document information, page count | one text part per page |
| `spreadsheet` | `.xlsx`, `.xlsm` | sheets, properties | one record per row, keyed by the first row |
| `word` | `.docx` | properties | one text part per paragraph |
| `slides` | `.pptx` | properties, slide count | one text part per slide |
| `delimited` | `.csv`, `.tsv` | columns, delimiter | one record per row |
| `json` | `.json`, `.jsonl`, `.ndjson` | format, keys | records |
| `html` | `.html`, `.htm` | title, meta tags | visible text |
| `text` | `.txt`, `.md`, `.xml`, `.yaml`, other `text/*` | size | text in parts of about 32,000 characters |
| `log` | `.log` | line count | one text part per line, with `timestamp` and `level` when the line starts with them |
| `image` | `.png`, `.jpg`, `.tif` and other images | size, format, EXIF | none (text in images needs an OCR parser package) |
| `email` | `.eml`, IMAP messages | from, to, subject, date | the body; attachments become child files |
| `zip` | `.zip` | member count | none; members become child files |

## 6. Add a parser for another format

A parser is a small class in its own package. phlo-files finds it through the `phlo.file_parsers` entry point, so neither phlo nor phlo-files changes:

```python
from phlo_files import FileInfo, Parsed, Part


class PlateReaderParser:
    name = "acme-plate"
    version = "1"
    extensions = frozenset({".apr"})
    media_types = frozenset()
    priority = 10  # higher wins over a built-in parser for the same files

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        header, *wells = data.decode().splitlines()
        return Parsed(
            metadata={"instrument": header},
            parts=(
                Part(
                    "record", "wells", position, record=dict(zip(("well", "value"), row.split(",")))
                )
                for position, row in enumerate(wells, start=1)
            ),
        )
```

```toml
[project.entry-points."phlo.file_parsers"]
acme = "phlo_acme_files:PlateReaderParser"
```

Make `parts` a generator: the catalogue only needs `metadata`, so the expensive work then runs once, when content is extracted. Change `version` when the parser's output changes and run a full refresh to parse existing files again.

## How changes are detected

Each source keeps a small state file per table in `.phlo/state/files/`. A file with the same size and modified time is not read; one whose bytes hash to the same version is not parsed again. The state moves only after a table write succeeded, so a failed run is retried in full. If the state is lost, or a [WAP](govern-a-dataset.md) candidate was rejected after a run, run a full refresh: it reads every file again and the merge leaves the tables correct.

In a project with WAP enabled, the change sensor launches each change as a WAP run of the catalogue and content tables together, published as one commit (see [Write-audit-publish](../concepts/write-audit-publish.md#scheduled-and-watched-runs)).

See [ADR 0110](../architecture/decisions/0110-files-as-a-first-class-source.md) for the design.
