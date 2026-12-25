"""Parsers that ship with phlo-files for common, domain-neutral formats.

Each parser is registered under the ``phlo.file_parsers`` entry point like
any third-party parser, at priority 0, so an installed package can replace
one by declaring a higher priority. Domain formats (instrument files,
proprietary logs) belong in their own packages.
"""

from __future__ import annotations

import csv
import email
import email.policy
import gzip
import io
import json
import math
import posixpath
import re
import zipfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from email.message import EmailMessage
from html.parser import HTMLParser
from typing import Any
from xml.etree import ElementTree

from phlo_files.parsing import ChildFile, FileInfo, FileParser, Parsed, Part

TEXT_PART_CHARS = 32_000
MAX_CHILDREN = 1_000


_NEAR_TIE = 0.03


def decode_text(data: bytes) -> str:
    """Decode bytes as text, detecting the encoding when it is not UTF-8."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        from charset_normalizer import from_bytes

        best = from_bytes(data).best()
        if best is None:
            return data.decode("latin-1")
        # Short Western text fits many code pages about equally well; Windows-1252
        # is by far the most common of them, so it wins a near tie.
        western = from_bytes(data, cp_isolation=["cp1252"]).best()
        if western is not None and western.chaos <= best.chaos + _NEAR_TIE:
            return str(western)
        return str(best)


def text_chunks(text: str, section: str, limit: int = TEXT_PART_CHARS) -> Iterator[Part]:
    """Split text into parts of at most ``limit`` characters at line boundaries."""
    position = 0
    buffer = ""

    def flush(chunk: str) -> Iterator[Part]:
        nonlocal position
        cleaned = chunk.strip("\n")
        if cleaned.strip():
            position += 1
            yield Part("text", section, position, text=cleaned)

    # Line endings become "\n", whatever the file or mail server used.
    for line in (part + "\n" for part in text.splitlines()):
        if buffer and len(buffer) + len(line) > limit:
            yield from flush(buffer)
            buffer = ""
        while len(line) > limit:
            yield from flush(line[:limit])
            line = line[limit:]
        buffer += line
    yield from flush(buffer)


def plain(value: Any) -> Any:
    """Return a JSON-safe version of a parsed value."""
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, bytes):
        return None
    if isinstance(value, Mapping):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None  # JSON has no NaN or Infinity, and an engine refuses the whole record.
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


@dataclass(frozen=True)
class _Base:
    name: str
    extensions: frozenset[str]
    media_types: frozenset[str]
    version: str = "1"
    priority: int = 0


class TextParser(_Base):
    """Plain text and text-like formats, in parts of about 32,000 characters."""

    def __init__(self) -> None:
        super().__init__(
            "text",
            frozenset(
                {".txt", ".text", ".md", ".rst", ".xml", ".yaml", ".yml", ".toml", ".ini", ".cfg"}
            ),
            frozenset({"text/*"}),
        )

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        text = decode_text(data)
        return Parsed(
            metadata={"characters": len(text), "lines": text.count("\n") + 1},
            parts=text_chunks(text, "text"),
        )


_LOG_LINE = re.compile(
    r"^(?P<timestamp>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?"
    r"[\s\]\[|:-]*(?P<level>TRACE|DEBUG|INFO|NOTICE|WARN|WARNING|ERROR|CRITICAL|FATAL)?\b",
    re.IGNORECASE,
)


class LogParser(_Base):
    """Log files: one text part per line, with a timestamp and level when the line starts with them."""

    def __init__(self) -> None:
        super().__init__("log", frozenset({".log"}), frozenset())

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        text = decode_text(data)
        lines = text.splitlines()
        return Parsed(metadata={"lines": len(lines)}, parts=self._parts(lines))

    @staticmethod
    def _parts(lines: list[str]) -> Iterator[Part]:
        for position, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            match = _LOG_LINE.match(line)
            fields = {
                key: value
                for key, value in (match.groupdict() if match else {}).items()
                if value is not None
            }
            if "level" in fields:
                fields["level"] = fields["level"].upper()
            yield Part("text", "line", position, text=line, record=fields or None)


class DelimitedParser(_Base):
    """CSV and TSV: one record per row, keyed by the header row."""

    def __init__(self) -> None:
        super().__init__(
            "delimited",
            frozenset({".csv", ".tsv", ".tab"}),
            frozenset({"text/csv", "text/tab-separated-values"}),
            version="2",
        )

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        text = decode_text(data)
        delimiter = "\t" if file.extension in {".tsv", ".tab"} else self._sniff(text)
        # Python refuses a cell over 131,072 characters unless told otherwise.
        csv.field_size_limit(max(csv.field_size_limit(), 2**31 - 1))
        # newline="" leaves line endings to the CSV reader, as its documentation asks.
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
        header = next(reader, None) or []
        columns = _unique_columns(header)
        return Parsed(
            metadata={"columns": columns, "delimiter": delimiter},
            parts=self._rows(reader, columns),
        )

    @staticmethod
    def _sniff(text: str) -> str:
        try:
            return csv.Sniffer().sniff(text[:16_384], delimiters=",;|\t").delimiter
        except csv.Error:
            return ","

    @staticmethod
    def _rows(reader: Iterator[list[str]], columns: list[str]) -> Iterator[Part]:
        for position, row in enumerate(reader, start=1):
            if not any(cell.strip() for cell in row):
                continue
            yield Part("record", "rows", position, record=_record(columns, row))


def _unique_columns(header: list[Any]) -> list[str]:
    columns: list[str] = []
    for index, raw in enumerate(header, start=1):
        name = str(raw).strip() if raw not in (None, "") else f"column_{index}"
        candidate, suffix = name, 2
        while candidate in columns:
            candidate, suffix = f"{name}_{suffix}", suffix + 1
        columns.append(candidate)
    return columns


def _record(columns: list[str], values: list[Any]) -> dict[str, Any]:
    names = columns + [f"column_{index}" for index in range(len(columns) + 1, len(values) + 1)]
    return {name: plain(value) for name, value in zip(names, values, strict=False)}


class JsonParser(_Base):
    """JSON and JSON Lines: a list of objects or each line becomes a record."""

    def __init__(self) -> None:
        super().__init__(
            "json",
            frozenset({".json", ".jsonl", ".ndjson"}),
            frozenset({"application/json", "application/x-ndjson"}),
            version="2",
        )

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        text = decode_text(data)
        if file.extension in {".jsonl", ".ndjson"}:
            return Parsed(metadata={"format": "jsonl"}, parts=self._lines(text))
        document = json.loads(text)
        if isinstance(document, list):
            return Parsed(
                metadata={"format": "json", "items": len(document)},
                parts=(
                    Part("record", "items", position, record=_as_record(item))
                    for position, item in enumerate(document, start=1)
                ),
            )
        return Parsed(
            metadata={"format": "json", "keys": sorted(document)[:100]}
            if isinstance(document, dict)
            else {"format": "json"},
            parts=[Part("record", "document", 1, record=_as_record(document))],
        )

    @staticmethod
    def _lines(text: str) -> Iterator[Part]:
        # Not splitlines(): it also breaks at characters that may stand inside a value.
        for position, line in enumerate(text.split("\n"), start=1):
            if line.strip():
                yield Part("record", "lines", position, record=_as_record(json.loads(line)))


def _as_record(value: Any) -> dict[str, Any]:
    return plain(value) if isinstance(value, Mapping) else {"value": plain(value)}


class _TextExtractor(HTMLParser):
    _SKIP = {"script", "style", "noscript", "template"}
    _BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.chunks: list[str] = []
        self.title = ""
        self._skipping = 0
        self._in_title = False
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP:
            self._skipping += 1
        elif tag == "title":
            self._in_title = True
        elif tag == "meta":
            values = dict(attrs)
            name = values.get("name") or values.get("property")
            if name and values.get("content"):
                self.meta[name.lower()] = str(values["content"])
        if tag in self._BLOCK:
            self.chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP and self._skipping:
            self._skipping -= 1
        elif tag == "title":
            self._in_title = False
        if tag in self._BLOCK:
            self.chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif not self._skipping:
            self.chunks.append(data)

    def text(self) -> str:
        joined = "".join(self.chunks)
        lines = (re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in joined.splitlines())
        return "\n".join(line for line in lines if line)


def html_text(markup: str) -> tuple[str, str, dict[str, str]]:
    """Return the visible text, title and meta tags of an HTML document."""
    extractor = _TextExtractor()
    extractor.feed(markup)
    extractor.close()
    return extractor.text(), extractor.title.strip(), extractor.meta


class HtmlParser(_Base):
    """HTML pages: visible text, the title and meta tags."""

    def __init__(self) -> None:
        super().__init__(
            "html",
            frozenset({".html", ".htm", ".xhtml"}),
            frozenset({"text/html", "application/xhtml+xml"}),
        )

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        text, title, meta = html_text(decode_text(data))
        return Parsed(metadata={"title": title, **meta}, parts=text_chunks(text, "body"))


class PdfParser(_Base):
    """PDF documents: document information and one text part per page."""

    def __init__(self) -> None:
        super().__init__("pdf", frozenset({".pdf"}), frozenset({"application/pdf"}))

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        metadata: dict[str, Any] = {"pages": len(reader.pages), "encrypted": reader.is_encrypted}
        info = reader.metadata or {}
        for key, value in info.items():
            metadata[str(key).lstrip("/").lower()] = plain(value)
        return Parsed(metadata=metadata, parts=self._pages(reader))

    @staticmethod
    def _pages(reader: Any) -> Iterator[Part]:
        for position, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            if text.strip():
                yield Part("text", "page", position, text=text)


class SpreadsheetParser(_Base):
    """Excel workbooks: one record per row of each sheet, keyed by its first row."""

    def __init__(self) -> None:
        super().__init__(
            "spreadsheet",
            frozenset({".xlsx", ".xlsm"}),
            frozenset(
                {
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    "application/vnd.ms-excel.sheet.macroenabled.12",
                }
            ),
        )

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        from openpyxl import load_workbook

        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        properties = workbook.properties
        metadata = {
            "sheets": workbook.sheetnames,
            "title": properties.title,
            "creator": properties.creator,
            "created": plain(properties.created),
            "modified": plain(properties.modified),
            "last_modified_by": properties.lastModifiedBy,
        }
        return Parsed(
            metadata={key: value for key, value in metadata.items() if value not in (None, "")},
            parts=self._rows(workbook),
        )

    @staticmethod
    def _rows(workbook: Any) -> Iterator[Part]:
        try:
            for sheet in workbook.worksheets:
                rows = sheet.iter_rows(values_only=True)
                columns: list[str] | None = None
                for position, row in enumerate(rows, start=1):
                    if not any(value not in (None, "") for value in row):
                        continue
                    if columns is None:
                        columns = _unique_columns(list(row))
                        continue
                    yield Part(
                        "record", f"sheet:{sheet.title}", position, record=_record(columns, row)
                    )
        finally:
            workbook.close()


_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_CORE = {
    "title": "{http://purl.org/dc/elements/1.1/}title",
    "subject": "{http://purl.org/dc/elements/1.1/}subject",
    "creator": "{http://purl.org/dc/elements/1.1/}creator",
    "description": "{http://purl.org/dc/elements/1.1/}description",
    "keywords": "{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}keywords",
    "last_modified_by": "{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}lastModifiedBy",
    "created": "{http://purl.org/dc/terms/}created",
    "modified": "{http://purl.org/dc/terms/}modified",
}


def office_properties(archive: zipfile.ZipFile) -> dict[str, str]:
    """Read the core document properties of an Office Open XML file."""
    try:
        root = ElementTree.fromstring(archive.read("docProps/core.xml"))
    except KeyError:
        return {}
    values = {}
    for key, tag in _CORE.items():
        element = root.find(tag)
        if element is not None and element.text:
            values[key] = element.text.strip()
    return values


class WordParser(_Base):
    """Word documents: properties and one text part per paragraph."""

    def __init__(self) -> None:
        super().__init__(
            "word",
            frozenset({".docx"}),
            frozenset({"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}),
        )

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        archive = zipfile.ZipFile(io.BytesIO(data))
        return Parsed(metadata=office_properties(archive), parts=self._paragraphs(archive))

    @staticmethod
    def _paragraphs(archive: zipfile.ZipFile) -> Iterator[Part]:
        try:
            root = ElementTree.fromstring(archive.read("word/document.xml"))
            position = 0
            for paragraph in root.iter(f"{_WORD}p"):
                text = "".join(node.text or "" for node in paragraph.iter(f"{_WORD}t")).strip()
                if text:
                    position += 1
                    yield Part("text", "body", position, text=text)
        finally:
            archive.close()


class SlidesParser(_Base):
    """PowerPoint decks: properties and one text part per slide."""

    def __init__(self) -> None:
        super().__init__(
            "slides",
            frozenset({".pptx"}),
            frozenset(
                {"application/vnd.openxmlformats-officedocument.presentationml.presentation"}
            ),
        )

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        archive = zipfile.ZipFile(io.BytesIO(data))
        slides = sorted(
            (
                name
                for name in archive.namelist()
                if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)
            ),
            key=lambda name: int(re.sub(r"\D", "", name)),
        )
        return Parsed(
            metadata={**office_properties(archive), "slides": len(slides)},
            parts=self._slides(archive, slides),
        )

    @staticmethod
    def _slides(archive: zipfile.ZipFile, slides: list[str]) -> Iterator[Part]:
        try:
            for name in slides:
                root = ElementTree.fromstring(archive.read(name))
                lines = [
                    "".join(run.text or "" for run in paragraph.iter(f"{_DRAWING}t")).strip()
                    for paragraph in root.iter(f"{_DRAWING}p")
                ]
                text = "\n".join(line for line in lines if line)
                if text:
                    yield Part("text", "slide", int(re.sub(r"\D", "", name)), text=text)
        finally:
            archive.close()


class ImageParser(_Base):
    """Images: size, format and EXIF tags. Text in images needs an OCR parser package."""

    def __init__(self) -> None:
        super().__init__(
            "image",
            frozenset({".png", ".jpg", ".jpeg", ".gif", ".tif", ".tiff", ".bmp", ".webp"}),
            frozenset({"image/*"}),
        )

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        from PIL import ExifTags, Image

        with Image.open(io.BytesIO(data)) as image:
            metadata: dict[str, Any] = {
                "format": image.format,
                "width": image.width,
                "height": image.height,
                "mode": image.mode,
                "frames": getattr(image, "n_frames", 1),
            }
            exif = image.getexif()
            tags = dict(exif.items())
            for ifd in (ExifTags.IFD.Exif, ExifTags.IFD.GPSInfo):
                try:
                    tags.update(exif.get_ifd(ifd))
                except KeyError:
                    continue
            for tag, value in tags.items():
                name = ExifTags.TAGS.get(tag) or ExifTags.GPSTAGS.get(tag) or str(tag)
                cleaned = plain(value)
                if cleaned is not None and name not in {"ExifOffset", "GPSInfo", "MakerNote"}:
                    metadata[f"exif.{name}"] = cleaned
        return Parsed(metadata=metadata)


class EmailParser(_Base):
    """Email messages (.eml): headers, the body as text and attachments as child files."""

    def __init__(self) -> None:
        super().__init__("email", frozenset({".eml"}), frozenset({"message/rfc822"}), version="2")

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        message = email.message_from_bytes(data, policy=email.policy.default)
        assert isinstance(message, EmailMessage)
        metadata: dict[str, Any] = {
            header: str(message[header])
            for header in ("from", "to", "cc", "reply-to", "subject", "date", "message-id")
            if message[header] is not None
        }
        children: list[ChildFile] = []
        for index, attachment in enumerate(message.iter_attachments(), start=1):
            if len(children) >= MAX_CHILDREN:
                break
            name = attachment.get_filename() or f"attachment-{index}"
            if attachment.get_content_type() == "message/rfc822":
                # A forwarded message holds a message, not encoded bytes.
                forwarded: Any = attachment.get_payload(0)
                payload: Any = forwarded.as_bytes()
                name = name if name.lower().endswith(".eml") else f"{name}.eml"
            else:
                payload = attachment.get_payload(decode=True)
            if not isinstance(payload, bytes):
                continue
            children.append(
                ChildFile(
                    name=name.replace("/", "_"),
                    data=payload,
                    media_type=attachment.get_content_type(),
                )
            )
        metadata["attachments"] = len(children)
        return Parsed(metadata=metadata, parts=self._body(message), children=children)

    @staticmethod
    def _body(message: EmailMessage) -> Iterator[Part]:
        body = message.get_body(preferencelist=("plain", "html"))
        if body is None:
            return
        try:
            content = body.get_content()
        except (LookupError, UnicodeError):
            # The message names an encoding Python does not know.
            payload = body.get_payload(decode=True)
            content = decode_text(payload) if isinstance(payload, bytes) else None
        if not isinstance(content, str):
            return
        if body.get_content_subtype() == "html":
            content = html_text(content)[0]
        yield from text_chunks(content, "body")


class ZipParser(_Base):
    """Zip archives: every member becomes a child file, parsed by its own parser."""

    max_member_bytes = 256 * 1024 * 1024

    def __init__(self) -> None:
        super().__init__(
            "zip",
            frozenset({".zip"}),
            frozenset({"application/zip", "application/x-zip-compressed"}),
        )

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = [info for info in archive.infolist() if not info.is_dir()]
            children = [
                ChildFile(name=info.filename, data=archive.read(info))
                for info in members[:MAX_CHILDREN]
                if info.file_size <= self.max_member_bytes
            ]
        return Parsed(
            metadata={"members": len(members), "skipped_members": len(members) - len(children)},
            children=children,
        )


class GzipParser(_Base):
    """A gzip file: what it holds becomes a child file, parsed by its own parser."""

    max_content_bytes = 256 * 1024 * 1024

    def __init__(self) -> None:
        super().__init__(
            "gzip", frozenset({".gz"}), frozenset({"application/gzip", "application/x-gzip"})
        )

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        with gzip.open(io.BytesIO(data)) as stream:
            content = stream.read(self.max_content_bytes + 1)
        if len(content) > self.max_content_bytes:
            raise ValueError(f"holds more than {self.max_content_bytes} bytes")
        name = posixpath.splitext(file.name)[0] or file.name
        return Parsed(children=[ChildFile(name=name, data=content)])


def builtin_parsers() -> list[FileParser]:
    """Return the parsers that ship with phlo-files (the entry point loads this)."""
    return [
        TextParser(),
        LogParser(),
        DelimitedParser(),
        JsonParser(),
        HtmlParser(),
        PdfParser(),
        SpreadsheetParser(),
        WordParser(),
        SlidesParser(),
        ImageParser(),
        EmailParser(),
        ZipParser(),
        GzipParser(),
    ]
