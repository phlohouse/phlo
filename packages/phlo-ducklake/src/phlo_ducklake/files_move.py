"""Moving the lakehouse's Parquet files to a bucket and back (``phlo storage use``).

The catalogue names each file by its path from the data directory, so a lakehouse whose files
were copied to another place under the same names is the same lakehouse there, with its history.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

import duckdb
from phlo.capabilities.interfaces import BucketAddress, CopiedFiles, FilesHome, FilesMoveError
from phlo.exceptions import PhloConfigError, redact_sensitive_text
from phlo.storage.files import Bucket, FileTree, Folder, copy_files
from pydantic import SecretStr

from phlo_ducklake.connection import (
    lake_connection,
    load_extensions,
    new_connection,
    quote_identifier,
    quote_literal,
    retry_transient,
    secret_sql,
    trust_stack_ca,
)
from phlo_ducklake.settings import DuckLakeSettings

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

_AWS = "https://s3.amazonaws.com"
# The settings that say where the files are, and the secrets that go with them.
_SETTINGS = (
    "ducklake_data_path",
    "ducklake_s3_endpoint",
    "ducklake_s3_region",
    "ducklake_s3_url_style",
    "ducklake_s3_credential_chain",
)
_SECRETS = ("ducklake_s3_access_key_id", "ducklake_s3_secret_access_key")


def first_line(error: Exception) -> str:
    """What went wrong, without what follows it and without passwords."""
    return redact_sensitive_text(str(error)).splitlines()[0]


def files_home(settings: DuckLakeSettings) -> FilesHome:
    """Where the lakehouse's files are now."""
    url = settings.data_path()
    if "://" not in url:
        return FilesHome(url, in_project=settings.lake_dir() in Path(url).parents)
    return FilesHome(url, _endpoint(settings), settings.bundled_access(url) is not None)


def _endpoint(settings: DuckLakeSettings) -> str:
    address = settings.s3_addressing()
    if "endpoint" not in address:
        return _AWS
    return f"{'https' if address['use_ssl'] else 'http'}://{address['endpoint']}"


def _tree(settings: DuckLakeSettings) -> FileTree:
    url = settings.data_path()
    secret = settings.object_store_secret()
    if secret is None:
        return Folder(Path(url))
    options = secret.options
    keys = None if "key_id" not in options else (options["key_id"], options["secret"])
    return Bucket(url, endpoint=_endpoint(settings), region=options.get("region"), keys=keys)


def _with(settings: DuckLakeSettings, bucket: BucketAddress | None) -> DuckLakeSettings:
    """The same lakehouse with its files in ``bucket``, or in the project's own place."""
    fields = DuckLakeSettings.model_fields
    update: dict[str, Any] = {name: fields[name].default for name in (*_SETTINGS, *_SECRETS)}
    if bucket is not None:
        update |= {
            "ducklake_data_path": bucket.url,
            "ducklake_s3_endpoint": bucket.endpoint,
            "ducklake_s3_region": bucket.region,
            "ducklake_s3_access_key_id": bucket.access_key,
            "ducklake_s3_secret_access_key": SecretStr(bucket.secret_key),
        }
    after = settings.model_copy(update=update)
    try:
        after.refuse_data_left_on_disk()
    except PhloConfigError:
        # The old files stay on disk after the move, so the settings say that the lakehouse is not
        # there any more.
        after = after.model_copy(update={"ducklake_data_path": after.data_path()})
    return after


def read_every_table(settings: DuckLakeSettings, error: type[RuntimeError]) -> int:
    """Read a row of every table of the lakehouse that ``settings`` open; return how many there are."""
    catalog = quote_identifier(settings.ducklake_catalog_name)
    with lake_connection(settings, read_only=True) as conn:
        tables = conn.execute(
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_catalog = ? AND table_type = 'BASE TABLE' ORDER BY 1, 2",
            [settings.ducklake_catalog_name],
        ).fetchall()
        for schema, table in tables:
            name = f"{catalog}.{quote_identifier(schema)}.{quote_identifier(table)}"
            try:
                conn.execute(f"SELECT * FROM {name} LIMIT 1").fetchall()
            except duckdb.Error as exc:
                raise error(
                    f"{schema}.{table} could not be read there: {first_line(exc)}"
                ) from None
    return len(tables)


