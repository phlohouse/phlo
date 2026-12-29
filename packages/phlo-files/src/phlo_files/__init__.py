"""Files as a first-class phlo source.

Declare a folder, bucket, SFTP site or IMAP mailbox with
``@phlo.ingest.files``; phlo catalogues every file, extracts its text and
table rows with the parser installed for its format, and runs again when
files change. Parsers for more formats are packages that register under the
``phlo.file_parsers`` entry point; see :mod:`phlo_files.parsing`.
"""

from __future__ import annotations

from phlo_files.decorator import files, get_file_assets
from phlo_files.parsing import (
    ChildFile,
    FileInfo,
    FileParser,
    FilledTable,
    Parsed,
    ParserRegistry,
    Part,
)

__all__ = [
    "ChildFile",
    "FileInfo",
    "FileParser",
    "FilledTable",
    "Parsed",
    "ParserRegistry",
    "Part",
    "files",
    "get_file_assets",
]
