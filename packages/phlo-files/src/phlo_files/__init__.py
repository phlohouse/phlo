"""Files as a first-class phlo source.

Declare a folder, bucket, SFTP site or IMAP mailbox with
``@phlo.ingest.files``; phlo catalogues every file, extracts its text and
table rows with the parser installed for its format, and runs again when
files change. Parsers for more formats are packages that register under the
``phlo.file_parsers`` entry point; see :mod:`phlo_files.parsing`.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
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

_EXPORTS: dict[str, tuple[str, str]] = {
    "files": ("phlo_files.decorator", "files"),
    "get_file_assets": ("phlo_files.decorator", "get_file_assets"),
    "ChildFile": ("phlo_files.parsing", "ChildFile"),
    "FileInfo": ("phlo_files.parsing", "FileInfo"),
    "FileParser": ("phlo_files.parsing", "FileParser"),
    "FilledTable": ("phlo_files.parsing", "FilledTable"),
    "Parsed": ("phlo_files.parsing", "Parsed"),
    "ParserRegistry": ("phlo_files.parsing", "ParserRegistry"),
    "Part": ("phlo_files.parsing", "Part"),
}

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


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted([*globals(), *_EXPORTS])
