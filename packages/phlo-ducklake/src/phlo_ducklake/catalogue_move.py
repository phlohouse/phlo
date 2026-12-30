"""Moving the lakehouse's catalogue to MotherDuck and back (``phlo storage use motherduck``).

The catalogue is some tables that name each file by its path from the data directory. A lakehouse
whose catalogue rows were copied to another database is the same lakehouse there, with its
history, and its files stay where they are.
"""

from __future__ import annotations

import re
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import duckdb
from phlo.capabilities.interfaces import (
    CatalogueHome,
    CatalogueMoveError,
    CatalogueService,
    HostedCatalogue,
)
from phlo.config.env import use_project_root
from phlo.config.project_database import project_database_url, project_has_database
from phlo.config.secrets import MissingSecretError
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from pydantic import SecretStr

from phlo_ducklake import kept_rows
from phlo_ducklake.connection import (
    apply_settings,
    attach_catalogue,
    lake_connection,
    load_extensions,
    new_connection,
    quote_identifier,
    quote_literal,
    secret_sql,
)
from phlo_ducklake.copies import open_copies
from phlo_ducklake.files_move import files_home, first_line, read_every_table
from phlo_ducklake.settings import DuckLakeSettings

logger = get_logger(__name__)

MOTHERDUCK = "motherduck"
SERVICES = (
    CatalogueService(
        name=MOTHERDUCK,
        title="MotherDuck",
        token_help="Make one with read and write access in MotherDuck, under Settings > Access tokens.",
        token_url="https://app.motherduck.com/settings/tokens",
        changes=(
            "Queries take some seconds longer, and loads of small tables several times as long, "
            "because phlo asks MotherDuck at each step.",
        ),
        stays=("DuckDB answers on this computer, as before.",),
    ),
)
_DATABASE_NAME = re.compile(r"[a-z][a-z0-9_]{0,62}")


def catalogue_home(settings: DuckLakeSettings) -> CatalogueHome | None:
    """Where the catalogue is, when a service keeps it."""
    backend, location = settings.catalog()
    if backend != MOTHERDUCK:
        return None
    return CatalogueHome(MOTHERDUCK, location, f"the MotherDuck database {location}")


def _named(settings: DuckLakeSettings) -> str:
    backend, location = settings.catalog()
    if there := settings.outside_catalog():
        return there
    if backend == "postgres":
        return "the project's PostgreSQL"
    try:
        return str(Path(location).relative_to(settings.project_root()))
    except ValueError:
        return location


@contextmanager
def _signed_in(settings: DuckLakeSettings) -> Generator[duckdb.DuckDBPyConnection]:
    """A DuckDB that is signed in to MotherDuck, with none of its databases attached."""
    conn = new_connection(settings.extension_directory())
    try:
        load_extensions(conn, (MOTHERDUCK,))
        apply_settings(conn, settings.engine_settings())
        try:
            conn.execute("PRAGMA MD_CONNECT")
        except duckdb.Error as exc:
            if "not authenticated" in str(exc):
                raise CatalogueMoveError(
                    "MotherDuck did not accept the token. Make a new access token there"
                ) from None
            raise CatalogueMoveError(f"MotherDuck did not answer: {first_line(exc)}") from None
        yield conn
    finally:
        conn.close()


def _create_database(conn: duckdb.DuckDBPyConnection, name: str, data_path: str) -> None:
    conn.execute(
        f"CREATE DATABASE {quote_identifier(name)} "
        f"(TYPE DUCKLAKE, DATA_PATH {quote_literal(data_path)})"
    )


def _drop_database(conn: duckdb.DuckDBPyConnection, name: str) -> None:
    conn.execute(f"DROP DATABASE IF EXISTS {quote_identifier(name)} CASCADE")


def _files_secret(database: str) -> str:
    """The name in MotherDuck of the bucket's keys."""
    return f"phlo_{database}_files"


