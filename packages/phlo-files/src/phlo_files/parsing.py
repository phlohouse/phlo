"""The file parser contract and how a parser is chosen for a file.

A parser turns the bytes of one file into metadata, content parts and,
for containers such as an email or a zip archive, child files. Parsers are
plain objects that packages register under the ``phlo.file_parsers`` entry
point, so a new format (a lab instrument file, a proprietary log) is a
package of its own and needs no change to phlo-files.

A parser declares what it can read (``extensions`` and ``media_types``) and
a ``priority``. For each file the matching parser with the highest priority
wins; an installed package beats the built-in parser for the same type by
declaring a higher priority. A source can also name the parser to use for a
glob with ``parsers=``.

A parser that knows what the files hold can also fill tables of its own: see
:class:`FilledTable`.
"""

from __future__ import annotations

import fnmatch
import posixpath
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import TYPE_CHECKING, Any, Literal, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping

ENTRY_POINT_GROUP = "phlo.file_parsers"

PartKind = Literal["text", "record"]


@dataclass(frozen=True, slots=True)
class FileInfo:
    """What a parser knows about the file it is reading, besides its bytes."""

    path: str
    name: str
    media_type: str
    size: int | None = None

    @property
    def extension(self) -> str:
        """Return the lower-case extension with its dot, or an empty string."""
        return posixpath.splitext(self.name)[1].lower()


@dataclass(frozen=True, slots=True)
class Part:
    """One piece of a file's content.

    ``kind`` is ``"text"`` for prose (a page, an email body, a log line) and
    ``"record"`` for one row of a table (a CSV line, a spreadsheet row), which
    carries its values in ``record``. ``section`` names where in the file the
    part sits (``page``, ``sheet:Orders``, ``body``) and ``position`` orders
    parts within it, starting at 1.
    """

    kind: PartKind
    section: str
    position: int
    text: str | None = None
    record: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class ChildFile:
    """A file inside another file: an email attachment or an archive member."""

    name: str
    data: bytes
    media_type: str | None = None


@dataclass(frozen=True, slots=True)
class FilledTable:
    """A table that a parser fills from every file it reads.

    A parser lists them in ``tables`` and returns the rows of one file in
    ``Parsed.tables``. ``schema`` is a pyarrow schema of the parser's own
    columns; phlo-files adds which file and which row of it a row came from.

    The table is what the files say now, so it is loaded whole each time. It
    stays as it was while any file that the parser reads cannot be read, so
    ``parse`` must raise for a file whose rows would be wrong or missing.
    """

    name: str
    schema: Any
    description: str | None = None


@dataclass(slots=True)
class Parsed:
    """The result of parsing one file.

    ``parts`` may be a generator: phlo reads it only when it extracts content,
    so a parser should do its expensive work (every page, every row) there and
    keep ``metadata`` cheap.
    """

    metadata: dict[str, Any] = field(default_factory=dict)
    parts: Iterable[Part] = ()
    children: list[ChildFile] = field(default_factory=list)
    tables: Mapping[str, Iterable[Mapping[str, Any]]] = field(default_factory=dict)


@runtime_checkable
class FileParser(Protocol):
    """A parser for one or more file formats.

    ``name`` identifies the parser in the catalogue; change ``version`` when
    its output changes so files are parsed again.
    """

    @property
    def name(self) -> str:
        """The parser's catalogue name."""
        ...

    @property
    def version(self) -> str:
        """Changes whenever the parser's output changes."""
        ...

    @property
    def extensions(self) -> frozenset[str]:
        """File extensions this parser reads, such as ``.pdf``."""
        ...

    @property
    def media_types(self) -> frozenset[str]:
        """Media types this parser reads; ``text/*`` style wildcards allowed."""
        ...

    @property
    def priority(self) -> int:
        """Higher wins when several parsers match a file."""
        ...

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        """Parse one file."""
        ...


class ParserError(ValueError):
    """A parser is missing, invalid or named twice."""


