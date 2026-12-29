# Load files: documents, spreadsheets, emails and logs

Phlo can read the files in a folder, a bucket, an SFTP site or a mailbox. It writes two tables: one lists every file, and the other holds the text and rows found inside them. When a file is added, changed or deleted, Phlo updates both tables by itself.

Do all your Excel files have the same layout, such as a form? [Load Excel workbooks](load-excel-workbooks.md) turns their cells into typed columns.

This guide adds a files source to a project, queries the result, and shows how to add a parser for a format phlo does not read.

## Before you start

- You need a project. If you have none, [create one](../getting-started/first-pipeline.md#create-the-project). On a pond or a lake, start its services first.
- Add the files tool to the project:

  ```bash
  uv run phlo services add files
  ```

## 1. Tell Phlo where the files are

Create `domains/documents/ingest/documents.py`:

```python
import phlo


@phlo.ingest.files(name="documents", location="inbox")
def documents():
    """Documents dropped into the inbox folder."""
```

You can also fill in a form that writes this file for you: in Observatory, open **Sources → Add a source → Files**.

`location="inbox"` means a folder named `inbox` in your project. Create it, copy some files in, and load them:

```bash
mkdir -p inbox && cp ~/Downloads/*.pdf ~/Downloads/*.xlsx inbox/
uv run phlo run --select "files_documents+"
```

From now on Phlo checks the folder every minute and loads whatever changed. On a puddle, it does so while `uv run phlo worker` is running. You do not need to run the command again.

## 2. Query the tables

Both tables are in the `raw` schema:

| Table | One row per | Key columns |
| --- | --- | --- |
| `documents_files` | file, email attachment or archive member | `file_id`, `path`, `version` (its sha256 and the parser that read it), `media_type`, `parser`, `metadata` (JSON), `status`, `parent_file_id`, `first_seen_at`, `changed_at`, `deleted_at` |
| `documents_file_content` | page, paragraph, slide, email body, log line, or table row | `file_id`, `file_version`, `kind` (`text` or `record`), `section`, `position`, `text`, `record` (JSON) |

`status` is `parsed`, `unparsed` (no installed parser reads the format), `error` (the parser failed; `error` says why), `too_large` or `deleted`.

```sql
-- Every PDF page that mentions a batch number, with the file it came from
select f.path, c.position as page, c.text
from raw.documents_file_content c
join raw.documents_files f on c.file_id = f.file_id and c.file_version = f.version
where f.deleted_at is null and f.parser = 'pdf' and c.text like '%BN-%';

-- Rows of every sheet called Orders, one JSON object per row
select f.path, json_extract_scalar(c.record, '$.order_id') as order_id
from raw.documents_file_content c
join raw.documents_files f on c.file_id = f.file_id and c.file_version = f.version
where f.deleted_at is null and c.section = 'sheet:Orders';
```

When a file changes or is deleted, its earlier rows stay in the content table. To get only the current content, join on `file_version = version` and leave out files with a `deleted_at`, as both queries do. To delete old versions, set a [retention period](retain-data.md).

## 3. Read from somewhere else

Store each password or key as a project secret with `uv run phlo secrets set NAME`, then refer to it as `${NAME}`. A run fails if a secret it needs is missing.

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
| `s3://` | `access_key_id`, `secret_access_key`, `session_token`, `region`, `endpoint_url`, `profile`. Without any, the AWS client looks for credentials in its usual places |
| `gs://` (`uv add 'phlo-files[gs]'`) | the service account's fields, or `service_account_json` |
| `az://` (`uv add 'phlo-files[az]'`) | `account_name` with `account_key` or `sas_token` |
| `sftp://user@host[:port]/path` | `password`, or `key_filename` and `key_passphrase` |
| `imaps://user@host/mailbox`, `imap://...` | `password` |

Phlo never marks a message as read, moves it or deletes it. It always encrypts the connection to a mailbox, and refuses a server that cannot do that. On a network you trust, `options={"tls": "none"}` with an `imap://` address allows an unencrypted connection.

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

You can also hide personal data with `pii`, delete old rows with `retention`, and require sign-off with `approve`. For example, `pii={"text": "redact"}` hides the extracted text, and `retention={"column": "extracted_at", "keep": "400d"}` deletes content after 400 days.

## 5. Which formats Phlo reads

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
| `gzip` | `.gz` | none | none; the file inside becomes a child file |

## 6. Add a parser for another format

A parser is a small Python class in a package of your own:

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

Register it in that package's `pyproject.toml`, then add the package to your project with `uv add`. Phlo finds it from there:

```toml
[project.entry-points."phlo.file_parsers"]
acme = "phlo_acme_files:PlateReaderParser"
```

Make `parts` a generator, as here. Phlo asks for `metadata` first and for `parts` later, so slow work in the generator runs only once. When you change what the parser returns, change `version` too. The next run then reads that parser's files again.

### Fill typed tables

When every file has the same shape, a parser can also fill tables that have their own columns. List the tables in `tables`, and return the rows of each file:

```python
import pyarrow as pa
from phlo_files import FileInfo, FilledTable, Parsed


class PlateReaderParser:
    name = "acme-plate"
    version = "1"
    extensions = frozenset({".apr"})
    media_types = frozenset()
    priority = 10
    tables = (FilledTable("wells", pa.schema([("well", pa.string()), ("value", pa.float64())])),)

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        _, *wells = data.decode().splitlines()
        rows = [row.split(",") for row in wells]
        return Parsed(
            tables={"wells": [{"well": well, "value": float(value)} for well, value in rows]}
        )
```

To get these tables, name the parser in your source, as in `parsers={"*.apr": "acme-plate"}`. This parser fills `raw.wells`. Phlo adds which file each row came from.

The table always matches the files in the folder, so Phlo writes the whole table at each load. If a file is wrong, raise an error that says why. The table then stays as it was until somebody corrects or removes the file. [Excel workbooks](load-excel-workbooks.md) are loaded this way.

## How changes are detected

Phlo remembers each file's size, modified time and content in `.phlo/state/files/`, and skips a file that has not changed. It reads the file again if another parser, or another version of the parser, now reads it, or if you raised `max_file_bytes` above its size. Files and folders whose name starts with a dot are left out, and so are the `~$` files that Office makes while a document is open. Phlo updates this record only after the tables were written, so the next run after a failure tries the same files again.

If the record is lost, run a full refresh. It reads every file again without creating duplicates. Refresh both tables, one after the other, with the names of your own assets:

```bash
uv run phlo run files_documents --full-refresh
uv run phlo run files_documents_content --full-refresh
```

With [write-audit-publish](../concepts/write-audit-publish.md), both tables are published together. If a run is not published, the next one reads the same files again. See [scheduled and watched runs](../reference/write-audit-publish.md#scheduled-and-watched-runs).

See [ADR 0110](../architecture/decisions/0110-files-as-a-first-class-source.md) for the design.