class _InMotherDuck:
    """A DuckLake database in MotherDuck as the place for the catalogue."""

    def __init__(self, settings: DuckLakeSettings, *, share_files: bool, there: bool) -> None:
        self.settings = settings
        self._database = settings.catalog()[1]
        self._share_files = share_files
        self._there = there

    def check(self) -> None:
        with _signed_in(self.settings) as conn:
            known = {
                str(name)
                for (name,) in conn.execute(
                    "SELECT name FROM md_information_schema.databases"
                ).fetchall()
            }
            if self._there and self._database not in known:
                raise CatalogueMoveError(f"MotherDuck has no database {self._database} any more")
            if self._there:
                return
            if self._database in known:
                raise CatalogueMoveError(
                    f"MotherDuck has a database {self._database} already. Choose another name"
                )
            probe = f"{self._database}_phlo_check"
            try:
                _create_database(conn, probe, f"{self.settings.data_path()}phlo-was-here/")
                _drop_database(conn, probe)
            except duckdb.Error as exc:
                raise CatalogueMoveError(
                    "The token cannot make a database in MotherDuck. It needs read and write "
                    f"access: {first_line(exc)}"
                ) from None

    def make(self) -> None:
        """Make the empty lakehouse there, and give MotherDuck the bucket's keys."""
        with _signed_in(self.settings) as conn:
            if not self._there:
                _create_database(conn, self._database, self.settings.data_path())
            if self._share_files:
                secret = self.settings.object_store_secret()
                assert secret is not None
                conn.execute(
                    secret_sql(_files_secret(self._database), secret, kept_in="motherduck")
                )

    def unmake(self) -> None:
        with _signed_in(self.settings) as conn:
            _drop_database(conn, self._database)
            self._forget_keys(conn)

    def leave(self) -> None:
        """Take the bucket's keys out of MotherDuck again."""
        with _signed_in(self.settings) as conn:
            self._forget_keys(conn)

    def _forget_keys(self, conn: duckdb.DuckDBPyConnection) -> None:
        conn.execute(
            f"DROP SECRET IF EXISTS {quote_identifier(_files_secret(self._database))} "
            "FROM motherduck"
        )


class _InProject:
    """The project's own place for the catalogue: its PostgreSQL, or a file.

    What an earlier move left there is kept beside it under another name.
    """

    def __init__(self, settings: DuckLakeSettings) -> None:
        self.settings = settings
        self._aside = f"before_{datetime.now(UTC):%Y%m%d%H%M%S}"
        self._moved_aside = False

    def check(self) -> None:
        if self.settings.catalog()[0] == "postgres":
            _schemas(self.settings)

    def make(self) -> None:
        if self.settings.catalog()[0] == "postgres":
            if self.settings.metadata_schema() in _schemas(self.settings):
                self._rename(self.settings.metadata_schema(), self._kept)
                self._moved_aside = True
        else:
            for old, kept in self._catalogue_files():
                old.rename(kept)
                self._moved_aside = True
        with lake_connection(self.settings):
            pass

    @property
    def _kept(self) -> str:
        return f"{self.settings.metadata_schema()}_{self._aside}"

    def _catalogue_files(self) -> list[tuple[Path, Path]]:
        place = Path(self.settings.catalog()[1])
        names = [f"{place.name}{suffix}" for suffix in ("", "-wal", "-shm", "-journal")]
        return [
            (place.with_name(name), place.with_name(f"{name}.{self._aside}"))
            for name in names
            if place.with_name(name).exists()
        ]

    def _rename(self, schema: str, to: str) -> None:
        _in_postgres(
            self.settings,
            f"ALTER SCHEMA {quote_identifier(schema)} RENAME TO {quote_identifier(to)}",
        )

    def unmake(self) -> None:
        if self.settings.catalog()[0] == "postgres":
            schema = self.settings.metadata_schema()
            _in_postgres(self.settings, f"DROP SCHEMA IF EXISTS {quote_identifier(schema)} CASCADE")
            if self._moved_aside:
                self._rename(self._kept, schema)
            return
        place = Path(self.settings.catalog()[1])
        for suffix in ("", "-wal", "-shm", "-journal"):
            place.with_name(place.name + suffix).unlink(missing_ok=True)
        if self._moved_aside:
            for kept in place.parent.glob(f"{place.name}*.{self._aside}"):
                kept.rename(kept.with_name(kept.name.removesuffix(f".{self._aside}")))


def _in_postgres(settings: DuckLakeSettings, sql: str) -> None:
    with _catalogue(settings) as (conn, _tables):
        conn.execute(f"CALL postgres_execute('catalogue', {quote_literal(sql)})")


def _schemas(settings: DuckLakeSettings) -> set[str]:
    with _catalogue(settings) as (conn, _tables):
        rows = conn.execute(
            "SELECT * FROM postgres_query('catalogue', "
            "'SELECT nspname::text FROM pg_catalog.pg_namespace')"
        ).fetchall()
    return {str(name) for (name,) in rows}


