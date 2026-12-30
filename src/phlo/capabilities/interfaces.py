"""Runtime capability interfaces used by capability providers.

Declares the Protocol contracts every provider-backed capability must satisfy
(table stores, versioned catalogues, snapshot-promotion catalogues, ingestion
checkpoint stores, governance, authn/authz, orchestration, query engines,
maintenance, lineage sinks) plus the neutral dataclasses exchanged across them.
Imported by phlo-api (observatory lineage), phlo-dagster (framework definitions),
and phlo-delta; builds its object inventory on phlo.capabilities.inventory.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, NoReturn, Protocol, runtime_checkable

from phlo.capabilities.history import HistoryPolicy
from phlo.capabilities.inventory import ObjectInventory


def _unsupported(provider: object, operation: str) -> NoReturn:
    """Fail an optional protocol operation that ``provider`` does not offer."""
    raise NotImplementedError(f"{type(provider).__name__} does not support {operation}")


@dataclass(frozen=True, slots=True)
class TableStoreSupport:
    """Explicit support metadata for table-store adapters."""

    supports_refs: bool = False
    partition_transforms: frozenset[str] = frozenset({"identity"})
    supports_snapshots: bool = False
    supports_compaction: bool = False
    supports_vacuum: bool = False
    schema_policies: frozenset[str] = frozenset()
    supports_history: bool = False
    # ``merge_parquet`` also takes a list of columns that identify a row together.
    supports_composite_merge_key: bool = False
    # Plans compaction, snapshot expiry and orphan cleanup before it runs them:
    # MaintenanceTableStore and MaintenanceRetentionStore.
    supports_planned_maintenance: bool = False
    # Change-merge features (change_detection, soft_delete, current_view).
    merge_policies: frozenset[str] = frozenset()

    def supports_partition_transform(self, transform: str) -> bool:
        return transform in self.partition_transforms


@dataclass(frozen=True, slots=True)
class TableStateObservation:
    """Provider-neutral table readback returned by an optional observer."""

    state: str
    revision: str | None = None
    schema_hash: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class TableStateObserver(Protocol):
    """Optional capability for authoritative table-state readback."""

    def observe_table_state(
        self, *, table_name: str, override_ref: str | None = None
    ) -> TableStateObservation | dict[str, Any]:
        """Return present, absent, or unavailable normalized table state."""
        ...


@runtime_checkable
class TableSchemaObserver(Protocol):
    """Optional capability to read a table's current columns as an Arrow schema."""

    def observe_table_schema(self, *, table_name: str, override_ref: str | None = None) -> Any:
        """Return the table's ``pyarrow.Schema`` on the ref, or ``None`` when it is absent."""
        ...


class StaleTableRevision(ValueError):
    """The table changed since the caller confirmed its revision."""


@runtime_checkable
class TableRemovalStore(Protocol):
    """Optional table-store capability to take a whole table away."""

    def drop_table(self, *, table_name: str, override_ref: str | None = None) -> bool:
        """Remove the table from ``override_ref``; return whether it was there."""
        ...


class TableNameTaken(ValueError):
    """There is a table of that name, so a dropped one cannot have it back."""


@dataclass(frozen=True, slots=True)
class DroppedTable:
    """A table that was dropped and can still be brought back.

    ``table`` is ``namespace.table``, the name that it had. ``drop_id`` tells
    this drop from others of the same name; only the store reads it.
    ``dropped_by`` is the person, where the store knows. ``location`` is the
    file that describes the table, for a catalogue that keeps one.
    ``kept_until`` is when the store deletes the table for good, where that is
    known.
    """

    table: str
    drop_id: str
    dropped_at: datetime
    dropped_by: str | None = None
    location: str | None = None
    kept_until: datetime | None = None


@runtime_checkable
class DroppedTableStore(Protocol):
    """Optional table-store capability to bring back a table after it was dropped.

    A store finds these tables in the history that it keeps anyway, so a table
    that something else dropped is there too. A table that was renamed, or
    replaced in one step, was not dropped.
    """

    def dropped_tables(
        self,
        *,
        since: datetime | None = None,
        table_name: str | None = None,
        ignored: Callable[[str], bool] | None = None,
        override_ref: str | None = None,
    ) -> Iterator[DroppedTable]:
        """Yield the tables that can be brought back, the last one dropped first.

        A name comes once, with its latest drop. ``since`` leaves out older
        drops, ``table_name`` every other table, and ``ignored`` the names that
        it is true for.
        """
        ...

    def names_in_use(self, names: Collection[str], *, override_ref: str | None = None) -> set[str]:
        """Return those of ``names`` that ``restore_dropped_table`` would find taken.

        That is any table, and a view or what else the store keeps under the name.
        """
        ...

    def restore_dropped_table(
        self,
        *,
        dropped: DroppedTable,
        as_name: str | None = None,
        by: str | None = None,
        override_ref: str | None = None,
    ) -> str:
        """Bring ``dropped`` back, under ``as_name`` or its old name, and return that name.

        It comes back with the rows, columns and layout that it had when it was
        dropped. ``by`` is the person who asked, for its history. Raises
        :class:`TableNameTaken` when there is a table of that name,
        ``LookupError`` when its files are gone, and ``PermissionError`` when
        the ref refuses direct writes.
        """
        ...


@dataclass(frozen=True, slots=True)
class TableSize:
    """What one table takes up in storage.

    ``bytes`` and ``files`` are the data as it is now. ``old_bytes`` is data that
    only earlier versions of the table use, and ``freeable_bytes`` the most that
    goes when versions older than the time someone asked about are deleted. ``notes_bytes`` is what the
    table format wrote about the table. None means that the store cannot say.
    """

    table: str
    bytes: int
    files: int
    old_bytes: int | None = None
    old_files: int | None = None
    freeable_bytes: int | None = None
    notes_bytes: int | None = None


@dataclass(frozen=True, slots=True)
class FilesHome:
    """Where a table store keeps its files.

    ``url`` is a folder on disk or an address such as ``s3://bucket/folder/``, and
    ``endpoint`` the service that bucket is at, or None for a folder.
    ``in_project`` says that the project's own disk or services hold it.
    """

    url: str
    endpoint: str | None = None
    in_project: bool = True


@dataclass(frozen=True, slots=True)
class BucketAddress:
    """A folder in an S3-compatible bucket outside the project, and the keys to it."""

    url: str
    region: str
    endpoint: str
    access_key: str = field(repr=False)
    secret_key: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class CopiedFiles:
    """What was copied, and what was there already from an attempt before."""

    files: int
    bytes: int
    already_there: int = 0


class FilesMoveError(RuntimeError):
    """The files cannot go there; the message says why, for a person."""


class FilesMove(Protocol):
    """A planned move of a store's files. Until its settings are written, nothing changed."""

    @property
    def source(self) -> FilesHome:
        """Where the files are."""
        ...

    @property
    def target(self) -> FilesHome:
        """Where they go."""
        ...

    @property
    def settings(self) -> Mapping[str, str | None]:
        """The entries of ``env:`` in phlo.yaml that make the store look there; None removes one."""
        ...

    @property
    def secrets(self) -> Mapping[str, str | None]:
        """The project secrets that go with them; None removes one."""
        ...

    def check(self) -> None:
        """Write, read, list and delete at the target, and refuse one that is in use.

        Raises :class:`FilesMoveError`.
        """
        ...

    def copy(self, *, progress: Callable[[str], None]) -> CopiedFiles:
        """Copy every file that is not at the target yet; the source is only read.

        Done again, it copies only what came since. Raises :class:`FilesMoveError`.
        """
        ...

    def try_tables(self) -> int:
        """Read from every table at the target, and return how many there are.

        Raises :class:`FilesMoveError`.
        """
        ...

    def finish(self) -> None:
        """Note the new place wherever the store wrote down the old one."""
        ...


@runtime_checkable
class MovableFilesStore(Protocol):
    """Optional table-store capability: its files can move to a bucket and back.

    For a store whose tables stay the same, with their history, when all of their files
    are in another place (``phlo storage use``).
    """

    def files_home(self) -> FilesHome:
        """Where the files are now."""
        ...

    def plan_files_move(self, bucket: BucketAddress | None) -> FilesMove:
        """Plan the move to ``bucket``, or with None to the project's own disk or services."""
        ...


@dataclass(frozen=True, slots=True)
class CatalogueHome:
    """The database at a service that keeps a table store's catalogue now.

    ``place`` says it as a person reads it, such as "the MotherDuck database shop".
    """

    service: str
    database: str
    place: str


@dataclass(frozen=True, slots=True)
class CatalogueService:
    """A service that a table store can keep its catalogue at, as people are told of it.

    ``name`` is the word in ``phlo storage use NAME``, and ``title`` what the service calls
    itself. ``token_help`` says how to get an access token, at ``token_url``. ``changes`` and
    ``stays`` are whole sentences: what keeping the catalogue there makes different, such as
    slower queries, and what it leaves alone.
    """

    name: str
    title: str
    token_help: str
    token_url: str | None = None
    changes: tuple[str, ...] = ()
    stays: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class HostedCatalogue:
    """A database at a service that keeps a table store's catalogue, and the way in.

    ``service`` is the :attr:`CatalogueService.name` of the service.
    ``share_files`` gives the service the keys of the bucket the files are in, so
    that it can read the tables itself.
    """

    service: str
    database: str
    token: str = field(repr=False)
    share_files: bool = True


class CatalogueMoveError(RuntimeError):
    """The catalogue cannot go there; the message says why, for a person."""