class LakeFilesMove:
    """A move of the lakehouse's files to where ``after`` has them (``FilesMove``)."""

    def __init__(self, before: DuckLakeSettings, bucket: BucketAddress | None) -> None:
        """Plan the move of the lakehouse at ``before`` to ``bucket``, or back into the project."""
        self._before = before
        self._after = _with(before, bucket)
        self.source = files_home(before)
        self.target = files_home(self._after)
        self.settings: Mapping[str, str | None] = {
            name.upper(): str(getattr(self._after, name) or "") or None for name in _SETTINGS
        }
        self.secrets: Mapping[str, str | None] = {
            "DUCKLAKE_S3_ACCESS_KEY_ID": bucket.access_key if bucket else None,
            "DUCKLAKE_S3_SECRET_ACCESS_KEY": bucket.secret_key if bucket else None,
        }

    def check(self) -> None:
        """Try the target with DuckDB too, since that writes the tables there."""
        target = _tree(self._after)
        if not isinstance(target, Bucket):
            return
        target.try_out()
        if not self.target.in_project:
            there = target.files()
            ours = _tree(self._before).files()
            if there and not any(ours.get(name) == size for name, size in there.items()):
                raise FilesMoveError(
                    f"{self.target.url} holds other files already. Choose a folder with nothing "
                    "in it"
                )
        self._try_duckdb()

    def _try_duckdb(self) -> None:
        secret = self._after.object_store_secret()
        assert secret is not None
        probe = f"{self._after.data_path()}phlo-was-here-{uuid.uuid4().hex[:8]}.parquet"
        conn = new_connection(self._after.extension_directory())
        try:
            load_extensions(conn, ("httpfs",))
            trust_stack_ca(conn)
            conn.execute(secret_sql("phlo_probe", secret))
            conn.execute(f"COPY (SELECT 1 AS one) TO {quote_literal(probe)} (FORMAT parquet)")
            conn.execute(f"SELECT * FROM read_parquet({quote_literal(probe)})").fetchall()
        except duckdb.Error as exc:
            raise FilesMoveError(f"DuckDB could not use the bucket: {first_line(exc)}") from None
        finally:
            conn.close()
            target = _tree(self._after)
            assert isinstance(target, Bucket)
            target.remove(probe.rsplit("/", 1)[1])

    def copy(self, *, progress: Callable[[str], None]) -> CopiedFiles:
        """Copy every file the target does not have."""
        return copy_files(_tree(self._before), _tree(self._after), progress=progress)

    def try_tables(self) -> int:
        """Read a row of every table with the files where they are now."""
        return read_every_table(self._after, FilesMoveError)

    def finish(self) -> None:
        """Note the new place in the catalogue, for tools that are only given its address."""
        table = f"{self._after.metadata_database()}.ducklake_metadata"
        where = quote_literal(self._after.data_path())

        def note() -> None:
            with lake_connection(self._after) as conn:
                conn.execute(f"UPDATE {table} SET value = {where} WHERE key = 'data_path'")

        retry_transient(note)


def plan_files_move(settings: DuckLakeSettings, bucket: BucketAddress | None) -> LakeFilesMove:
    """Plan the move; FilesMoveError when the files are there already or it cannot be made."""
    try:
        move = LakeFilesMove(settings, bucket)
    except PhloConfigError as exc:
        raise FilesMoveError(exc.message) from exc
    if settings.catalog()[0] == "motherduck":
        # MotherDuck has the address and the keys of the bucket too.
        raise FilesMoveError(
            "The catalogue is in MotherDuck, which reads the files where they are. Bring it back "
            "first: phlo storage use motherduck --back"
        )
    if (move.source.url, move.source.endpoint) == (move.target.url, move.target.endpoint):
        raise FilesMoveError(f"The files are in {move.source.url} already")
    return move