@contextmanager
def _catalogue(
    settings: DuckLakeSettings,
) -> Generator[tuple[duckdb.DuckDBPyConnection, str]]:
    conn = new_connection(settings.extension_directory())
    try:
        load_extensions(conn, settings.catalogue_extensions())
        apply_settings(conn, settings.engine_settings())
        yield conn, attach_catalogue(conn, settings, "catalogue")
    finally:
        conn.close()


def _copy_rows(before: DuckLakeSettings, after: DuckLakeSettings) -> None:
    """Put the rows of one catalogue in the place of those of a new, empty one."""
    extensions = dict.fromkeys((*before.catalogue_extensions(), *after.catalogue_extensions()))
    conn = new_connection(after.extension_directory())
    try:
        load_extensions(conn, extensions)
        apply_settings(conn, {**before.engine_settings(), **after.engine_settings()})
        old = attach_catalogue(conn, before, "phlo_from", read_only=True)
        kept = kept_rows.kept_rows(conn, old, before)
        kept_rows.ask_for_types(kept, after)
        new = attach_catalogue(conn, after, "phlo_to")
        _same_version(conn, old, new)
        conn.execute("BEGIN")
        kept_rows.take_types(conn, new, "phlo_to", kept)
        for table in _tables(conn, before, "phlo_from"):
            name = quote_identifier(table)
            [(rows,)] = conn.execute(f"SELECT count(*) FROM {old}.{name}").fetchall()
            if table.startswith(kept_rows.PREFIX):
                # DuckLake makes the empty ones again when it needs them.
                if rows and kept_rows.is_deletions(table):
                    kept_rows.copy_deletions(conn, old, new, table)
                continue
            conn.execute(f"DELETE FROM {new}.{name}")
            if rows:
                put = conn.execute(
                    f"INSERT INTO {new}.{name} BY NAME SELECT * FROM {old}.{name}"
                ).fetchall()
                if put != [(rows,)]:
                    raise CatalogueMoveError(f"{table} did not arrive whole")
        kept_rows.copy_kept_rows(conn, old, new, kept)
        conn.execute(
            f"UPDATE {new}.ducklake_metadata SET value = {quote_literal(after.data_path())} "
            "WHERE key = 'data_path'"
        )
        conn.execute("COMMIT")
    finally:
        conn.close()


def _tables(conn: duckdb.DuckDBPyConnection, settings: DuckLakeSettings, alias: str) -> list[str]:
    schema = settings.metadata_schema()
    rows = conn.execute(
        "SELECT table_name FROM duckdb_tables() WHERE database_name = ? "
        "AND (schema_name = ? OR ? = '') AND starts_with(table_name, 'ducklake_') ORDER BY 1",
        [alias, schema, schema],
    ).fetchall()
    return [str(name) for (name,) in rows]


def _same_version(conn: duckdb.DuckDBPyConnection, old: str, new: str) -> None:
    versions = [
        conn.execute(
            f"SELECT value FROM {tables}.ducklake_metadata WHERE key = 'version'"
        ).fetchall()
        for tables in (old, new)
    ]
    if versions[0] != versions[1]:
        [ours, theirs] = [row[0][0] if row else "unknown" for row in versions]
        raise CatalogueMoveError(
            f"The catalogue has DuckLake version {ours}, and the new place makes {theirs}"
        )


