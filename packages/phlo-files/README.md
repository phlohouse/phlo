# phlo-files

Files as a first-class source for Phlo. Point a source at a folder, an SFTP
site, object storage (S3, Azure, GCS) or an IMAP mailbox and phlo keeps two
tables up to date:

- `<name>_files`: one row per file, email attachment or archive member, with
  its path, version (its sha256 and the parser that read it), media type, parser, metadata and status.
- `<name>_file_content`: the text and rows extracted from each file, each row
  naming the file and file version it came from.

A change sensor runs the source again when a file is added, changed or deleted.

## Installation

```bash
uv add phlo-files
```

Azure and Google Cloud Storage need an extra: `uv add 'phlo-files[az]'` or
`uv add 'phlo-files[gs]'`.

## Usage

```python
import phlo


@phlo.ingest.files(name="documents", location="inbox")
def documents():
    """Documents dropped into the inbox folder."""
```

Credentials are `${NAME}` references to project secrets
(`phlo secrets set NAME`). Rows are written through any installed ingestion
provider that can load Python rows (phlo-dlt by default), into whichever table
store the project uses.

## Parsers

Built in: text, log, CSV/TSV, JSON, HTML, PDF, Excel, Word, PowerPoint, images
(EXIF), email (attachments become child files) and zip (members become child
files). Other formats are separate packages that register a parser through
the `phlo.file_parsers` entry point.

See the [guide](../../docs/guides/load-files.md) and
[ADR 0110](../../docs/architecture/decisions/0110-files-as-a-first-class-source.md).
