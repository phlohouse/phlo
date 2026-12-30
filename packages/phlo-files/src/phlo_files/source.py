"""Catalogue files, extract their content and work out what changed.

A files source has two tables. The catalogue holds one row per file
(attachments and archive members included, each pointing at its parent)
with its version, the parser that read it and the parser's metadata. A
version names the bytes and the parser that read them, so what an older
parser made of the same bytes is an earlier version, like that of older bytes. The
content table holds the text and table rows a parser extracted, each row
naming the file and the exact version it came from.

Both stages compare the location with what they loaded last time and touch
only new, changed or deleted files. A file whose size and modified time are
unchanged is not read at all; one whose bytes hash to the same version is
not parsed again.

A parser can also fill tables of its own. Those hold what the files say now, so
each load reads every file of that parser again and replaces the whole table.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import posixpath
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import pyarrow as pa
from phlo.exceptions import PhloConfigError
from phlo.operations.load_positions import position_to_read, position_to_write

from phlo_files.locations import ListedFile, Location, matches, media_type_for, open_location
from phlo_files.parsing import (
    FileInfo,
    FileParser,
    FilledTable,
    Parsed,
    ParserRegistry,
    filled_tables,
    iter_parts,
)
from phlo_files.secrets import SecretLookup, project_root
from phlo_files.state import StateFile

if TYPE_CHECKING:
    from pathlib import Path

MAX_DEPTH = 3

CATALOGUE_SCHEMA = pa.schema(
    [
        pa.field("file_id", pa.string(), nullable=False),
        pa.field("source", pa.string()),
        pa.field("location", pa.string()),
        pa.field("path", pa.string()),
        pa.field("name", pa.string()),
        pa.field("extension", pa.string()),
        pa.field("media_type", pa.string()),
        pa.field("size_bytes", pa.int64()),
        pa.field("modified_at", pa.timestamp("us", tz="UTC")),
        pa.field("version", pa.string()),
        pa.field("parent_file_id", pa.string()),
        pa.field("parser", pa.string()),
        pa.field("parser_version", pa.string()),
        pa.field("metadata", pa.string()),
        pa.field("status", pa.string()),
        pa.field("error", pa.string()),
        pa.field("first_seen_at", pa.timestamp("us", tz="UTC")),
        pa.field("changed_at", pa.timestamp("us", tz="UTC")),
        pa.field("deleted_at", pa.timestamp("us", tz="UTC")),
    ]
)

CONTENT_SCHEMA = pa.schema(
    [
        pa.field("content_id", pa.string(), nullable=False),
        pa.field("source", pa.string()),
        pa.field("file_id", pa.string()),
        pa.field("file_version", pa.string()),
        pa.field("path", pa.string()),
        pa.field("parser", pa.string()),
        pa.field("kind", pa.string()),
        pa.field("section", pa.string()),
        pa.field("position", pa.int64()),
        pa.field("text", pa.string()),
        pa.field("record", pa.string()),
        pa.field("extracted_at", pa.timestamp("us", tz="UTC")),
    ]
)

# Which file, and which row of it, a row of a parser's own table came from.
ORIGIN_COLUMNS = (
    pa.field("row_key", pa.string(), nullable=False),
    pa.field("file_id", pa.string()),
    pa.field("file_path", pa.string()),
    pa.field("file_version", pa.string()),
    pa.field("file_row", pa.int64()),
)

# Statuses in the catalogue.
PARSED = "parsed"
UNPARSED = "unparsed"
ERROR = "error"
TOO_LARGE = "too_large"
DELETED = "deleted"

# The version of a file whose bytes phlo may not read.
UNREADABLE = "unreadable"


def file_id(source: str, path: str) -> str:
    """Return the stable id of a file: the same path in the same source keeps its id."""
    return hashlib.sha256(f"{source}\0{path}".encode()).hexdigest()[:32]


def table_part(table: str) -> str:
    """Name the state that a parser's own table keeps."""
    return f"table_{table}"


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _parse_iso(value: Any) -> datetime | None:
    return datetime.fromisoformat(value) if isinstance(value, str) and value else None


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str, ensure_ascii=False)