class CatalogueMove(Protocol):
    """A planned move of a store's catalogue. Until its settings are written, nothing changed.

    Nothing may write tables from :meth:`copy` on, since what is written then stays behind.
    """

    @property
    def source(self) -> str:
        """Where the catalogue is, as a person reads it."""
        ...

    @property
    def target(self) -> str:
        """Where it goes, as a person reads it."""
        ...

    @property
    def settings(self) -> Mapping[str, str | None]:
        """The entries of ``env:`` in phlo.yaml that make the store look there; None removes one."""
        ...

    @property
    def secrets(self) -> Mapping[str, str | None]:
        """The project secrets that go with them; None removes one."""
        ...

    def check(self) -> None:
        """Try the target, and refuse one that is in use. Raises :class:`CatalogueMoveError`."""
        ...

    def copy(self) -> None:
        """Make the catalogue at the target. Raises :class:`CatalogueMoveError`."""
        ...

    def try_tables(self) -> int:
        """Read from every table through the target, and return how many there are.

        Raises :class:`CatalogueMoveError`.
        """
        ...

    def abandon(self) -> None:
        """Remove what :meth:`copy` made at the target."""
        ...

    def finish(self) -> None:
        """Do what is left once the settings are in place."""
        ...


@runtime_checkable
class MovableCatalogueStore(Protocol):
    """Optional table-store capability: a service can keep its catalogue, and give it back.

    The tables stay the same, with their history, and their files stay where they are
    (``phlo storage use NAME``, with the name of one of :meth:`catalogue_services`).
    """

    def catalogue_services(self) -> Sequence[CatalogueService]:
        """The services that can keep the catalogue."""
        ...

    def catalogue_home(self) -> CatalogueHome | None:
        """Where the catalogue is, when a service keeps it."""
        ...

    def plan_catalogue_move(self, to: HostedCatalogue | None) -> CatalogueMove:
        """Plan the move to a service, or with None back into the project.

        Raises :class:`CatalogueMoveError` where the store cannot use that service.
        """
        ...


@dataclass(frozen=True, slots=True)
class LakeSize:
    """What the tables take up, and what is in storage beside them.

    ``loose_bytes`` belongs to no table that is there now: removed tables,
    branches, and what a cut-off write left behind. ``one_history`` says that
    the store keeps one history for all tables, so deleting the old versions of
    one deletes those of every table.
    """

    tables: tuple[TableSize, ...]
    loose_bytes: int | None = None
    loose_files: int | None = None
    one_history: bool = False
    problems: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TableColumn:
    """One column of a table, with its type as the store names it."""

    name: str
    type: str
    required: bool


@dataclass(frozen=True, slots=True)
class TableDetails:
    """What a table is made of. A part that a store does not have is empty."""

    columns: tuple[TableColumn, ...]
    location: str | None = None
    snapshot_id: int | str | None = None
    format_version: int | None = None
    # Each column that says in which folder a row goes, and what is done to it first.
    partitioning: tuple[tuple[str, str], ...] = ()
    properties: Mapping[str, str] = field(default_factory=dict)


@runtime_checkable
class TableInventory(Protocol):
    """Optional table-store capability to say which tables there are (``phlo tables``)."""

    def list_table_names(self, *, override_ref: str | None = None) -> list[str]:
        """Return every table as ``namespace.table``."""
        ...

    def describe_table(self, *, table_name: str, override_ref: str | None = None) -> TableDetails:
        """Say what a table that exists is made of."""
        ...


@runtime_checkable
class TableFolderStore(Protocol):
    """Optional table-store capability: a table's files are in ``<root>/<schema>/<table>``.

    ``phlo authz sync`` opens those folders to the people whom a rule about the table names.
    """

    def table_root(self) -> str:
        """Return the folder that holds the schemas, as a URL such as ``s3://lake/warehouse``."""
        ...


@runtime_checkable
class TableSizeStore(Protocol):
    """Optional table-store capability to say what tables take up, and join small files."""

    def list_table_names(self) -> list[str]:
        """Return every table as ``namespace.table``."""
        ...

    def lake_size(
        self, *, older_than_hours: int, table_names: Collection[str] | None = None
    ) -> LakeSize:
        """Measure every table, or only ``table_names``; a table that is not there is left out."""
        ...

    def join_small_files(self, *, table_name: str) -> None:
        """Rewrite the table's small files as larger ones; its rows stay the same.

        Raises when the store refused or failed, with a message for a person.
        """
        ...


@runtime_checkable
class DefinitionsReloader(Protocol):
    """Optional orchestrator capability to pick up changed pipeline files when asked.

    An orchestrator that watches the project's files needs none of this.
    """

    async def reload_definitions(self, location: str) -> None:
        """Load the project's pipeline files again, returning once they are in use."""
        ...


@runtime_checkable
class TableRevisionStore(Protocol):
    """Optional table-store capability for reading and rolling back tables per ref.

    ``get_catalog(ref)`` returns a catalogue whose ``load_table(identifier)`` gives
    a snapshot table (``snapshots()``, ``current_snapshot()``, ``schemas()``,
    ``metadata`` and ``metadata_location``), the shape Iceberg tables have.
    """

    def get_catalog(self, override_ref: str | None = None) -> Any:
        """Return the table catalogue for ``override_ref`` (or the store's ref)."""
        ...

    def rollback_table(
        self,
        *,
        table_name: str,
        snapshot_id: int,
        ref: str,
        expected_metadata_location: str | None = None,
    ) -> dict[str, Any]:
        """Roll ``table_name`` on ``ref`` back to ``snapshot_id``.

        Raises :class:`StaleTableRevision` when the table no longer has
        ``expected_metadata_location`` and ``PermissionError`` when ``ref``
        refuses direct writes.
        """
        ...


@runtime_checkable
class ArrowSchemaTableStore(Protocol):
    """Optional capability to derive the store's table schema from a ``pyarrow.Schema``.

    Lets an engine that stages Arrow data create the destination table without a
    hand-written schema.
    """

    def schema_from_arrow(self, arrow_schema: Any) -> Any:
        """Return the provider's schema object for ``arrow_schema``."""
        ...


@runtime_checkable
class ColumnBoundTableStore(Protocol):
    """Optional capability to read the largest committed value of a column.

    Lets an engine that stages data resume an incremental load from what the
    destination already holds, instead of from engine-private state.
    """

    def max_column_value(
        self, *, table_name: str, column: str, override_ref: str | None = None
    ) -> Any:
        """Return the maximum of ``column``, or ``None`` when the table or column is empty or absent."""
        ...


@dataclass(frozen=True, slots=True)
class EngineSecret:
    """A credential an embedded engine registers for its session before attaching.

    ``kind`` names the engine's credential type (for DuckDB, a secret ``TYPE``
    such as ``s3``) and ``options`` its parameters. Secrets live only as long as
    the engine's connection; nothing is written to disk.
    """

    kind: str
    options: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class EngineFilesystem:
    """A filesystem an embedded engine reads remote files through, from its host language.

    For a store the engine cannot reach natively (DuckDB and Google Cloud
    Storage, say), ``protocol`` names an fsspec implementation and ``options``
    its arguments; the engine registers ``fsspec.filesystem(protocol,
    **options)`` on each connection. ``options`` may carry credentials.
    """

    protocol: str
    options: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class EngineAttachment:
    """How an embedded query engine opens a table store's tables in its own process.

    ``path`` is what the engine attaches (for DuckDB, an ``ATTACH`` target such as
    ``ducklake:sqlite:/lake/catalog.sqlite``), ``alias`` the catalogue name the tables
    then live under, ``options`` the attach options, ``extensions`` the engine
    extensions to load first, and ``secrets`` the credentials the engine needs to
    reach the store's catalogue and files (for example object storage).
    ``schema`` is the schema unqualified names resolve in, for a catalogue that
    has no default schema of its own. ``locations`` are the folders and URL prefixes
    the engine reads while querying (the catalogue's endpoint, the table files),
    so a connection locked away from every other file or URL can still reach them.
    ``filesystems`` are the fsspec filesystems the engine registers to read the
    table files when no secret of its own reaches them. ``path_is_secret`` says
    the path itself carries a credential (a database password in a connection
    string), so an engine never writes it to a file in the project. ``turn``
    is for a store whose users in one process must not overlap freely: the
    engine enters what it returns for as long as it has the store attached.
    ``prepare`` makes a store that nothing has written to yet ready to attach;
    the engine calls it before it attaches the store, and before it enters
    ``turn``. The copy of a ref is there already, so it needs none.
    ``commit_note`` is for a store that keeps who made each version of a table:
    it returns the SQL that signs the open transaction with a name and a note.
    ``settings`` are what the engine is given once, after its extensions are loaded
    and before it attaches anything. They may carry credentials, such as the token
    of a hosted catalogue, so an engine keeps their values as it keeps ``secrets``.
    """

    alias: str
    path: str
    options: Mapping[str, Any] = field(default_factory=dict)
    extensions: tuple[str, ...] = ()
    secrets: tuple[EngineSecret, ...] = ()
    schema: str | None = None
    locations: tuple[str, ...] = ()
    filesystems: tuple[EngineFilesystem, ...] = ()
    path_is_secret: bool = False
    turn: Callable[[], AbstractContextManager[None]] | None = field(default=None, compare=False)
    prepare: Callable[[], None] | None = field(default=None, compare=False)
    commit_note: Callable[[str, str], str] | None = field(default=None, compare=False)
    settings: Mapping[str, str] = field(default_factory=dict, repr=False)