def filled_tables(parser: FileParser) -> tuple[FilledTable, ...]:
    """Return the tables a parser fills; most fill none."""
    return tuple(getattr(parser, "tables", ()))


def _matches_media_type(declared: frozenset[str], media_type: str) -> bool:
    if media_type in declared:
        return True
    major = media_type.split("/", 1)[0]
    return f"{major}/*" in declared


def _validate(parser: Any, origin: str) -> FileParser:
    missing = [
        attribute
        for attribute in ("name", "version", "extensions", "media_types", "priority", "parse")
        if not hasattr(parser, attribute)
    ]
    if missing:
        raise ParserError(f"File parser from {origin} is missing {', '.join(missing)}")
    if not isinstance(parser.name, str) or not parser.name:
        raise ParserError(f"File parser from {origin} has no name")
    return parser


def _load_entry_point(entry_point: Any) -> list[FileParser]:
    loaded = entry_point.load()
    # A parser class, or a factory returning parsers, is called; an instance is used as is.
    value = (
        loaded()
        if isinstance(loaded, type) or (callable(loaded) and not hasattr(loaded, "parse"))
        else loaded
    )
    items = value if isinstance(value, (list, tuple)) else [value]
    return [_validate(item, f"entry point {entry_point.name!r}") for item in items]


class ParserRegistry:
    """The parsers a run can use, and the choice of parser for each file."""

    def __init__(self, parsers: Iterable[FileParser]) -> None:
        self._parsers: dict[str, FileParser] = {}
        for parser in parsers:
            if parser.name in self._parsers:
                raise ParserError(f"Two file parsers are named {parser.name!r}")
            self._parsers[parser.name] = parser

    @classmethod
    def installed(cls) -> ParserRegistry:
        """Load every parser registered under the ``phlo.file_parsers`` entry point."""
        parsers: list[FileParser] = []
        for entry_point in sorted(
            entry_points(group=ENTRY_POINT_GROUP), key=lambda item: item.name
        ):
            parsers.extend(_load_entry_point(entry_point))
        return cls(parsers)

    def names(self) -> list[str]:
        """Return the names of the parsers, sorted."""
        return sorted(self._parsers)

    def get(self, name: str) -> FileParser:
        """Return the parser with this name or raise ParserError listing the installed ones.

        ``name:choice`` asks the parser called ``name`` for the variant that
        its ``choose`` method knows as ``choice``.
        """
        if name in self._parsers:
            return self._parsers[name]
        base, _, choice = name.partition(":")
        choose = getattr(self._parsers.get(base), "choose", None)
        if choice and choose is not None:
            parser = self._parsers[name] = _validate(choose(choice), f"parser {base!r}")
            return parser
        installed = ", ".join(self.names()) or "none"
        raise ParserError(
            f"No file parser named {name!r} is installed. Installed parsers: {installed}."
        )

    def choose(
        self, file: FileInfo, overrides: Mapping[str, str] | None = None
    ) -> FileParser | None:
        """Return the parser for a file, or None when no installed parser reads it.

        An override (a glob matched against the path, mapped to a parser name)
        wins; otherwise the matching parser with the highest priority, then one
        that names the extension over one that only matches the media type,
        then by name so the choice never depends on install order.
        """
        for pattern, name in (overrides or {}).items():
            if fnmatch.fnmatch(file.path, pattern) or fnmatch.fnmatch(file.name, pattern):
                return self.get(name)
        extension = file.extension
        candidates = [
            parser
            for parser in self._parsers.values()
            if (extension and extension in parser.extensions)
            or _matches_media_type(parser.media_types, file.media_type)
        ]
        if not candidates:
            return None
        return sorted(
            candidates,
            key=lambda parser: (
                -parser.priority,
                0 if extension and extension in parser.extensions else 1,
                parser.name,
            ),
        )[0]


def iter_parts(parts: Iterable[Part], limit: int | None) -> Iterator[Part]:
    """Yield at most ``limit`` parts, so one huge file cannot exhaust a run."""
    for index, part in enumerate(parts):
        if limit is not None and index >= limit:
            return
        yield part