class LakeCatalogueMove:
    """A move of the catalogue from where ``before`` has it to ``target`` (``CatalogueMove``)."""

    def __init__(
        self,
        before: DuckLakeSettings,
        target: _InMotherDuck | _InProject,
        *,
        there: bool = False,
    ) -> None:
        """Plan it; ``there`` says that only the token and the bucket's keys are new."""
        self._before = before
        self._target = target
        self._after = target.settings
        self._there = there
        self.source = _named(before)
        self.target = _named(self._after)
        self.settings: Mapping[str, str | None] = {
            "DUCKLAKE_CATALOG": self._after.ducklake_catalog or None,
            "DUCKLAKE_METADATA_SCHEMA": self._after.ducklake_metadata_schema or None,
        }
        self.secrets: Mapping[str, str | None] = {
            "DUCKLAKE_MOTHERDUCK_TOKEN": (
                self._after.ducklake_motherduck_token.get_secret_value() or None
            )
        }

    def check(self) -> None:
        """Try the target, and see that the lakehouse can move now."""
        if not self._there and open_copies(self._before):
            raise CatalogueMoveError(
                "The lakehouse still has a private copy from phlo try, which cannot move with it. "
                "Delete it first: phlo try discard --all"
            )
        self._target.check()

    def copy(self) -> None:
        """Make the catalogue at the target, with the rows of this one."""
        try:
            if self._there:
                self._target.make()
                return
            # A file is better than rows in the catalogue that must be converted.
            with lake_connection(self._before) as conn:
                conn.execute(
                    "CALL ducklake_flush_inlined_data("
                    f"{quote_literal(self._before.ducklake_catalog_name)})"
                )
            self._target.make()
            _copy_rows(self._before, self._after)
        except duckdb.Error as exc:
            raise CatalogueMoveError(f"The catalogue was not copied: {first_line(exc)}") from None

    def try_tables(self) -> int:
        """Read a row of every table through the catalogue at the target."""
        return read_every_table(self._after, CatalogueMoveError)

    def abandon(self) -> None:
        """Remove what the copy made, and put back what was at the target."""
        if not self._there:
            self._target.unmake()

    def finish(self) -> None:
        """Take the bucket's keys back from the service that is left."""
        if self._before.catalog()[0] == MOTHERDUCK and not self._there:
            _InMotherDuck(self._before, share_files=False, there=True).leave()


def _to_motherduck(settings: DuckLakeSettings, to: HostedCatalogue) -> LakeCatalogueMove:
    if to.service != MOTHERDUCK:
        raise CatalogueMoveError(f"DuckLake cannot keep its catalogue at {to.service}")
    if not _DATABASE_NAME.fullmatch(to.database):
        raise CatalogueMoveError(
            f"{to.database!r} is no name for the database: use small letters, digits and _, and "
            "start with a letter"
        )
    backend, location = settings.catalog()
    there = backend == MOTHERDUCK
    if there and location != to.database:
        raise CatalogueMoveError(
            f"The catalogue is in the MotherDuck database {location} already. To give it another "
            "name, bring it back first: phlo storage use motherduck --back"
        )
    if files_home(settings).in_project:
        raise CatalogueMoveError(
            "MotherDuck needs the tables' files in a bucket that it can reach. Move them first: "
            "phlo storage use r2"
        )
    if to.share_files and settings.ducklake_s3_credential_chain:
        raise CatalogueMoveError(
            "This computer's own AWS sign-in opens the bucket, and phlo cannot give that to "
            "MotherDuck. Leave MotherDuck without the keys: --keep-keys"
        )
    after = settings.model_copy(
        update={
            "ducklake_catalog": f"{MOTHERDUCK}:{to.database}",
            "ducklake_metadata_schema": "",
            "ducklake_motherduck_token": SecretStr(to.token),
        }
    )
    target = _InMotherDuck(after, share_files=to.share_files, there=there)
    return LakeCatalogueMove(settings, target, there=there)


def _back(settings: DuckLakeSettings) -> LakeCatalogueMove:
    if settings.catalog()[0] != MOTHERDUCK:
        raise CatalogueMoveError(f"The catalogue is not in MotherDuck: it is {_named(settings)}")
    nowhere = {"ducklake_metadata_schema": "", "ducklake_motherduck_token": SecretStr("")}
    file = settings.model_copy(update={**nowhere, "ducklake_catalog": ""})
    with use_project_root(settings.project_root()):
        in_database = project_has_database()
        try:
            project_database_url()
        except MissingSecretError:
            in_database = False
    after = file
    if in_database:
        after = settings.model_copy(update={**nowhere, "ducklake_catalog": "postgres"})
        # A project with containers can also have kept it in a file. What it left says so.
        if not file.local_catalog_missing() and after.metadata_schema() not in _schemas(after):
            after = file
    return LakeCatalogueMove(settings, _InProject(after))


def plan_catalogue_move(
    settings: DuckLakeSettings, to: HostedCatalogue | None
) -> LakeCatalogueMove:
    """Plan the move; CatalogueMoveError when it cannot be made."""
    try:
        return _back(settings) if to is None else _to_motherduck(settings, to)
    except PhloConfigError as exc:
        raise CatalogueMoveError(exc.message) from exc
    except duckdb.Error as exc:
        raise CatalogueMoveError(first_line(exc)) from None