@runtime_checkable
class EngineAttachableTableStore(Protocol):
    """Optional capability: the store's tables can be attached by an embedded engine.

    An engine that runs in the caller's process (rather than as a service) asks
    the selected table store how to attach it. A store that cannot serve the
    named engine returns ``None``; the engine then refuses instead of guessing.
    """

    def engine_attachment(
        self, engine: str, *, read_only: bool = False, ref: str | None = None
    ) -> EngineAttachment | None:
        """Return the attachment for ``engine`` (for example ``"duckdb"``), or ``None``.

        ``ref`` names another state of the tables than the live one, such as a
        private copy (:class:`LakeCopyStore`). A store that cannot attach it
        returns ``None`` or raises; it never answers with the live tables.
        """
        ...


@runtime_checkable
class LakeCopyStore(Protocol):
    """Optional table-store capability: make a private copy of all its tables.

    A copy starts as the tables are at that moment, without copying their data
    files, and takes writes the live tables never see. Copies are named by a
    try ref (``phlo.capabilities.refs``). While a copy exists the store keeps
    every data file the copy reads, whatever clean-up runs on the live tables.
    A table store on a versioned catalogue needs none of this: phlo branches the
    catalogue for it (``phlo.capabilities.lake_copies``).
    """

    def create_lake_copy(self, ref: str, *, source: str) -> None:
        """Make the copy ``ref`` of ``source`` (the live ref, or another copy)."""
        ...

    def list_lake_copies(self) -> list[str]:
        """Return the refs of every copy that exists."""
        ...

    def drop_lake_copy(self, ref: str) -> None:
        """Delete the copy and the data only it wrote; a missing one is fine."""
        ...


@runtime_checkable
class BuildSnapshotStore(Protocol):
    """Optional capability: squash the history a multi-statement build leaves behind.

    In a store whose history is catalogue-wide (DuckLake), every statement of a
    transform build commits its own snapshot, so a build of a hundred models
    leaves a hundred half-built states. A transform runner takes a marker
    before the build and reports every build's end to the store, which drops
    the build's intermediate snapshots in the build's ``schemas`` when it
    succeeded. The state before the build and the state it left stay, and so
    do other writers' commits; a store that cannot tell a build's snapshots
    from another build's keeps everything.
    """

    def build_snapshot_marker(self) -> Any:
        """Record that a build starts and return an opaque marker for it."""
        ...

    def squash_build_snapshots(
        self, marker: Any, *, schemas: Collection[str], succeeded: bool = True
    ) -> dict[str, Any]:
        """Record the build's end and, if it succeeded, expire its intermediate snapshots.

        Returns at least ``snapshots_expired`` (an int).
        """
        ...


@runtime_checkable
class FileTableRegistrar(Protocol):
    """Optional query-engine capability: make a table that lives as files queryable by name.

    Some table formats keep everything in the table's own directory and have no
    catalogue service (Delta Lake, for one). A table store for such a format
    announces each table it creates, and an engine that implements this makes
    it queryable. Neither names the other.
    """

    def register_file_table(self, *, table_format: str, table_name: str, location: str) -> bool:
        """Make ``table_name`` (``namespace.table``) at ``location`` queryable.

        Returns ``False`` when the engine cannot read ``table_format``.
        Registering a table that is already registered is not an error.
        """
        ...


@dataclass(frozen=True)
class TableExport:
    """One table's current rows, written as Parquet files by its table store.

    ``schema`` is a ``pyarrow.Schema`` that keeps the table's NOT NULL columns;
    ``partition_spec`` lists ``(column, transform)`` pairs the store can recreate.
    """

    table_name: str
    schema: Any
    files: tuple[Path, ...]
    rows: int
    partition_spec: tuple[tuple[str, str], ...] = ()


@runtime_checkable
class TableTransferStore(Protocol):
    """Optional capability to copy tables between table stores.

    ``phlo migrate tables`` exports each table from one store and imports it
    into another, so a project can move (for example from DuckLake to Iceberg)
    without re-reading its sources. Only current rows move: each store keeps
    its own snapshot history.
    """

    def list_table_names(self, *, override_ref: str | None = None) -> list[str]:
        """Return every table as ``namespace.table``."""
        ...

    def export_table(
        self, *, table_name: str, directory: Path, override_ref: str | None = None
    ) -> TableExport:
        """Write the table's current rows as Parquet files under ``directory``."""
        ...

    def import_table(
        self,
        *,
        export: TableExport,
        replace: bool = False,
        override_ref: str | None = None,
    ) -> dict[str, int]:
        """Create ``export.table_name`` with its schema and load the exported rows.

        Refuses a table that already has rows unless ``replace`` is set.
        """
        ...

    def count_rows(self, *, table_name: str, override_ref: str | None = None) -> int:
        """Return the table's exact current row count."""
        ...


@runtime_checkable
class OutsideTableStore(Protocol):
    """Optional capability of a table store that can be somewhere else than the project.

    A backup holds the project's own services and files. When the tables are not in
    those, a copy of the backup would show the tables of now, so whoever reads tables
    from a backup asks first.
    """

    def outside_backup(self) -> str | None:
        """Where the tables are, when no backup of the project holds them; else None."""
        ...


@runtime_checkable
class HistoryTableStore(Protocol):
    """Opt into atomic immutable history writes with snapshot-guarded comparison.

    Providers must reject unsupported policies, compare all files as one batch,
    and retry complete operations, never an unchecked append alone.
    """

    def history_parquet(
        self,
        *,
        table_name: str,
        data_paths: list[Path],
        policy: HistoryPolicy,
        override_ref: str | None = None,
        schema_policy: Literal["strict", "additive", "drop_extra"] = "strict",
    ) -> dict[str, int]:
        """Insert unseen versions and report incoming inserted/skipped/conflicting rows."""
        ...


@runtime_checkable
class ChangeMergeTableStore(Protocol):
    """Optional capability: a merge that writes only changed rows and soft-deletes missing keys.

    The store declares the features it implements in
    ``TableStoreSupport.merge_policies``; see :mod:`phlo.capabilities.change_merge`.
    Nothing is committed when no row is inserted, changed or deleted.
    """

    def change_merge_parquet(
        self,
        *,
        table_name: str,
        data_path: str | Path,
        unique_key: str,
        policy: Any,
        override_ref: str | None = None,
        deduplication_method: str | None = None,
        deduplication_order_by: str | None = None,
        schema_policy: Literal["strict", "additive", "drop_extra"] = "strict",
    ) -> dict[str, int]:
        """Merge by ``unique_key`` under ``policy`` (a ``ChangeMergePolicy``).

        Returns ``rows_inserted`` (new keys), ``rows_updated`` (changed or
        returning keys), ``rows_unchanged`` and ``rows_deleted`` (soft-deleted).
        """
        ...