@dataclass(frozen=True)
class FilesSourceConfig:
    """Everything a files source was declared with."""

    name: str
    location: str
    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    credentials: Mapping[str, Any] | None = None
    options: Mapping[str, Any] | None = None
    parsers: Mapping[str, str] = field(default_factory=dict)
    max_file_bytes: int = 100 * 1024 * 1024
    max_parts_per_file: int | None = 1_000_000
    hook: Callable[..., Any] | None = None


@dataclass
class _Visit:
    """What the catalogue stage learnt about one file."""

    path: str
    info: FileInfo
    fingerprint: str | None
    modified_at: datetime | None
    parent: str | None = None


class FilesSource:
    """Run the catalogue and content stages of one declared source."""

    def __init__(
        self,
        config: FilesSourceConfig,
        *,
        registry: ParserRegistry | None = None,
        root: Path | None = None,
        secrets: SecretLookup | None = None,
    ) -> None:
        self.config = config
        self._registry = registry
        self._root = root
        self._secrets = secrets
        self._pending: dict[str, dict[str, Any] | None] = {}
        self._display: str | None = None
        # The branch that the current run writes to, when it is not the live one.
        self.ref: str | None = None

    # Shared helpers -------------------------------------------------

    @property
    def root(self) -> Path:
        """Return the project root the state lives under."""
        return self._root or project_root()

    @property
    def registry(self) -> ParserRegistry:
        """Return the installed parsers, loaded once."""
        if self._registry is None:
            self._registry = ParserRegistry.installed()
        return self._registry

    def _state(self, part: str, ref: str | None = None) -> StateFile:
        kept = StateFile.for_source(self.root, self.config.name, part)
        return StateFile(position_to_read(kept.path, ref, self.root))

    def open(self) -> Location:
        """Open the location, resolving its secrets now."""
        location = open_location(
            self.config.location,
            self.config.credentials,
            self.config.options,
            self._secrets or SecretLookup(self.root),
            self.root,
        )
        self._display = location.display
        return location

    def listed(self, location: Location) -> list[ListedFile]:
        """List the files the include and exclude globs select, sorted by path."""
        selected = [
            item
            for item in location.list()
            if matches(item.path, self.config.include, self.config.exclude)
        ]
        return sorted(selected, key=lambda item: item.path)

    def commit(self, part: str) -> None:
        """Save the state a successful write of ``part`` reached."""
        entries = self._pending.pop(part, None)
        if entries is not None:
            kept = StateFile.for_source(self.root, self.config.name, part)
            StateFile(position_to_write(kept.path, self.ref)).save(entries)

    def discard(self, part: str) -> None:
        """Forget the state a failed write would have reached."""
        self._pending.pop(part, None)

    # Watching -------------------------------------------------------

    def change_key(self) -> str | None:
        """Return a key naming changes not loaded yet, or None when up to date."""
        catalogue = self._state("catalogue").load()
        content = self._state("content").load()
        has_content = self.has_content()
        location = self.open()
        try:
            listing = self.listed(location)
            opened = [
                item.path
                for item in listing
                if catalogue.get(item.path, {}).get("version") == UNREADABLE
                and _can_read(location, item.path)
            ]
        finally:
            location.close()
        known = {
            path: entry.get("fingerprint")
            for path, entry in catalogue.items()
            if entry.get("parent") is None and entry.get("status") != DELETED
        }
        current = {item.path: item.fingerprint for item in listing}
        behind = sorted(
            path
            for path, entry in catalogue.items()
            if has_content
            and entry.get("status") == PARSED
            and content.get(path) != _reading(entry)
        )
        for parser, table in self.filled():
            files = self._filled_from(parser, catalogue)
            if files and files != self._state(table_part(table.name)).load():
                behind.append(table_part(table.name))
        if any(self._read_differently(item, catalogue) for item in listing if item.path in known):
            behind.append("parsers")
        behind += opened
        if current == known and not behind:
            return None
        digest = hashlib.sha256(_json([sorted(current.items()), behind]).encode()).hexdigest()
        return digest[:24]

    # Catalogue ------------------------------------------------------

    def catalogue_rows(self, *, full_refresh: bool = False) -> Iterator[dict[str, Any]]:
        """Yield catalogue rows for new, changed and deleted files.

        The state those rows lead to is held until :meth:`commit`.
        """
        previous = self._state("catalogue", self.ref).load()
        entries: dict[str, Any] = {}
        now = _now()
        location = self.open()
        try:
            listing = self.listed(location)
            seen: set[str] = set()
            for item in listing:
                seen.add(item.path)
                before = previous.get(item.path)
                unchanged = (
                    not full_refresh
                    and before is not None
                    and before.get("status") != DELETED
                    and before.get("fingerprint") == item.fingerprint
                    and before.get("version") != UNREADABLE
                    and not self._read_differently(item, previous)
                )
                if unchanged:
                    _carry(previous, entries, item.path)
                    continue
                yield from self._catalogue_file(
                    location, item, previous, entries, now, full_refresh
                )
            for path, before in previous.items():
                if before.get("parent") is None and path not in seen:
                    yield from self._delete(path, previous, entries, now)
        finally:
            location.close()
        self._pending["catalogue"] = entries

    def _catalogue_file(
        self,
        location: Location,
        item: ListedFile,
        previous: dict[str, Any],
        entries: dict[str, Any],
        now: datetime,
        full_refresh: bool,
    ) -> Iterator[dict[str, Any]]:
        info = FileInfo(path=item.path, name=item.name, media_type=item.media_type, size=item.size)
        visit = _Visit(item.path, info, item.fingerprint, item.modified_at)
        if item.size is not None and item.size > self.config.max_file_bytes:
            version = "size:" + hashlib.sha256(item.fingerprint.encode()).hexdigest()
            yield self._row(
                visit,
                version,
                None,
                {},
                TOO_LARGE,
                _too_large(item.size, self.config.max_file_bytes),
                previous,
                entries,
                now,
            )
            return
        try:
            data = location.read(item.path)
        except FileNotFoundError:
            # Gone since it was listed. The next run no longer lists it.
            if item.path in previous:
                _carry(previous, entries, item.path)
            return
        except PermissionError as exc:
            # One closed file must not keep all the others out. Every run tries it again.
            before = previous.get(item.path) or {}
            if before.get("version") == UNREADABLE:
                _carry(previous, entries, item.path)
                return
            error = f"{type(exc).__name__}: the file cannot be opened"
            yield self._row(visit, UNREADABLE, None, {}, ERROR, error, previous, entries, now)
            return
        version = hashlib.sha256(data).hexdigest()
        before = previous.get(item.path)
        if (
            not full_refresh
            and before is not None
            and before.get("status") != DELETED
            and before.get("version") == version
            and not self._read_differently(item, previous)
        ):
            # Touched, not changed: remember the new fingerprint, write nothing.
            _carry(previous, entries, item.path)
            entries[item.path] = {**before, "fingerprint": item.fingerprint}
            return
        yield from self._catalogue_bytes(visit, data, version, previous, entries, now, depth=0)

    def _catalogue_bytes(
        self,
        visit: _Visit,
        data: bytes,
        version: str,
        previous: dict[str, Any],
        entries: dict[str, Any],
        now: datetime,
        *,
        depth: int,
    ) -> Iterator[dict[str, Any]]:
        parser = self.registry.choose(visit.info, self.config.parsers)
        parsed: Parsed | None = None
        error: str | None = None
        status = UNPARSED
        metadata: dict[str, Any] = {}
        if parser is not None:
            try:
                parsed = parser.parse(data, visit.info)
                metadata = dict(parsed.metadata)
                status = PARSED
            except Exception as exc:  # noqa: BLE001  # reason: a bad file is recorded, not fatal
                status, error = ERROR, f"{type(exc).__name__}: {exc}"
        try:
            metadata.update(self._hook_metadata(visit.info, metadata))
        except Exception as exc:  # noqa: BLE001  # reason: the hook's failure is recorded per file
            status, error = ERROR, f"metadata hook failed: {type(exc).__name__}: {exc}"
        yield self._row(visit, version, parser, metadata, status, error, previous, entries, now)
        old_children = {
            path for path, entry in previous.items() if entry.get("parent") == visit.path
        }
        new_children: set[str] = set()
        if parsed is not None and depth < MAX_DEPTH:
            for child in parsed.children:
                child_path = _child_path(visit.path, child.name, new_children)
                new_children.add(child_path)
                name = posixpath.basename(child.name) or child.name
                child_info = FileInfo(
                    path=child_path,
                    name=name,
                    media_type=child.media_type or media_type_for(name),
                    size=len(child.data),
                )
                child_visit = _Visit(child_path, child_info, None, visit.modified_at, visit.path)
                if len(child.data) > self.config.max_file_bytes:
                    yield self._row(
                        child_visit,
                        "size:" + hashlib.sha256(child.data[:1024]).hexdigest(),
                        None,
                        {},
                        TOO_LARGE,
                        _too_large(len(child.data), self.config.max_file_bytes),
                        previous,
                        entries,
                        now,
                    )
                    continue
                child_version = hashlib.sha256(child.data).hexdigest()
                yield from self._catalogue_bytes(
                    child_visit, child.data, child_version, previous, entries, now, depth=depth + 1
                )
        for path in sorted(old_children - new_children):
            yield from self._delete(path, previous, entries, now)

    def _read_differently(self, item: ListedFile, previous: Mapping[str, Any]) -> bool:
        """Whether an unchanged file would now be read by another parser, or read at all.

        A parser package was installed or upgraded, or ``parsers`` or
        ``max_file_bytes`` was changed, since the file was catalogued.
        """
        before = previous[item.path]
        if before.get("version") == UNREADABLE:
            return False
        if before.get("status") == TOO_LARGE:
            return item.size is not None and item.size <= self.config.max_file_bytes
        if item.size is not None and item.size > self.config.max_file_bytes:
            return False
        info = FileInfo(path=item.path, name=item.name, media_type=item.media_type, size=item.size)
        tree = [(info, before), *self._children(item.path, previous)]
        return any(self._other_parser(info, entry) for info, entry in tree)

    def _children(
        self, path: str, previous: Mapping[str, Any]
    ) -> Iterator[tuple[FileInfo, Mapping[str, Any]]]:
        for child, entry in previous.items():
            if child.startswith(f"{path}#") and entry.get("status") not in (DELETED, TOO_LARGE):
                yield _info(child, entry), entry

    def _other_parser(self, info: FileInfo, entry: Mapping[str, Any]) -> bool:
        parser = self.registry.choose(info, self.config.parsers)
        if parser is None:
            # Its parser was removed. What was read stays.
            return False
        # State written before parser versions were kept is from their first one.
        return parser.name != entry.get("parser") or parser.version != entry.get(
            "parser_version", "1"
        )

    def _hook_metadata(self, info: FileInfo, metadata: Mapping[str, Any]) -> Mapping[str, Any]:
        hook = self.config.hook
        if hook is None or not inspect.signature(hook).parameters:
            return {}
        extra = hook(info, dict(metadata))
        if extra is None:
            return {}
        if not isinstance(extra, Mapping):
            raise TypeError("the source function must return a mapping of metadata or None")
        return extra

    def _row(
        self,
        visit: _Visit,
        version: str,
        parser: FileParser | None,
        metadata: Mapping[str, Any],
        status: str,
        error: str | None,
        previous: dict[str, Any],
        entries: dict[str, Any],
        now: datetime,
    ) -> dict[str, Any]:
        before = previous.get(visit.path) or {}
        first_seen = (
            _parse_iso(before.get("first_seen_at")) if before.get("status") != DELETED else None
        )
        first_seen = first_seen or now
        parser_name, parser_version = (parser.name, parser.version) if parser else (None, None)
        row_version = f"{version}-{parser_name}-{parser_version}" if status == PARSED else version
        if (version, parser_name, parser_version) == tuple(
            before.get(key) for key in ("version", "parser", "parser_version")
        ) and before.get("status") == status:
            # Read as before: its content rows keep the version they were written with.
            row_version = _row_version(before)
        entries[visit.path] = {
            "fingerprint": visit.fingerprint,
            "version": version,
            "row_version": row_version,
            "status": status,
            "parent": visit.parent,
            "first_seen_at": _iso(first_seen),
            "name": visit.info.name,
            "media_type": visit.info.media_type,
            "parser": parser_name,
            "parser_version": parser_version,
            "error": error,
        }
        return {
            "file_id": file_id(self.config.name, visit.path),
            "source": self.config.name,
            "location": self._display,
            "path": visit.path,
            "name": visit.info.name,
            "extension": visit.info.extension or None,
            "media_type": visit.info.media_type,
            "size_bytes": visit.info.size,
            "modified_at": visit.modified_at,
            "version": row_version,
            "parent_file_id": file_id(self.config.name, visit.parent) if visit.parent else None,
            "parser": parser_name,
            "parser_version": parser_version,
            "metadata": _json(metadata),
            "status": status,
            "error": error,
            "first_seen_at": first_seen,
            "changed_at": now,
            "deleted_at": None,
        }

    def _delete(
        self, path: str, previous: dict[str, Any], entries: dict[str, Any], now: datetime
    ) -> Iterator[dict[str, Any]]:
        before = previous[path]
        if before.get("status") == DELETED:
            entries[path] = before
            return
        entries[path] = {**before, "status": DELETED, "fingerprint": None}
        name = str(before.get("name") or posixpath.basename(path))
        parent = before.get("parent")
        yield {
            "file_id": file_id(self.config.name, path),
            "source": self.config.name,
            "location": self._display,
            "path": path,
            "name": name,
            "extension": posixpath.splitext(name)[1].lower() or None,
            "media_type": before.get("media_type"),
            "size_bytes": None,
            "modified_at": None,
            "version": _row_version(before),
            "parent_file_id": file_id(self.config.name, parent) if parent else None,
            "parser": before.get("parser"),
            "parser_version": None,
            "metadata": _json({}),
            "status": DELETED,
            "error": None,
            "first_seen_at": _parse_iso(before.get("first_seen_at")),
            "changed_at": now,
            "deleted_at": now,
        }
        for child, entry in previous.items():
            if entry.get("parent") == path:
                yield from self._delete(child, previous, entries, now)

    # Content --------------------------------------------------------

    def content_rows(self, *, full_refresh: bool = False) -> Iterator[dict[str, Any]]:
        """Yield content rows for every parsed file whose version is not loaded yet."""
        catalogue = self._state("catalogue", self.ref).load()
        done = {} if full_refresh else self._state("content", self.ref).load()
        entries = {
            path: version
            for path, version in done.items()
            if catalogue.get(path, {}).get("status") == PARSED
            and _reading(catalogue[path]) == version
        }
        pending = {
            path
            for path, entry in catalogue.items()
            if entry.get("status") == PARSED and entries.get(path) != _reading(entry)
        }
        if pending:
            location = self.open()
            try:
                tops = sorted({_top(path, catalogue) for path in pending})
                for top in tops:
                    yield from self._extract_tree(location, top, catalogue, pending, entries)
            finally:
                location.close()
        self._pending["content"] = entries

    def _extract_tree(
        self,
        location: Location,
        top: str,
        catalogue: dict[str, Any],
        pending: set[str],
        entries: dict[str, Any],
    ) -> Iterator[dict[str, Any]]:
        try:
            data = location.read(top)
        except FileNotFoundError:
            return
        if hashlib.sha256(data).hexdigest() != catalogue[top].get("version"):
            # Changed since the catalogue ran; the next run catalogues it first.
            return
        stack: list[tuple[str, bytes, int]] = [(top, data, 0)]
        while stack:
            path, payload, depth = stack.pop()
            entry = catalogue.get(path) or {}
            if entry.get("status") != PARSED:
                continue
            info = _info(path, entry, len(payload))
            parser = self.registry.get(str(entry["parser"]))
            wanted = path in pending
            try:
                parsed = parser.parse(payload, info)
                if wanted:
                    yield from self._content(path, entry, parser, parsed)
            except Exception as exc:  # noqa: BLE001  # reason: a bad file becomes an error row
                if wanted:
                    yield self._content_row(
                        path,
                        entry,
                        parser.name,
                        "error",
                        "error",
                        1,
                        f"{type(exc).__name__}: {exc}",
                        None,
                    )
                    entries[path] = _reading(entry)
                continue
            if wanted:
                entries[path] = _reading(entry)
            if depth < MAX_DEPTH:
                used: set[str] = set()
                for child in parsed.children:
                    child_path = _child_path(path, child.name, used)
                    used.add(child_path)
                    if any(p == child_path or p.startswith(child_path + "#") for p in pending):
                        stack.append((child_path, child.data, depth + 1))

    def _content(
        self, path: str, entry: Mapping[str, Any], parser: FileParser, parsed: Parsed
    ) -> Iterator[dict[str, Any]]:
        for part in iter_parts(parsed.parts, self.config.max_parts_per_file):
            yield self._content_row(
                path,
                entry,
                parser.name,
                part.kind,
                part.section,
                part.position,
                part.text,
                _json(part.record) if part.record is not None else None,
            )

    def _content_row(
        self,
        path: str,
        entry: Mapping[str, Any],
        parser: str,
        kind: str,
        section: str,
        position: int,
        text: str | None,
        record: str | None,
    ) -> dict[str, Any]:
        version = _row_version(entry)
        identity = file_id(self.config.name, path)
        content_id = hashlib.sha256(
            f"{identity}\0{version}\0{section}\0{position}".encode()
        ).hexdigest()[:32]
        return {
            "content_id": content_id,
            "source": self.config.name,
            "file_id": identity,
            "file_version": version,
            "path": path,
            "parser": parser,
            "kind": kind,
            "section": section,
            "position": position,
            "text": text,
            "record": record,
            "extracted_at": _now(),
        }

    # A parser's own tables ------------------------------------------

    def filled(self) -> list[tuple[str, FilledTable]]:
        """Return the tables that the parsers named in ``parsers`` fill, with the parser's name."""
        named = dict.fromkeys(self.config.parsers.values())
        return [(name, table) for name in named for table in filled_tables(self.registry.get(name))]

    def has_content(self) -> bool:
        """Whether some file can have text and rows of its own, beyond what its parser fills."""
        fills = {glob for glob, by in self.config.parsers.items() if by in dict(self.filled())}
        return not self.config.include or not set(self.config.include) <= fills

    def _files_of(self, parser: str, catalogue: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
        """Return the catalogued files that a parser reads or should have read."""
        found = {}
        for path, entry in catalogue.items():
            if entry.get("status") == DELETED:
                continue
            chosen = self.registry.choose(_info(path, entry), self.config.parsers)
            if chosen is not None and chosen.name == parser:
                found[path] = entry
        return found

    def _filled_from(self, parser: str, catalogue: Mapping[str, Any]) -> dict[str, str]:
        """Return the files that a parser read, with the version of each."""
        return {
            path: _reading(entry)
            for path, entry in self._files_of(parser, catalogue).items()
            if entry.get("status") == PARSED
        }

    def table_rows(self, parser: str, table: str) -> Iterator[dict[str, Any]] | None:
        """Return every row of a parser's own table, or None while it has had no file.

        Raises when a file cannot be read, because the rows returned are the
        whole table: leaving that file out would delete its rows.
        """
        catalogue = self._state("catalogue", self.ref).load()
        files = self._files_of(parser, catalogue)
        unread = sorted(path for path, entry in files.items() if entry.get("status") != PARSED)
        if unread:
            first = files[unread[0]]
            why = first.get("error") or str(first.get("status"))
            others = f" {len(unread) - 1} more cannot be read either." if unread[1:] else ""
            raise PhloConfigError(
                message=f"{table} was not loaded: {unread[0]}: {why}{others}",
                suggestions=[
                    "Correct the file, or move it out of the folder",
                    f"{self.config.name}_files says what is wrong with each file, in error",
                ],
            )
        if not files:
            if self._state(table_part(table), self.ref).load():
                raise PhloConfigError(
                    message=f"{table} was not loaded: none of its files are left in "
                    f"{self._display or self.config.location}",
                    suggestions=["Put a file back, or drop the table if it is no longer wanted"],
                )
            return None
        return self._table_rows(table, catalogue, files)

    def _table_rows(
        self, table: str, catalogue: Mapping[str, Any], files: Mapping[str, Mapping[str, Any]]
    ) -> Iterator[dict[str, Any]]:
        location = self.open()
        try:
            for top in sorted({_top(path, catalogue) for path in files}):
                yield from self._tree_rows(table, top, location.read(top), catalogue, files)
        finally:
            location.close()
        self._pending[table_part(table)] = {path: _reading(entry) for path, entry in files.items()}

    def _tree_rows(
        self,
        table: str,
        top: str,
        data: bytes,
        catalogue: Mapping[str, Any],
        files: Mapping[str, Mapping[str, Any]],
    ) -> Iterator[dict[str, Any]]:
        stack: list[tuple[str, bytes]] = [(top, data)]
        while stack:
            path, payload = stack.pop()
            entry = catalogue[path]
            info = _info(path, entry, len(payload))
            chosen = self.registry.choose(info, self.config.parsers)
            assert chosen is not None  # It was read when it was catalogued.
            try:
                parsed = chosen.parse(payload, info)
            except Exception as exc:
                # Changed since it was catalogued; the next run says so in the catalogue too.
                raise PhloConfigError(message=f"{table} was not loaded: {path}: {exc}") from exc
            if path in files:
                version = f"{hashlib.sha256(payload).hexdigest()}-{chosen.name}-{chosen.version}"
                identity = file_id(self.config.name, path)
                for number, row in enumerate(parsed.tables.get(table, ()), start=1):
                    yield {
                        "row_key": hashlib.sha256(f"{identity}\0{number}".encode()).hexdigest()[
                            :32
                        ],
                        "file_id": identity,
                        "file_path": path,
                        "file_version": version,
                        "file_row": number,
                        **row,
                    }
            used: set[str] = set()
            for child in parsed.children:
                child_path = _child_path(path, child.name, used)
                used.add(child_path)
                if any(p == child_path or p.startswith(child_path + "#") for p in files):
                    stack.append((child_path, child.data))


def _info(path: str, entry: Mapping[str, Any], size: int | None = None) -> FileInfo:
    """Describe a catalogued file to the parsers."""
    return FileInfo(
        path=path,
        name=str(entry.get("name") or posixpath.basename(path)),
        media_type=str(entry.get("media_type") or media_type_for(path)),
        size=size,
    )


def _can_read(location: Location, path: str) -> bool:
    """Whether a file that was closed to phlo has been opened; its times don't show that."""
    try:
        location.read(path)
    except OSError:
        return False
    return True


def _row_version(entry: Mapping[str, Any]) -> str:
    """The version that the tables hold for a file."""
    # Rows written before versions named the parser hold the hash alone.
    return str(entry.get("row_version") or entry.get("version"))


def _reading(entry: Mapping[str, Any]) -> str:
    """Name a file's version and the parser that read it: what its content rows came from."""
    version = str(entry.get("version"))
    if entry.get("parser_version") is None:
        return version  # State written before parser versions were kept.
    return f"{version} {entry.get('parser')} {entry['parser_version']}"


def _carry(previous: dict[str, Any], entries: dict[str, Any], path: str) -> None:
    """Keep a file's state and its children's unchanged."""
    entries[path] = previous[path]
    for child, entry in previous.items():
        if entry.get("parent") == path:
            _carry(previous, entries, child)


def _child_path(parent: str, name: str, used: set[str] | Sequence[str]) -> str:
    base = f"{parent}#{name}"
    candidate, suffix = base, 2
    while candidate in used:
        candidate, suffix = f"{base}~{suffix}", suffix + 1
    return candidate


def _top(path: str, catalogue: Mapping[str, Any]) -> str:
    while (parent := (catalogue.get(path) or {}).get("parent")) is not None:
        path = parent
    return path


def _too_large(size: int, limit: int) -> str:
    return f"{size} bytes is larger than max_file_bytes ({limit}); catalogued without parsing"