@runtime_checkable
class TableStore(Protocol):
    """Protocol for table-store providers used by ingestion components.

    Required methods: ``ensure_table``, ``append_parquet``, ``merge_parquet``.
    Extended operations (``overwrite_parquet``, ``delete_rows``, ``compact``,
    ``list_snapshots``, ``rollback_to_snapshot``, ``vacuum``) raise
    ``NotImplementedError`` by default so providers opt in incrementally.
    """

    @property
    def support(self) -> TableStoreSupport:
        """Return explicit support metadata for this table-store adapter."""
        return TableStoreSupport()

    def ensure_table(
        self,
        *,
        table_name: str,
        schema: Any,
        partition_spec: Any = None,
        override_ref: str | None = None,
    ) -> Any:
        """Ensure a destination table exists."""

    def append_parquet(
        self,
        *,
        table_name: str,
        data_path: str | Path,
        override_ref: str | None = None,
    ) -> dict[str, int]:
        """Append staged parquet data to a destination table."""

    def merge_parquet(
        self,
        *,
        table_name: str,
        data_path: str | Path,
        unique_key: str,
        override_ref: str | None = None,
        deduplication_method: str | None = None,
        deduplication_order_by: str | None = None,
    ) -> dict[str, int]:
        """Merge staged parquet data into a destination table.

        ``deduplication_method`` (``"first"``/``"last"``) and
        ``deduplication_order_by`` control deterministic batch-local
        deduplication of rows sharing ``unique_key``. Providers that cannot
        honor an explicitly requested option must reject it loudly rather than
        silently ignoring it.
        """

    def overwrite_parquet(
        self,
        *,
        table_name: str,
        data_path: str | Path,
        override_ref: str | None = None,
    ) -> dict[str, int]:
        """Overwrite a table with staged parquet data."""
        _unsupported(self, "overwrite_parquet")

    def delete_rows(
        self,
        *,
        table_name: str,
        predicate: str,
        override_ref: str | None = None,
    ) -> dict[str, int]:
        """Delete rows matching a predicate expression."""
        _unsupported(self, "delete_rows")

    def compact(
        self,
        *,
        table_name: str,
        override_ref: str | None = None,
    ) -> dict[str, Any]:
        """Compact small files in a table."""
        _unsupported(self, "compact")

    def list_snapshots(
        self,
        *,
        table_name: str,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """List recent table snapshots for time-travel queries."""
        _unsupported(self, "list_snapshots")

    def rollback_to_snapshot(
        self,
        *,
        table_name: str,
        snapshot_id: int | str,
    ) -> dict[str, Any]:
        """Roll back a table to a previous snapshot."""
        _unsupported(self, "rollback_to_snapshot")

    def vacuum(
        self,
        *,
        table_name: str,
        retain_hours: int = 168,
    ) -> dict[str, Any]:
        """Remove orphan files older than the retention period."""
        _unsupported(self, "vacuum")


@runtime_checkable
class RetentionTableStore(Protocol):
    """Optional capability to enforce a retention policy on a table.

    A table-store plugin declares it with ``CapabilitySupport.supports_row_delete``
    (the two row methods) and ``supports_snapshot_expiry`` (``expire_history``).
    The store formats the age cutoff for the column's own type, so callers never
    build a predicate.
    """

    def count_rows_older_than(
        self,
        *,
        table_name: str,
        column: str,
        cutoff: datetime,
        override_ref: str | None = None,
    ) -> int:
        """Return how many rows have ``column`` before the timezone-aware ``cutoff``."""
        ...

    def delete_rows_older_than(
        self,
        *,
        table_name: str,
        column: str,
        cutoff: datetime,
        override_ref: str | None = None,
    ) -> dict[str, int]:
        """Delete rows with ``column`` before ``cutoff``; return ``rows_deleted``."""
        ...

    def expire_history(
        self,
        *,
        table_name: str,
        older_than_hours: int,
        dry_run: bool = True,
        override_ref: str | None = None,
    ) -> dict[str, Any]:
        """Expire table history older than the window, so deleted rows are unreadable.

        Returns ``status`` (``planned``, ``succeeded``, ``noop`` or ``blocked``),
        ``snapshots_expired`` (planned when ``dry_run``), optionally
        ``files_removed`` and ``bytes_removed`` (storage no live state reaches
        any more, planned when ``dry_run``) and a ``detail`` message.
        """
        ...


@runtime_checkable
class SchemaPolicyTableStore(TableStore, Protocol):
    """Optional write-policy contract for stores advertising ``schema_policies``.

    Additive writes add nullable fields only, never migrate existing definitions.
    Advertised policies must be accepted by every supported write operation.
    Runtime protocol checks do not validate signatures; callers also check the
    selected methods before sending a policy keyword.
    """

    def ensure_table(
        self,
        *,
        table_name: str,
        schema: Any,
        partition_spec: Any = None,
        override_ref: str | None = None,
        schema_policy: Literal["strict", "additive", "drop_extra"] = "strict",
    ) -> Any:
        """Validate a declaration without publishing additive evolution."""
        ...

    def append_parquet(
        self,
        *,
        table_name: str,
        data_path: str | Path,
        override_ref: str | None = None,
        schema_policy: Literal["strict", "additive", "drop_extra"] = "strict",
    ) -> dict[str, int]:
        """Validate and append using an advertised schema policy."""
        ...

    def merge_parquet(
        self,
        *,
        table_name: str,
        data_path: str | Path,
        unique_key: str,
        override_ref: str | None = None,
        deduplication_method: str | None = None,
        deduplication_order_by: str | None = None,
        schema_policy: Literal["strict", "additive", "drop_extra"] = "strict",
    ) -> dict[str, int]:
        """Validate and merge using an advertised schema policy."""
        ...

    def overwrite_parquet(
        self,
        *,
        table_name: str,
        data_path: str | Path,
        override_ref: str | None = None,
        schema_policy: Literal["strict", "additive", "drop_extra"] = "strict",
    ) -> dict[str, int]:
        """Validate and overwrite if the provider supports replacement."""
        _unsupported(self, "overwrite_parquet")


class IndependentReviewRequired(PermissionError):
    """A catalogue cannot prove classification or consume required human review."""


@dataclass(frozen=True, slots=True)
class CommitMetadata:
    """Who made a catalogue change and why, recorded on the commit that publishes it.

    ``authors`` names the person or service that triggered the change;
    ``properties`` carries provenance such as the run ID, the job or asset
    selection and the code version. Catalogues that keep commit history record
    both on the commit that makes the change visible on the target.
    """

    authors: tuple[str, ...] = ()
    properties: Mapping[str, str] = field(default_factory=dict)


@runtime_checkable
class VersionedCatalog(Protocol):
    """Protocol for optional catalog/versioning providers.

    Providers opt in when they support explicit branch lifecycle management
    for versioned analytical storage.
    """

    def list_branches(self) -> list[Any]:
        """List known branch references."""
        ...

    def get_branch_hash(self, name: str) -> str | None:
        """Resolve the current hash for a branch."""
        ...

    def create_branch(
        self, name: str, from_ref: str = "main", *, from_hash: str | None = None
    ) -> str | None:
        """Create a new branch from an existing reference, at ``from_hash`` when given."""
        ...

    def merge_branch(
        self,
        source: str,
        target: str = "main",
        *,
        message: str | None = None,
        expected_target_hash: str | None = None,
        expected_source_hash: str | None = None,
        commit_meta: CommitMetadata | None = None,
    ) -> bool:
        """Merge normally, or publish pinned source/target hashes with strict CAS.

        ``commit_meta`` records who triggered the change and why on the commit
        that publishes it. A pinned publication with ``commit_meta`` may leave
        the target at a commit other than the source hash whose content is
        exactly the source's. Such providers also offer
        ``published_source_hash(ref, commit_hash)``, which maps that commit
        back to the source hash it published, and
        ``was_published(ref, source_hash=, since_hash=)``, which says whether
        the ref's history since a commit holds that publication (None when it
        cannot tell).
        """
        ...

    def delete_branch(self, name: str, *, expected_hash: str | None = None) -> bool:
        """Delete a branch reference."""
        ...


@dataclass(frozen=True, slots=True)
class PrivateRunAsset:
    """How one asset ended in a private run."""

    key: str
    status: Literal["success", "failed", "skipped"]
    duration_seconds: float | None = None
    error: str | None = None
    failed_checks: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PrivateRunResult:
    """What a private run did.

    ``partition`` is the partition it built, None when nothing in it is
    partitioned. ``next_scheduled`` is when the project next runs any of the
    assets for real, when the orchestrator knows.
    """

    run_id: str | None
    partition: str | None
    assets: tuple[PrivateRunAsset, ...]
    error: str | None = None
    next_scheduled: datetime | None = None


@runtime_checkable
class PrivateRunOrchestrator(Protocol):
    """Optional orchestrator capability: run assets on a private copy of the lakehouse.

    The run uses the orchestrator's own execution of the project's assets, on
    the ref it is given. It leaves no trace the orchestrator acts on: no
    materialisation is recorded for the live assets, and nothing that watches
    for one (sensors, schedules, alerts, promotion) sees it. Hooks run only if
    they declare ``private_runs`` (``phlo.plugins.hooks.HookRegistration``).
    """

    def run_privately(
        self, assets: Sequence[str], *, ref: str, partition: str | None = None
    ) -> PrivateRunResult:
        """Run exactly ``assets`` on ``ref`` and return how each ended.

        Without ``partition``, partitioned assets run for the latest complete
        one. A failed asset is reported in the result rather than raised.
        """
        ...


@runtime_checkable
class CodeReloadOrchestrator(Protocol):
    """Optional orchestrator capability: load the project's files again when they changed.

    An orchestrator that watches the files itself needs none of this.
    """

    def reload_command(self) -> Sequence[str]:
        """The command that does it, for the service of ``exec_service_name``."""
        ...


@runtime_checkable
class InterruptedRuns(Protocol):
    """Optional orchestrator capability: say which runs nothing works on any more.

    A run whose process was killed, or whose machine went off, says nothing
    about its end, so without this it is shown as running until it has been
    quiet for long.
    """

    def interrupted_runs(self) -> Mapping[str, str]:
        """The ids of those runs, each with the command that carries on with it."""
        ...


class HeldProject(Protocol):
    """The project whose code a deploy is changing, as an orchestrator sees it."""

    @property
    def root(self) -> Path:
        """The project's folder on this machine."""
        ...

    @property
    def hold_id(self) -> str:
        """This hold's id, the one in the hold the project's folder has."""
        ...

    def ask(self, module: str, *arguments: str) -> Mapping[str, Any]:
        """Run ``python -m module`` where the project's runs execute.

        Returns the JSON object it printed last, and raises when it fails.
        """
        ...


@runtime_checkable
class CodeDeployOrchestrator(Protocol):
    """Optional orchestrator capability: change the project's code between runs.

    ``phlo deploy`` places a hold in the project's folder
    (``phlo.deploy.hold``), stops :meth:`services_starting_runs`, and calls
    :meth:`hold_runs` until nothing runs. It then changes the code, restarts
    the services that have the project mounted, asks for :meth:`loaded_assets`
    and calls :meth:`release_runs`, also when it returns to the old code.
    """

    def services_starting_runs(self) -> Sequence[str]:
        """Services that only start runs and never execute one; stopped during the hold."""
        ...

    def hold_runs(self, project: HeldProject) -> Sequence[str]:
        """Keep every new run waiting, and name the runs that are still going.

        Called again and again until it returns nothing. What becomes due
        meanwhile is not lost: it starts once the hold is over.
        """
        ...

    def release_runs(self, project: HeldProject) -> None:
        """Let runs start again; harmless when nothing was held."""
        ...

    def loaded_assets(self, project: HeldProject) -> int:
        """Load the project as the orchestrator does; how many assets it has, or raise."""
        ...


@dataclass(frozen=True, slots=True)
class WakeTime:
    """Something that starts at set times."""

    # Five fields, on the clock of ``timezone``.
    cron: str
    timezone: str


@dataclass(frozen=True, slots=True)
class Activity:
    """What an orchestrator is doing, by name."""

    # Runs that are going, and those that are about to start.
    runs: tuple[str, ...] = ()
    # What has to become ready before it can say what is due, such as a process that starts.
    starting: tuple[str, ...] = ()


@runtime_checkable
class SleepingOrchestrator(Protocol):
    """Optional orchestrator capability: run on a machine that sleeps between loads.

    The machine wakes for :meth:`wake_times` and sleeps once :meth:`activity` is empty. It then
    holds the runs as a deploy does, so the orchestrator also needs
    :class:`CodeDeployOrchestrator`. What was missed has to start when it is awake again.
    """

    def wake_times(self, project: HeldProject) -> Sequence[WakeTime]:
        """When the project's schedules start something, without those that were stopped."""
        ...

    def watches(self, project: HeldProject) -> Sequence[str]:
        """What it only sees while it is awake, such as a source it watches."""
        ...

    def activity(self, project: HeldProject, *, since: float) -> Activity:
        """What goes on now. ``since`` is when the machine woke, in seconds since 1970.

        Something is starting until every schedule and watched source was looked at after that.
        """
        ...


@dataclass(frozen=True, slots=True)
class CandidateSnapshot:
    """One run-scoped candidate result awaiting release promotion.

    ``namespace`` is the immutable run-scoped candidate group the snapshot
    belongs to; ``snapshot_id`` is the provider-native immutable snapshot the
    audit phase must read and promotion must publish.
    """

    table_name: str
    snapshot_id: int | str
    run_id: str
    namespace: str = ""
    created_at: datetime | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ReleaseRecord:
    """Durable pointer exposing one promoted table snapshot to consumers.

    Consumers resolve tables through the release record rather than reading a
    catalog's latest state, so a multi-table release becomes consumer-atomic:
    a release is readable once every member table's pointer carries the same
    ``release_id``.
    """

    table_name: str
    snapshot_id: int | str
    release_id: str
    revision: int
    promoted_at: datetime | None = None
    run_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class SnapshotPromotionCatalog(Protocol):
    """Protocol for snapshot-based write-audit-publish catalogues.

    Unlike :class:`VersionedCatalog` (branch/merge on a mutable ref), a
    snapshot-promotion catalogue writes immutable candidate snapshots, audits
    those exact snapshots, and publishes them through a durable release
    pointer advanced with compare-and-swap protection. Providers implement
    this contract instead of faking branch semantics on a catalogue that has
    none.
    """

    def create_candidate(self, *, table_name: str, run_id: str) -> CandidateSnapshot:
        """Create or reopen the run-scoped candidate for ``table_name``."""
        ...

    def list_candidates(self, *, namespace: str) -> list[CandidateSnapshot]:
        """List candidate snapshots recorded under a candidate namespace."""
        ...

    def promote_candidates(
        self,
        *,
        namespace: str,
        release_id: str,
        expected_revision: int | None = None,
        tables: list[str] | None = None,
    ) -> list[ReleaseRecord]:
        """Publish audited candidate snapshots by advancing the release pointer.

        ``expected_revision`` is a compare-and-swap guard: when supplied and
        the release pointer has moved, the catalogue must refuse to promote
        rather than publish against a stale view.
        """
        ...

    def resolve_release(self, *, table_name: str) -> ReleaseRecord | None:
        """Return the release record consumers currently resolve, if any."""
        ...

    def release_revision(self) -> int:
        """Return the current release-pointer revision for compare-and-swap guards."""
        ...

    def abort_candidates(self, *, namespace: str) -> bool:
        """Drop a candidate namespace so its snapshots can never be promoted."""
        ...

    def prune_candidates(self, *, older_than: datetime) -> list[str]:
        """Drop candidate namespaces created before the retention cutoff."""
        ...


@dataclass(frozen=True, slots=True)
class SourceOffsetRange:
    """Half-open source offset range consumed by one checkpoint unit."""

    topic: str
    partition: int
    start_offset: int
    end_offset: int


@dataclass(frozen=True, slots=True)
class CheckpointRecord:
    """Durable ingestion checkpoint binding source ranges to output evidence.

    ``status`` follows the claim→staged→audited→committed lifecycle; a
    ``committed`` record proves the exact offset range is represented by
    ``snapshot_id`` in the destination table, so replaying it must produce no
    duplicate logical records.
    """

    checkpoint_id: str
    source_id: str
    target_table: str
    status: str
    ranges: tuple[SourceOffsetRange, ...] = ()
    snapshot_id: int | str | None = None
    release_id: str | None = None
    idempotency_key: str | None = None
    failure_reason: str | None = None
    updated_at: datetime | None = None


@runtime_checkable
class IngestionCheckpointStore(Protocol):
    """Protocol for durable stream-ingestion checkpoints.

    Implementations persist, per source identity, which offset ranges were
    claimed, which output snapshot represents them, and whether they are
    committed. Streams commit offsets only after their candidate snapshot is
    audited and promoted, so a crash between write and commit replays ranges
    into idempotent merges rather than losing or duplicating records.
    """

    def claim(
        self,
        *,
        source_id: str,
        target_table: str,
        ranges: list[SourceOffsetRange],
        idempotency_key: str | None = None,
    ) -> CheckpointRecord:
        """Record an exclusive claim on the supplied ranges."""
        ...

    def record_snapshot(
        self,
        *,
        checkpoint_id: str,
        snapshot_id: int | str,
        release_id: str | None = None,
    ) -> CheckpointRecord:
        """Bind the claimed ranges to the output snapshot that represents them."""
        ...

    def commit(self, *, checkpoint_id: str) -> CheckpointRecord:
        """Mark a snapshot-bound checkpoint as durably committed."""
        ...

    def fail(self, *, checkpoint_id: str, reason: str) -> CheckpointRecord:
        """Mark a checkpoint failed while retaining its claimed ranges."""
        ...

    def latest_committed(self, *, source_id: str, target_table: str) -> CheckpointRecord | None:
        """Return the newest committed checkpoint for one source/table pair."""
        ...

    def find_by_idempotency_key(self, *, idempotency_key: str) -> CheckpointRecord | None:
        """Resolve an existing claim by its deterministic idempotency key."""
        ...

    def list_open(self, *, source_id: str) -> list[CheckpointRecord]:
        """List claimed-but-uncommitted checkpoints needing reconciliation."""
        ...


@runtime_checkable
class CatalogScanner(Protocol):
    """Protocol for catalogue scanners used by metadata synchronization flows."""

    def scan_all_tables(self) -> dict[str, list[dict[str, Any]]]:
        """Return all discovered tables grouped by namespace."""
        ...

    def get_table_metadata(self, namespace: str, table_name: str) -> dict[str, Any] | None:
        """Return normalized metadata for one discovered table."""
        ...


@runtime_checkable
class GovernanceBackend(Protocol):
    """Protocol for governance providers (access control, masking, policies).

    Two more methods are optional. ``not_here(resource)`` says that the service has no
    such schema or table, so that a rule about it belongs to another service, or returns
    None. ``left_to_do()`` lists what someone still has to do before changed rules count.
    """

    def list_policies(self, *, table_name: str | None = None) -> list[dict[str, Any]]:
        """List access policies, optionally filtered by table."""
        ...

    def apply_policy(self, *, policy: AccessPolicy) -> None:
        """Apply an access policy to the backend."""
        ...

    def revoke_policy(self, *, policy_id: str) -> None:
        """Revoke an access policy by identifier."""
        ...

    def check_access(self, *, principal: str, table_name: str, action: str) -> bool:
        """Check whether a principal has access for an action on a table."""
        ...


@runtime_checkable
class SchemaExtractor(Protocol):
    """Protocol for extracting a NormalizedSchema from a quality provider's native schema."""

    def extract(self, native_schema: Any) -> Any:
        """Convert a native schema into a NormalizedSchema."""
        ...


@runtime_checkable
class PipelineValidator(Protocol):
    """Provider-neutral validation for the schema files pipelines use.

    Pipeline files themselves are checked by ``phlo.pipeline_validation``
    with the ingestion provider that defines them.
    """

    def validate_schema_file(self, path: Path) -> None:
        """Validate one schema file."""
        ...


@runtime_checkable
class SchemaDiscoveryProvider(SchemaExtractor, Protocol):
    """Discover native schemas and convert them to normalized schemas."""

    def discover_schemas(self) -> dict[str, Any]:
        """Return native schemas keyed by class name."""
        ...


@runtime_checkable
class NamespaceResolver(Protocol):
    """Resolve an unqualified table name to a provider-default namespace."""

    def resolve_namespace(self, table_name: str) -> str:
        """Return a fully-qualified table name."""
        ...


@runtime_checkable
class PipelineAuthoringProvider(Protocol):
    """Protocol for providers that can create pipeline files in a project."""

    def create_pipeline(
        self, *, project_root: Path, request: Mapping[str, Any]
    ) -> Mapping[str, Any]:
        """Create pipeline files for a provider-specific request."""
        ...


@runtime_checkable
class OrchestratorOperationsProvider(Protocol):
    """Protocol for providers that expose orchestrator run and asset operations."""

    async def retry_run(self, run_id: str, request: Mapping[str, Any]) -> Any:
        """Validate or request retry for one orchestrator run."""
        ...

    async def cancel_run(self, run_id: str, request: Mapping[str, Any]) -> Any:
        """Request cancellation for one orchestrator run."""
        ...

    async def run_asset(self, asset_key_path: str, request: Mapping[str, Any]) -> Any:
        """Validate or request materialization for one asset."""
        ...

    async def backfill_asset(self, asset_key_path: str, request: Mapping[str, Any]) -> Any:
        """Validate or request partition backfill for one asset."""
        ...

    async def list_partitions(self, asset_key_path: str) -> Any:
        """Return partitions for one asset."""
        ...


@runtime_checkable
class MetadataCatalog(Protocol):
    """Protocol for metadata catalogue providers."""

    def health_check(self) -> bool:
        """Check provider connectivity and readiness."""
        ...

    def upsert_table(self, *, namespace: str, table: Any) -> Any:
        """Create or update one table definition in the metadata catalogue."""
        ...

    def publish_quality_result(self, *, event: Any) -> None:
        """Publish one quality result payload to the metadata catalogue."""
        ...

    def publish_lineage_edges(self, *, edges: list[tuple[str, str]]) -> None:
        """Publish directed lineage edges to the metadata catalogue."""
        ...


@runtime_checkable
class QueryEngine(Protocol):
    """Protocol for SQL query engines used by maintenance and discovery flows."""

    def execute(
        self,
        sql: str,
        params: Any = None,
        schema: str | None = None,
    ) -> Any:
        """Execute SQL and return provider-native results."""
        ...

    def preview(
        self, relation: str, *, limit: int, offset: int = 0, schema: str | None = None
    ) -> QueryPreviewResult:
        """Return one bounded, normalized page for a fully-qualified relation."""
        ...


@dataclass(frozen=True, slots=True)
class QueryPreviewResult:
    """Provider-neutral result of one bounded relation preview."""

    columns: list[str]
    column_types: list[str]
    rows: list[dict[str, Any]]
    has_more: bool


@dataclass(frozen=True, slots=True)
class QueryRows:
    """Provider-neutral result of one SQL query: column names, the engine's
    type names for them, and the rows as tuples in column order."""

    columns: list[str]
    column_types: list[str]
    rows: list[tuple[Any, ...]]


@runtime_checkable
class TabularQueryEngine(Protocol):
    """A query engine that shared code (quality checks, for example) can run
    arbitrary SQL on without knowing which engine it is.

    ``is_nan`` returns the engine's SQL predicate for a floating-point NaN,
    which differs between dialects (``is_nan(x)``, ``isNaN(x)``, ``isnan(x)``).
    """

    def query(self, sql: str) -> QueryRows:
        """Run one statement and return its columns, column types and rows."""
        ...

    def is_nan(self, expression: str) -> str:
        """Return this dialect's predicate testing ``expression`` for NaN."""
        ...


@runtime_checkable
class RelationColumnsEngine(Protocol):
    """Optional query-engine capability: list a table's columns, or say it is absent.

    ``information_schema`` is laid out differently per engine, so shared code
    that compares tables asks the engine instead of querying it.
    """

    def relation_columns(self, catalog: str, schema: str, table: str) -> list[tuple[str, str]]:
        """Return ``(name, type)`` per column in order; empty when there is no such table.

        ``catalog`` is a name this engine reads tables under, such as one
        ``RefQueryCatalogManager.provision_ref_query_catalog`` returned. Each
        type is spelled so it can be used in a ``CAST`` on this engine.
        """
        ...


@dataclass(frozen=True, slots=True)
class EngineSession:
    """How an external SQL tool opens its own session on the project's query engine.

    ``dialect`` names the SQL dialect and wire protocol (the engine's own name,
    for example ``"trino"``), so a tool can pick its matching adapter without
    knowing which plugin supplied the engine. A service engine fills
    ``endpoint`` (with ``user``/``password`` and ``ca_file`` when it has
    them); an in-process engine leaves it empty and lists ``setup_sql``, the
    statements that attach the project's tables and make them the default.
    ``setup_sql`` may carry credentials: pass it through the environment or a
    private file, never on a command line or in logs.

    ``options`` holds the dialect's other connection settings by lower-case
    name (a Snowflake account, warehouse and role; a
    ClickHouse database). A tool maps them to its own settings by name, so a
    new engine needs no change in the tool. Options may carry credentials
    (a Snowflake access token) and follow the same rule as ``setup_sql``.
    """

    dialect: str
    endpoint: str | None = None
    user: str | None = None
    password: str | None = None
    catalog: str | None = None
    schema: str | None = None
    ca_file: str | None = None
    setup_sql: tuple[str, ...] = ()
    options: Mapping[str, str] = field(default_factory=dict)


@runtime_checkable
class SessionQueryEngine(Protocol):
    """Optional query-engine capability: describe a session another tool can open.

    Tools that run SQL in their own process (a transformation engine, a
    notebook kernel) ask the selected engine for an ``EngineSession`` instead
    of naming engines or reading their settings.
    """

    def engine_session(self, *, read_only: bool = False, ref: str | None = None) -> EngineSession:
        """Return how to open a session; ``read_only`` asks for one that cannot write.

        ``ref`` names a private copy of the lakehouse. The session's ``catalog`` is
        then the copy, so unqualified names never reach the live tables. An
        engine without copies (``RefQueryCatalogManager``) refuses it.
        """
        ...


@runtime_checkable
class RefQueryCatalogManager(Protocol):
    """Provider-neutral lifecycle for query catalogues owned by one runtime ref.

    Implementations derive a deterministic catalogue identity from ``ref`` and
    must reject cleanup for references they do not own.
    """

    def provision_ref_query_catalog(self, ref: str) -> str:
        """Provision and return the query catalogue owned by ``ref``."""
        ...

    def drop_ref_query_catalog(self, ref: str) -> None:
        """Drop only the query catalogue owned by ``ref``."""
        ...


@runtime_checkable
class PublishedViewRebinder(Protocol):
    """Point views published from a runtime ref at the ref they were published to.

    An engine whose view definitions name the catalogue they were built in
    (Trino stores the run catalogue, ``iceberg_pipeline-run-<id>``) publishes
    views that read a catalogue which goes away with the run. After a WAP merge
    the engine rewrites them to name the target's catalogue instead.
    """

    def rebind_published_views(self, ref: str, target_ref: str) -> list[str]:
        """Rewrite views in ``target_ref`` that read ``ref``'s query catalogue; return their names."""
        ...


@runtime_checkable
class MaintenanceExecutor(Protocol):
    """Provider-neutral executor for scoped table maintenance operations."""

    def for_ref(self, ref: str) -> MaintenanceExecutor:
        """Return an executor whose backend connection targets ``ref``."""
        ...

    def compact_table(
        self,
        *,
        table_name: str,
        ref: str,
        expected_revision: str | int | None = None,
        operation_id: str | None = None,
    ) -> Any:
        """Compact one table on the explicitly selected ref."""
        ...

    def expire_snapshots_table(
        self,
        *,
        table_name: str,
        ref: str,
        expected_revision: str | int | None,
        retention_hours: int,
        retain_last: int,
        operation_id: str | None = None,
        allow_below_safe_floor: bool = False,
    ) -> Any:
        """Expire snapshots through the provider's selected reference.

        The executor must preflight the supplied revision before submitting its
        provider-specific statement. This is an optimistic, non-atomic guard;
        it does not bind an exact deletion set or serialize other references.
        ``allow_below_safe_floor`` is passed only for a window under the safe
        floor that the user chose explicitly; without it the executor keeps
        its engine's own minimum.
        """
        ...


@runtime_checkable
class CatalogLiveMetadata(Protocol):
    """A versioned catalogue's evidence of which table metadata is still live.

    A catalogue that keeps history or references outside a table's own metadata
    (branches, tags, commit history) shares data files between those states,
    so a table store cannot tell garbage from live files by reading one
    table's metadata. Such a catalogue declares ``supports_refs`` and answers
    this protocol; storage cleanup refuses when it cannot.
    """

    def live_metadata_locations(self, *, table_location: str, since: datetime) -> list[str]:
        """Return every metadata file under ``table_location`` still readable.

        That is each reference head, and every state any reference had at or
        after ``since``. Raise rather than return a partial answer.
        """
        ...


@dataclass(frozen=True)
class TableVersion:
    """One version of a table, as a versioned catalogue's commit recorded it."""

    commit: str
    committed_at: datetime | None
    snapshot_id: int
    metadata_location: str


@runtime_checkable
class CatalogTableVersions(Protocol):
    """A versioned catalogue's own history of a table.

    Such a catalogue may serve table metadata with the current snapshot only, so
    the earlier versions are known to the catalogue and not to the table.
    """

    def table_versions(self, table_name: str, *, ref: str) -> Iterator[TableVersion]:
        """Yield the versions ``ref`` committed of ``table_name``, newest first."""
        ...

    def restore_table_version(
        self,
        table_name: str,
        *,
        ref: str,
        snapshot_id: int,
        expected_metadata_location: str,
    ) -> None:
        """Commit an earlier version of ``table_name`` as the current one on ``ref``.

        Raises ``ValueError`` when ``ref`` never committed ``snapshot_id`` and
        :class:`StaleTableRevision` when the table is not at
        ``expected_metadata_location`` any more.
        """
        ...


@runtime_checkable
class BranchRowWriter(Protocol):
    """A table store that can write rows to one snapshot branch of a table.

    A catalogue that keeps candidates as branches of a table lands their rows
    through this, so they are typed and matched as in every other load.
    """

    def merge_rows_into_branch(
        self,
        table: Any,
        rows: list[dict[str, Any]],
        *,
        branch: str,
        unique_key: Sequence[str],
        table_name: str,
    ) -> None:
        """Replace the rows of ``branch`` that have the same key and add the others, in one commit.

        ``table`` is the catalogue's own open table. Raises ValueError for rows
        that do not fit its columns or lack a key.
        """
        ...


@runtime_checkable
class CatalogDroppedTables(Protocol):
    """A catalogue that still knows the tables that were dropped from it.

    A table store whose catalogue does this answers :class:`DroppedTableStore`
    from it, and checks first that the files of the table are there.
    """

    def dropped_tables(
        self,
        *,
        ref: str,
        since: datetime | None = None,
        table_name: str | None = None,
        ignored: Callable[[str], bool] | None = None,
    ) -> Iterator[DroppedTable]:
        """Yield the tables dropped from ``ref``; see :class:`DroppedTableStore`."""
        ...

    def names_in_use(self, names: Collection[str], *, ref: str) -> set[str]:
        """Return those of ``names`` that ``restore_dropped_table`` would find taken in ``ref``."""
        ...

    def restore_dropped_table(
        self, dropped: DroppedTable, *, ref: str, as_name: str, by: str | None = None
    ) -> None:
        """List ``dropped`` in ``ref`` again as ``as_name``.

        Raises :class:`TableNameTaken` when there is something of that name.
        """
        ...


@runtime_checkable
class TableHistoryStore(Protocol):
    """Optional table-store capability to list snapshots its table metadata may not hold."""

    def table_snapshots(self, *, table_name: str, ref: str, limit: int) -> list[Any]:
        """Return up to ``limit`` snapshots of the table on ``ref``, newest first."""
        ...


@runtime_checkable
class MaintenanceRetentionStore(Protocol):
    """Provider-neutral plan/execute contract for retention maintenance."""

    def expire_snapshots(
        self,
        *,
        table_name: str,
        override_ref: str | None = None,
        catalog: str | None = None,
        dry_run: bool = True,
        retention_hours: int,
        retain_last: int,
        expected_snapshot_id: int | str | None = None,
        confirmation_token: str | None = None,
        max_affected_objects: int | None = None,
        max_affected_bytes: int | None = None,
        operation_id: str | None = None,
        executor: MaintenanceExecutor | None = None,
    ) -> dict[str, object]:
        """Plan or execute guarded snapshot expiration."""
        ...

    def cleanup_orphan_files(
        self,
        *,
        table_name: str,
        override_ref: str | None = None,
        catalog: str | None = None,
        dry_run: bool = True,
        retention_hours: int,
        expected_snapshot_id: int | str | None = None,
        confirmation_token: str | None = None,
        max_affected_objects: int | None = None,
        max_affected_bytes: int | None = None,
        operation_id: str | None = None,
    ) -> dict[str, object]:
        """Plan or execute guarded orphan-file cleanup."""
        ...


@runtime_checkable
class ObjectInventoryStore(Protocol):
    """Provider-neutral evidence source for a complete owned-prefix scan."""

    def inventory_owned_prefix(
        self,
        *,
        location: str,
        retention_cutoff: datetime,
        page_size: int = 1_000,
    ) -> ObjectInventory:
        """Return a complete inventory or a failure result with no partial set."""
        ...


@runtime_checkable
class MaintenanceDiscovery(Protocol):
    """Provider-neutral catalogue discovery and table-statistics contract."""

    def list_tables(self, *, namespace: str, ref: str) -> list[str]:
        """List fully qualified tables in a namespace and reference."""
        ...

    def list_namespaces(self, *, ref: str) -> list[str]:
        """List namespaces visible on a reference."""
        ...

    def get_table_stats(self, *, table_name: str, ref: str) -> dict[str, Any]:
        """Return normalized maintenance statistics for one table."""
        ...


@runtime_checkable
class MaintenanceTableStore(Protocol):
    """Provider-neutral table-store contract for planned compaction."""

    def compact(
        self,
        *,
        table_name: str,
        override_ref: str | None = None,
        dry_run: bool = False,
        expected_revision: str | int | None = None,
        operation_id: str | None = None,
        executor: MaintenanceExecutor | None = None,
    ) -> dict[str, Any]:
        """Plan or execute compaction for one table."""
        ...


@runtime_checkable
class LineageSink(Protocol):
    """Protocol for lineage backends and queryable lineage stores."""

    def record_asset_edges(
        self,
        edges: list[tuple[str, str]],
        *,
        asset_keys: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        tags: dict[str, str] | None = None,
    ) -> int:
        """Persist directed asset lineage edges."""
        ...

    def record_row_lineage(
        self,
        *,
        row_id: str,
        table_name: str,
        source_type: str,
        parent_row_ids: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Persist one row-level lineage record."""
        ...

    def record_column_lineage(self, mappings: list[dict[str, Any]]) -> int:
        """Persist column-level lineage mappings."""
        ...

    def get_asset_graph(self) -> Any:
        """Return the current asset-level lineage graph representation."""
        ...

    def get_row_journey(self, *, row_id: str, depth: int = 10) -> Any:
        """Return upstream and downstream lineage for one row identifier."""
        ...


@runtime_checkable
class MaintenanceReadModel(Protocol):
    """Protocol for maintenance and observability status read models."""

    def load_maintenance_status(self) -> Any:
        """Load the current maintenance status snapshot."""
        ...

    def render_maintenance_prometheus(self) -> str:
        """Render maintenance metrics in Prometheus text format."""
        ...


@runtime_checkable
class AlertSink(Protocol):
    """Protocol for alerting providers used by orchestrators and APIs."""

    def send_alert(
        self,
        *,
        title: str,
        message: str,
        severity: str | None = None,
        asset_name: str | None = None,
        run_id: str | None = None,
        error_message: str | None = None,
    ) -> bool:
        """Send one alert notification."""
        ...


@runtime_checkable
class SchemaMigrator(Protocol):
    """Protocol for storage-layer schema migration providers.

    Each storage provider (Iceberg, Delta, Hudi) implements this protocol
    and determines its own classification rules based on its capabilities.
    """

    def supported_changes(self) -> set[str]:
        """Return the set of change_type values this provider supports natively."""
        ...

    def classify_change(self, change_type: str, **details: Any) -> str:
        """Classify a single change as 'safe', 'warning', or 'breaking'."""
        ...

    def diff_schema(self, *, table_name: str, desired: Any) -> Any:
        """Compare desired schema against current table and produce a migration plan."""
        ...

    def apply_plan(self, *, plan: Any, approved: bool = False) -> dict[str, Any]:
        """Execute a migration plan. Breaking changes require approved=True."""
        ...

    def get_schema_history(self, *, table_name: str, limit: int = 10) -> list[dict[str, Any]]:
        """Return schema version history for a table."""
        ...


class AccessPolicy:
    """Value object describing an access control policy."""

    __slots__ = (
        "policy_id",
        "principal",
        "table_pattern",
        "action",
        "effect",
        "columns",
        "row_filter",
        "data_masking",
    )

    def __init__(
        self,
        *,
        policy_id: str | None = None,
        principal: str,
        table_pattern: str,
        action: str = "SELECT",
        effect: str = "ALLOW",
        columns: list[str] | None = None,
        row_filter: str | None = None,
        data_masking: dict[str, str] | None = None,
    ) -> None:
        """Define which principal may act on which tables, with optional masking and filters."""
        self.policy_id = policy_id
        self.principal = principal
        self.table_pattern = table_pattern
        self.action = action
        self.effect = effect
        self.columns = columns
        self.row_filter = row_filter
        self.data_masking = data_masking


@dataclass(frozen=True)
class PlatformHealthSummary:
    """Platform health summary from observability backend."""

    overall_status: str
    components: dict[str, str]
    timestamp: str


@dataclass(frozen=True)
class ServiceStatus:
    """Service status from observability backend."""

    name: str
    status: str
    last_check: str


@dataclass(frozen=True)
class PlatformMetricsSummary:
    """Platform metrics summary from observability backend."""

    period: str
    metrics: dict[str, Any]
    timestamp: str


@dataclass(frozen=True)
class AlertSummary:
    """Alert summary from observability backend."""

    title: str
    severity: str
    status: str
    fired_at: str


@dataclass(frozen=True)
class DashboardLink:
    """Dashboard link from observability backend."""

    title: str
    url: str
    category: str | None = None


@dataclass(frozen=True)
class LogQuery:
    """What to read from a log store: a time window and optional correlation filters."""

    start: datetime
    end: datetime
    run_id: str | None = None
    asset_key: str | None = None
    job_name: str | None = None
    partition_key: str | None = None
    check_name: str | None = None
    level: str | None = None
    service: str | None = None
    limit: int = 100


@dataclass(frozen=True)
class LogRecord:
    """One log line from a log store, newest first in a result."""

    timestamp: str
    level: str
    message: str
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class LogStoreStatus:
    """Whether a log store answered, and which version it reported."""

    connected: bool
    version: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class TraceSpan:
    """Trace span row from an observability backend."""

    timestamp: str
    trace_id: str
    span_id: str
    parent_span_id: str | None = None
    span_name: str = ""
    service_name: str | None = None
    span_kind: str | None = None
    duration_ms: float | None = None
    status_code: str | None = None
    span_attributes: dict[str, Any] = field(default_factory=dict)
    resource_attributes: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TraceSpanFilter:
    """Filter set for observability trace span queries."""

    run_id: str | None = None
    asset_key: str | None = None
    job_name: str | None = None
    service_name: str | None = None
    span_name: str | None = None
    status_code: str | None = None
    start_time: str | None = None
    end_time: str | None = None
    limit: int = 500


@dataclass(frozen=True)
class Principal:
    """Principal attempting an action."""

    subject: str
    principal_type: str
    roles: tuple[str, ...] = ()
    attributes: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ResourceRef:
    """Reference to a resource being accessed."""

    resource_type: str
    resource_id: str
    tenant: str | None = None
    attributes: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class DecisionContext:
    """Context for an authorization decision."""

    environment: str | None = None
    request_id: str | None = None
    ip_address: str | None = None
    attributes: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class AuthorizationDecision:
    """Result of an authorization evaluation."""

    allowed: bool
    reason_code: str
    policy_id: str | None = None
    explanation: str | None = None


@runtime_checkable
class AuthorizationPolicyBackend(Protocol):
    """Protocol for authorization policy decision point (PDP) providers."""

    def is_allowed(
        self,
        principal: Principal,
        action: str,
        resource: ResourceRef,
        context: DecisionContext | None = None,
    ) -> bool:
        """Check if an action is allowed."""
        ...

    def explain_decision(
        self,
        principal: Principal,
        action: str,
        resource: ResourceRef,
        context: DecisionContext | None = None,
    ) -> AuthorizationDecision:
        """Explain an authorization decision with full details."""
        ...

    def filter_resources(
        self,
        principal: Principal,
        resources: list[ResourceRef],
        action: str,
        context: DecisionContext | None = None,
    ) -> list[ResourceRef]:
        """Filter resources to only those the principal can access."""
        ...


@dataclass(frozen=True)
class AuthPrincipal:
    """Normalized caller identity from authentication."""

    subject: str
    principal_type: str  # "user" | "service" | "platform"
    issuer: str | None = None
    email: str | None = None
    groups: tuple[str, ...] = ()
    claims: dict[str, Any] = field(default_factory=dict)
    attributes: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class AuthenticatedSession:
    """Validated auth state associated with a caller."""

    principal: AuthPrincipal
    auth_method: str  # "oidc" | "proxy" | "bearer_token" | "session" | "static"
    provider_name: str
    session_id: str | None = None
    expires_at: datetime | None = None
    issued_at: datetime | None = None
    attributes: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class AuthResult:
    """Normalized result of an authentication step."""

    authenticated: bool
    principal: AuthPrincipal | None = None
    session: AuthenticatedSession | None = None
    reason_code: str | None = None


@dataclass(frozen=True)
class BrowserLoginStart:
    """Result of starting a browser-based login flow."""

    redirect_url: str
    state_token: str | None = None
    code_verifier: str | None = None


@dataclass(frozen=True)
class LogoutResult:
    """Result of a logout operation."""

    success: bool
    redirect_url: str | None = None


class RequestContext:
    """Request-scoped input presented to the authentication provider.

    This is a simple container that adapters can populate with request data
    (headers, cookies, etc.) for the authentication provider to validate.
    """

    def __init__(
        self,
        headers: Mapping[str, str] | None = None,
        cookies: Mapping[str, str] | None = None,
        query_params: Mapping[str, str] | None = None,
        method: str | None = None,
        path: str | None = None,
        remote_addr: str | None = None,
    ):
        """Copy the request mappings defensively so later mutation cannot alias callers."""
        self.headers = dict(headers) if headers else {}
        self.cookies = dict(cookies) if cookies else {}
        self.query_params = dict(query_params) if query_params else {}
        self.method = method
        self.path = path
        self.remote_addr = remote_addr


@runtime_checkable
class AuthenticationProvider(Protocol):
    """Protocol for authentication providers.

    Every provider must implement the mandatory interface.
    Optional browser flows may raise NotImplementedError if not supported.
    """

    def authenticate(self, request_context: RequestContext) -> AuthResult:
        """Authenticate a request and return the result."""
        ...

    def current_principal(self, request_context: RequestContext) -> AuthPrincipal | None:
        """Get the current principal from an already-authenticated request."""
        ...

    def validate_token(self, token: str) -> AuthenticatedSession | None:
        """Validate a bearer token and return session if valid."""
        ...

    def start_login(self) -> BrowserLoginStart:
        """Start a browser-based login flow (optional)."""
        _unsupported(self, "start_login")

    def finish_login(self, request_context: RequestContext) -> AuthResult:
        """Finish a browser-based login flow (optional)."""
        _unsupported(self, "finish_login")

    def logout(self, request_context: RequestContext) -> LogoutResult:
        """Log out the current user (optional)."""
        _unsupported(self, "logout")

    def exchange_token(self, token: str) -> AuthenticatedSession | None:
        """Exchange one token type for another (optional)."""
        _unsupported(self, "exchange_token")

    def authenticate_proxy_identity(self, request_context: RequestContext) -> AuthResult:
        """Authenticate reverse-proxy asserted identity (optional)."""
        _unsupported(self, "authenticate_proxy_identity")


@runtime_checkable
class ObservabilityBackend(Protocol):
    """Read-only platform health, metrics, links and trace queries."""

    def health_summary(self) -> PlatformHealthSummary: ...
    def service_status(self) -> list[ServiceStatus]: ...
    def platform_metrics(self, period: str) -> PlatformMetricsSummary: ...
    def recent_alerts(self, limit: int) -> list[AlertSummary]: ...
    def dashboard_links(self) -> list[DashboardLink]: ...
    def logs_query_link(self, service: str | None = None) -> str | None: ...
    def metrics_query_link(self, metric: str | None = None) -> str | None: ...
    def run_trace_spans(self, run_id: str, limit: int = 500) -> list[TraceSpan]: ...
    def trace_spans(self, filters: TraceSpanFilter) -> list[TraceSpan]: ...


@runtime_checkable
class MonitoringLinks(Protocol):
    """Optional monitoring-source capability: links into a monitoring tool's own UI.

    A source answers for what its tool shows and returns nothing for the rest.
    """

    def dashboard_links(self) -> list[DashboardLink]: ...
    def logs_query_link(self, service: str | None = None) -> str | None: ...
    def metrics_query_link(self, metric: str | None = None) -> str | None: ...


@runtime_checkable
class LogReader(Protocol):
    """Optional monitoring-source capability: read the logs a tool has collected.

    ``read_logs`` returns records newest first. A store that cannot be reached
    raises ``LogStoreUnavailableError``; one that answers with something
    unusable raises ``LogStoreResponseError``.
    """

    def log_store_status(self) -> LogStoreStatus: ...
    def read_logs(self, query: LogQuery) -> list[LogRecord]: ...
    def log_labels(self) -> list[str]: ...


class LogStoreUnavailableError(RuntimeError):
    """The log store could not be reached."""


class LogStoreResponseError(RuntimeError):
    """The log store answered with an error or an unreadable reply."""


@runtime_checkable
class SlingConnection(Protocol):
    """Provider-owned Sling connection settings."""

    def to_sling_connection(self) -> dict[str, Any]: ...


@runtime_checkable
class ObjectStore(SlingConnection, Protocol):
    """Object storage connection contract; layout provisioning is optional."""


@runtime_checkable
class PublishTarget(Protocol):
    """Serving target identity and its opaque provider-native database handle."""

    @property
    def resource(self) -> Any: ...
    @property
    def target_system(self) -> str: ...
    @property
    def default_schema(self) -> str: ...


@runtime_checkable
class ApiBackend(Protocol):
    """API backend discovery and health."""

    def describe(self) -> dict[str, Any]: ...
    def health_check(self) -> bool: ...


@dataclass(frozen=True, slots=True)
class QualityCheckDescription:
    """Neutral description of a quality check, independent of the backend that runs it.

    ``kind`` is one of ``not_null``, ``unique``, ``range``, ``freshness``,
    ``count``, ``custom_sql``, ``schema`` or ``other``. ``columns`` lists the
    columns the check targets; ``parameters`` carries the kind's settings
    (for example ``min_value``/``max_value`` for ``range``).
    """

    kind: str
    columns: tuple[str, ...] = ()
    parameters: Mapping[str, Any] = field(default_factory=dict)
    name: str | None = None


@runtime_checkable
class ExecutableQualityCheck(Protocol):
    """A check built by a quality backend; ``execute`` returns an object with
    ``passed``, ``metric_value`` and ``failure_message``."""

    def execute(self, df: Any, context: Any) -> Any: ...


@runtime_checkable
class QualityBackend(Protocol):
    """Builds, runs and describes quality checks.

    Consumers (quality plugins, API audits, catalogue sync) ask the registered
    backend for checks by neutral ``kind`` and never import the backend package.
    """

    def create_check(self, kind: str, **parameters: Any) -> ExecutableQualityCheck:
        """Return a configured check; raises ``ValueError`` for an unsupported kind."""
        ...

    def describe_check(self, check: Any) -> QualityCheckDescription | None:
        """Describe a check this backend built, or None when it is not one of its own."""
        ...


@runtime_checkable
class CoordinationLockProvider(Protocol):
    """Provides a cross-process mutual-exclusion lock held for a ``with`` block."""

    def lock(self, key: str) -> AbstractContextManager[None]:
        """Return a context manager that holds the named lock while entered."""
        ...


@runtime_checkable
class OperationControlStoreProvider(Protocol):
    """Opens the shared store for operation idempotency, rate limits and exclusion."""

    def open(self, db_url: str, namespace: str) -> Any:
        """Return a store bound to ``db_url`` and ``namespace``."""
        ...


@runtime_checkable
class OrchestratorLauncherProvider(Protocol):
    """Launches runs, retries, cancellations and backfills on an orchestrator."""

    async def launch_materialize(self, **kwargs: Any) -> Any: ...

    async def launch_retry(self, **kwargs: Any) -> Any: ...

    async def terminate(self, **kwargs: Any) -> Any: ...

    async def launch_backfill(self, **kwargs: Any) -> Any: ...

    async def list_partitions(self, **kwargs: Any) -> list[dict[str, str]]: ...
