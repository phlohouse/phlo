"""DuckLake settings: where the catalogue and the table data live.

By default both live in the project, under ``.phlo/ducklake/``: the catalogue
is a SQLite file and the data is Parquet beside it. Inside the stack's
containers the project is mounted at the same root, so every process sees the
same lakehouse. ``DUCKLAKE_CATALOG=postgres`` keeps the catalogue in the project's
own PostgreSQL instead. With a location, such as
``postgres:host=db dbname=lake user=lake``, it is a database outside the project.
``motherduck:NAME`` is MotherDuck's DuckLake database of that name: the catalogue is
there, and DuckDB still works in the project's own processes.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any, Self
from urllib.parse import urlsplit

from phlo.capabilities.interfaces import EngineSecret
from phlo.config.base import BaseConfig
from phlo.config.cache import project_root_cached
from phlo.config.env import use_project_root
from phlo.config.object_store import ObjectStoreAddressing, S3Access
from phlo.config.project_database import project_database_url
from phlo.exceptions import PhloConfigError
from phlo.plugins.stack_hosts import is_stack_host
from pydantic import Field, PrivateAttr, SecretStr, field_validator

# DuckLake metadata backends and the DuckDB extension each needs.
CATALOG_BACKENDS: dict[str, str | None] = {
    "sqlite": "sqlite",
    "duckdb": None,
    "postgres": "postgres",
    "mysql": "mysql",
    "motherduck": "motherduck",
}

# MotherDuck keeps a DuckLake database's own tables in a database of this name.
_MOTHERDUCK_TABLES = "__ducklake_metadata_"

# Where the project's own PostgreSQL holds DuckLake's tables.
_PROJECT_DATABASE_SCHEMA = "ducklake"

# Data path URL schemes DuckDB reaches through its httpfs S3 client.
S3_SCHEMES = frozenset({"s3", "s3a", "s3n"})
URL_STYLES = frozenset({"path", "vhost"})


# The server in a database's location: host=NAME, or postgresql://user:password@NAME:5432/db.
_DATABASE_HOST = re.compile(r"\bhost\s*=\s*'?([^\s';]+)|://(?:[^/@]*@)?([^/:?]+)")


# The kinds of catalogue that are a file on this computer.
FILE_CATALOGUES = frozenset({"sqlite", "duckdb"})


class DuckLakeSettings(BaseConfig):
    """Location and naming of the project's DuckLake."""

    ducklake_catalog: str = Field(
        default="",
        description=(
            "Where DuckLake keeps its catalogue, as BACKEND:LOCATION, with sqlite, postgres, mysql, duckdb or motherduck. Without it, a file: .phlo/ducklake/catalog.sqlite. postgres alone means the project's own PostgreSQL. A duckdb file allows only one process at a time."
        ),
    )
    ducklake_motherduck_token: SecretStr = Field(
        default=SecretStr(""),
        description=(
            "MotherDuck access token, for a catalogue in MotherDuck. `phlo storage use motherduck` sets it."
        ),
    )
    ducklake_data_path: str = Field(
        default="",
        description="Directory holding the Parquet table data. Empty means .phlo/ducklake/data.",
    )
    ducklake_catalog_name: str = Field(
        default="lake",
        description="Catalogue name the lakehouse's tables are queried under (lake.raw.events).",
    )
    ducklake_metadata_schema: str = Field(
        default="",
        description=(
            "The database schema for DuckLake's own tables. Without it, ducklake in the project's PostgreSQL, and the usual schema elsewhere. Set it before you make the lakehouse. It does not work with sqlite."
        ),
    )
    ducklake_default_namespace: str = Field(
        default="raw", description="Namespace (schema) for table names given without one"
    )
    ducklake_extension_directory: str = Field(
        default="",
        description=(
            "Where DuckDB keeps the ducklake extension. Empty means .phlo/duckdb/extensions "
            "in the project, so containers need no writable home directory."
        ),
    )

    ducklake_s3_access_key_id: str = Field(
        default="",
        description=(
            "Access key for an S3 data path. Empty means the key of the in-stack object store "
            "the data is in, or the S3_ACCESS_KEY_ID secret."
        ),
    )
    ducklake_s3_secret_access_key: SecretStr = Field(
        default=SecretStr(""),
        description=(
            "Secret key for tables kept in S3. Set DUCKLAKE_S3_ACCESS_KEY_ID too. Without it, the key of the project's object store."
        ),
    )
    # The s3 object store provider's project secrets.
    s3_access_key_id: str = Field(
        default="", description="Access key ID of the project's own S3 bucket"
    )
    s3_secret_access_key: SecretStr = Field(
        default=SecretStr(""), description="Secret access key of the project's own S3 bucket"
    )
    ducklake_s3_endpoint: str = Field(
        default="",
        description=(
            "Address of an S3-compatible service, such as https://ACCOUNT_ID.r2.cloudflarestorage.com. Without it, AWS or the object_store of phlo.yaml."
        ),
    )
    ducklake_s3_region: str = Field(
        default="",
        description="Bucket region (auto for R2). Empty means the object store's or DuckDB's.",
    )
    ducklake_s3_url_style: str = Field(
        default="",
        description=(
            "path or vhost addressing. Empty means path with an endpoint, vhost on AWS, "
            "or what phlo.yaml's object_store block says."
        ),
    )
    ducklake_s3_credential_chain: bool = Field(
        default=False,
        description=(
            "Take S3 credentials from the machine's AWS credential chain (environment, "
            "profile, instance role) instead of keys. Off by default."
        ),
    )

    _lake_root: Path | None = PrivateAttr(default=None)
    # The answers that settings made by `for_one_attach` keep, by method; None keeps none.
    _kept: dict[str, Any] | None = PrivateAttr(default=None)

    @field_validator("ducklake_s3_url_style")
    @classmethod
    def _check_url_style(cls, value: str) -> str:
        value = value.strip().lower()
        if value and value not in URL_STYLES:
            raise ValueError("DUCKLAKE_S3_URL_STYLE must be path or vhost")
        return value

    @field_validator("ducklake_metadata_schema")
    @classmethod
    def _check_metadata_schema(cls, value: str) -> str:
        return value.strip()

    def for_one_attach(self) -> Self:
        """Return a copy that finds the project's object store once.

        Attaching a lakehouse asks for its data path several times, and each time phlo.yaml
        and the store providers say where it is. The copy is for one attach, so a
        change to phlo.yaml still counts from the next one.
        """
        copy = self.model_copy()
        copy._kept = {}
        return copy

    def _keep(self, name: str, find: Callable[[], Any]) -> Any:
        if self._kept is None:
            return find()
        if name not in self._kept:
            self._kept[name] = find()
        return self._kept[name]

    def _root(self) -> Path:
        if self._lake_root is not None:
            return self._lake_root
        from phlo.config.env import resolve_project_root

        return Path(resolve_project_root(None))

    def project_root(self) -> Path:
        """Return the project these settings belong to."""
        return self._root()

    def lake_dir(self) -> Path:
        """Return the project's default lake directory."""
        return self._root() / ".phlo" / "ducklake"

    def catalog(self) -> tuple[str, str]:
        """Return ``(backend, location)`` for the DuckLake catalogue.

        Raises PhloConfigError for a backend DuckLake cannot use.
        """
        raw = self.ducklake_catalog.strip()
        if not raw:
            return "sqlite", str(self.lake_dir() / "catalog.sqlite")
        if self.in_project_database:
            with use_project_root(self._root()):
                return "postgres", project_database_url()
        backend, sep, location = raw.partition(":")
        backend = backend.strip().lower()
        if not sep or backend not in CATALOG_BACKENDS or not location.strip():
            raise PhloConfigError(
                message=f"DUCKLAKE_CATALOG={raw!r} is not BACKEND:LOCATION",
                suggestions=[
                    "Use sqlite:/path/catalog.sqlite (the default backend)",
                    "Or postgres for the project's own PostgreSQL",
                    "Or postgres:host=... dbname=... user=... for another database",
                    f"Backends: {', '.join(sorted(CATALOG_BACKENDS))}",
                ],
            )
        location = location.strip()
        if backend in FILE_CATALOGUES and not Path(location).is_absolute():
            location = str(self._root() / location)
        return backend, location

    @property
    def in_project_database(self) -> bool:
        """Whether the catalogue is in the project's own PostgreSQL."""
        return self.ducklake_catalog.strip().lower() == "postgres"

    def outside_catalog(self) -> str | None:
        """Where the catalogue is, when that is no file or database of the project."""
        if self.in_project_database:
            return None
        backend, location = self.catalog()
        if self.catalog_is_local_file():
            inside = self._root() in Path(location).parents
            return None if inside else f"the {backend} file {location}"
        if backend == "motherduck":
            return f"the MotherDuck database {location}"
        found = _DATABASE_HOST.search(location)
        host = (found.group(1) or found.group(2)) if found else ""
        return None if is_stack_host(host) else f"the {backend} database {host}".strip()

    def metadata_schema(self) -> str:
        """Return the catalogue schema DuckLake keeps its tables in, or "" for the default.

        Raises PhloConfigError when the catalogue backend has no schemas to put
        them in, rather than letting the first ATTACH fail.
        """
        schema = self.ducklake_metadata_schema
        if schema and self.catalog()[0] == "sqlite":
            raise PhloConfigError(
                message=(
                    f"DUCKLAKE_METADATA_SCHEMA={schema!r} needs a catalogue with schemas, "
                    "but the catalogue is a SQLite file"
                ),
                suggestions=[
                    "Unset DUCKLAKE_METADATA_SCHEMA for a sqlite catalogue",
                    "Or use a postgres: (or duckdb:) catalogue in DUCKLAKE_CATALOG",
                ],
            )
        if not schema and self.in_project_database:
            return _PROJECT_DATABASE_SCHEMA  # beside phlo's own schemas, out of public
        return schema

    def metadata_database(self) -> str:
        """Return the quoted SQL prefix of DuckLake's own tables, ``catalog[.schema]``.

        DuckDB attaches the catalogue as ``__ducklake_metadata_<alias>``; its
        tables sit in the metadata schema when one is set, else in the default.
        """
        parts = [f"__ducklake_metadata_{self.ducklake_catalog_name}"]
        if schema := self.metadata_schema():
            parts.append(schema)
        return ".".join('"' + part.replace('"', '""') + '"' for part in parts)

    def project_object_store(self) -> ObjectStoreAddressing | None:
        """Return the addressing of the project's S3 object store, or None.

        Two stores count: phlo.yaml's S3 ``object_store`` block, and an in-stack
        store phlo.yaml switches on by name (``services.enabled: [seaweedfs]``),
        whose endpoint is the one this process reaches it on. The bundled MinIO
        of a stack that merely includes it is not where a DuckLake keeps its
        data unless DUCKLAKE_DATA_PATH says so.
        """
        return self._keep("project_object_store", self._find_project_object_store)

    def _find_project_object_store(self) -> ObjectStoreAddressing | None:
        bundled = self._bundled_store()
        if bundled is not None:
            addressing, access = bundled
            return replace(addressing, endpoint=access.endpoint)
        from phlo.config.project import load_project_config

        if not isinstance(load_project_config(self._root()).get("object_store"), dict):
            return None
        from phlo.config.object_store import AddressableObjectStore
        from phlo.plugins.object_store import selected_object_store

        provider = selected_object_store()
        if not isinstance(provider, AddressableObjectStore):
            return None
        addressing = provider.addressing()
        return addressing if addressing.protocol == "s3" else None

    def _bundled_store(self) -> tuple[ObjectStoreAddressing, S3Access] | None:
        """The addressing and client access of an in-stack store phlo.yaml switches on."""
        return self._keep("bundled_store", self._find_bundled_store)

    def _find_bundled_store(self) -> tuple[ObjectStoreAddressing, S3Access] | None:
        from phlo.config.object_store import AddressableObjectStore, S3AccessibleObjectStore
        from phlo.config.project import load_project_config
        from phlo.plugins.object_store import enabled_object_store

        if isinstance(load_project_config(self._root()).get("object_store"), dict):
            return None
        with use_project_root(self._root()):
            provider = enabled_object_store()
            if not isinstance(provider, AddressableObjectStore) or not isinstance(
                provider, S3AccessibleObjectStore
            ):
                return None
            addressing = provider.addressing()
            if addressing.protocol != "s3":
                return None
            return addressing, provider.s3_access()

    def data_path(self) -> str:
        """Return the data directory, with a trailing slash as DuckLake expects."""
        raw = self.ducklake_data_path.strip()
        if not raw:
            store = self.project_object_store()
            path = store.location("ducklake") if store else str(self.lake_dir() / "data")
        elif "://" in raw or Path(raw).is_absolute():
            path = raw
        else:
            path = str(self._root() / raw)
        return path if path.endswith("/") else path + "/"

    def remote_data(self) -> bool:
        """Whether the table data lives behind a URL rather than on disk."""
        return "://" in self.data_path()

    def s3_addressing(self) -> dict[str, Any]:
        """Return how DuckDB addresses the data path's bucket, without credentials.

        Keys are DuckDB S3 secret options: ``region``, ``endpoint`` (host:port),
        ``use_ssl`` and ``url_style``, each only when it applies. Unset
        settings take phlo.yaml's S3 ``object_store`` block when the data
        lives in that bucket.
        """
        data = self.data_path()
        store = self.project_object_store() if not self.ducklake_s3_endpoint.strip() else None
        if store is not None and urlsplit(store.root).netloc != urlsplit(data).netloc:
            store = None  # another bucket: phlo.yaml's endpoint says nothing about it
        endpoint = self.ducklake_s3_endpoint.strip() or (store.endpoint if store else "")
        options: dict[str, Any] = {}
        region = self.ducklake_s3_region.strip() or (store.region if store else "")
        if region:
            options["region"] = region
        if endpoint:
            parsed = urlsplit(endpoint if "://" in endpoint else f"https://{endpoint}")
            # DuckDB takes host:port and the scheme as a separate switch.
            options["endpoint"] = parsed.netloc
            options["use_ssl"] = parsed.scheme != "http"
        url_style = self.ducklake_s3_url_style
        if not url_style and store is not None:
            url_style = "path" if store.path_style else "vhost"
        if not url_style and endpoint:
            url_style = "path"
        if url_style:
            options["url_style"] = url_style
        return options

    def object_store_secret(self) -> EngineSecret | None:
        """Return the DuckDB secret that reaches a remote data path, or None for local data.

        Raises PhloConfigError for a scheme DuckDB cannot write through, or for a
        remote data path with no credentials, rather than letting DuckDB fail
        with an opaque 403 later.
        """
        data = self.data_path()
        if "://" not in data:
            return None
        scheme = urlsplit(data).scheme.lower()
        if scheme not in S3_SCHEMES:
            raise PhloConfigError(
                message=f"DuckLake can't keep its data at {data}: only s3:// paths are supported",
                suggestions=[
                    "Use an S3-compatible bucket (AWS S3, R2, MinIO, RustFS, Tigris) "
                    "with DUCKLAKE_S3_ENDPOINT for non-AWS services",
                ],
            )
        options: dict[str, Any] = {}
        if self.ducklake_s3_credential_chain:
            options["provider"] = "credential_chain"
        else:
            pair = self._s3_keys(data)
            missing = [name for name, value in pair.items() if not value]
            if missing:
                raise PhloConfigError(
                    message=(
                        f"DuckLake's data is at {data}, but {' and '.join(missing)} "
                        f"{'is' if len(missing) == 1 else 'are'} not set"
                    ),
                    suggestions=[
                        "Set them with `phlo secrets set DUCKLAKE_S3_ACCESS_KEY_ID` and "
                        "`phlo secrets set DUCKLAKE_S3_SECRET_ACCESS_KEY`",
                        "Or set the project's S3_ACCESS_KEY_ID / S3_SECRET_ACCESS_KEY secrets",
                        "Or set DUCKLAKE_S3_CREDENTIAL_CHAIN=true to use the machine's "
                        "AWS credentials (environment, profile or instance role)",
                        "A store that runs with the stack has a generated key: "
                        "run `phlo services init`",
                    ],
                )
            options["key_id"], options["secret"] = pair.values()
        options.update(self.s3_addressing())
        # Only the lakehouse's own files use these credentials.
        options["scope"] = data
        return EngineSecret(kind="s3", options=options)

    def _s3_keys(self, data: str) -> dict[str, str]:
        """Return the key ID and secret for ``data``, each under the setting it comes from.

        The keys always come as a pair from one place: the lakehouse's own settings
        when either is set, else the in-stack store the data is in, else the
        project's S3 secrets. A half-set pair is never completed from another.
        """
        own = {
            "DUCKLAKE_S3_ACCESS_KEY_ID": self.ducklake_s3_access_key_id.strip(),
            "DUCKLAKE_S3_SECRET_ACCESS_KEY": (
                self.ducklake_s3_secret_access_key.get_secret_value().strip()
            ),
        }
        if any(own.values()):
            return own
        if access := self.bundled_access(data):
            return {
                "The store's access key": access.access_key,
                access.secret_name: access.secret_key,
            }
        project = {
            "S3_ACCESS_KEY_ID": self.s3_access_key_id.strip(),
            "S3_SECRET_ACCESS_KEY": self.s3_secret_access_key.get_secret_value().strip(),
        }
        return project if any(project.values()) else own

    def bundled_access(self, data: str) -> S3Access | None:
        """How to reach ``data`` in the in-stack store phlo.yaml switches on, if it is there.

        An explicit DUCKLAKE_S3_ENDPOINT is somewhere else, whatever the bucket
        is called, and must never be sent the store's keys.
        """
        bundled = None if self.ducklake_s3_endpoint.strip() else self._bundled_store()
        if bundled is None:
            return None
        addressing, access = bundled
        same_bucket = urlsplit(addressing.root).netloc == urlsplit(data).netloc
        return access if same_bucket else None

    def refuse_data_left_on_disk(self) -> None:
        """Raise PhloConfigError when the lakehouse moved to a bucket but its files did not.

        Switching on an object store moves the default data path into it. The
        catalogue names files relative to the data path, so tables whose files
        are still on disk would fail to read, and new writes would split the lakehouse.
        Files that belong to another catalogue, such as the puddle a project
        moved away from and can still go back to, are none of this lakehouse's.
        """
        if self.ducklake_data_path.strip() or not self.remote_data():
            return
        local = self.lake_dir() / "data"
        default_catalog = self.lake_dir() / "catalog.sqlite"
        if default_catalog.is_file() and self.catalog() != ("sqlite", str(default_catalog)):
            return
        if next(local.rglob("*.parquet"), None) is None:
            return
        raise PhloConfigError(
            message=(
                f"This lakehouse's tables are in {local}, but phlo.yaml's object store "
                f"puts its data at {self.data_path()}"
            ),
            suggestions=[
                "Keep the data on disk: set DUCKLAKE_DATA_PATH: .phlo/ducklake/data "
                "under env: in phlo.yaml, then run `phlo services init`",
                "Or move it: do that first, and then run `phlo storage use here`",
            ],
        )

    def extension_directory(self) -> str:
        """Return the DuckDB extension directory to use."""
        raw = self.ducklake_extension_directory.strip()
        if raw:
            return raw
        return str(self._root() / ".phlo" / "duckdb" / "extensions")

    def attach_path(self) -> str:
        """Return the ``ATTACH`` target, for example ``ducklake:sqlite:/lake/catalog.sqlite``."""
        backend, location = self.catalog()
        if backend == "motherduck":
            return f"ducklake:{self.motherduck_tables()}"
        return f"ducklake:{backend}:{location}"

    def motherduck_tables(self) -> str:
        """The address in MotherDuck of the database with DuckLake's own tables."""
        return f"md:{_MOTHERDUCK_TABLES}{self.catalog()[1]}"

    def engine_settings(self) -> dict[str, str]:
        """What DuckDB must be told once, before it attaches the catalogue.

        Raises PhloConfigError without a token: DuckDB would wait for someone to sign in
        with a browser.
        """
        if self.catalog()[0] != "motherduck":
            return {}
        token = self.ducklake_motherduck_token.get_secret_value().strip()
        if not token:
            raise PhloConfigError(
                message=(
                    "The lakehouse's catalogue is in MotherDuck, but DUCKLAKE_MOTHERDUCK_TOKEN is not set"
                ),
                suggestions=[
                    "Make an access token in MotherDuck, then run "
                    "`phlo secrets set DUCKLAKE_MOTHERDUCK_TOKEN`",
                ],
            )
        # Only what is attached by name: else every database of the account comes along.
        return {"motherduck_token": token, "motherduck_attach_mode": "single"}

    def catalog_has_password(self) -> bool:
        """Whether the catalogue location carries a password (a Postgres or MySQL DSN)."""
        backend, location = self.catalog()
        if backend in {*FILE_CATALOGUES, "motherduck"}:
            return False
        lowered = location.lower()
        return "password=" in lowered or bool(re.search(r"://[^/@:]+:[^/@]+@", location))

    def extensions(self) -> tuple[str, ...]:
        """Return the DuckDB extensions the catalogue needs, ducklake first."""
        backend, _ = self.catalog()
        extra = CATALOG_BACKENDS[backend]
        names = ("ducklake", extra) if extra else ("ducklake",)
        return (*names, "httpfs") if self.remote_data() else names

    def catalogue_extensions(self) -> tuple[str, ...]:
        """Return the DuckDB extensions that open the catalogue as a plain database."""
        extra = CATALOG_BACKENDS[self.catalog()[0]]
        return (extra,) if extra else ()

    def catalog_is_local_file(self) -> bool:
        """Whether the catalogue is a file on disk, which takes one writer at a time."""
        return self.catalog()[0] in FILE_CATALOGUES

    def local_catalog_missing(self) -> bool:
        """Whether the catalogue is a local file that nothing has created yet."""
        return self.catalog_is_local_file() and not Path(self.catalog()[1]).exists()

    def prepare_local_paths(self) -> None:
        """Create the local catalogue and data directories when they live on disk."""
        if self.catalog_is_local_file():
            Path(self.catalog()[1]).parent.mkdir(parents=True, exist_ok=True)
        data = self.data_path()
        if "://" not in data:
            Path(data).mkdir(parents=True, exist_ok=True)


@project_root_cached
def get_settings(project_root: Path) -> DuckLakeSettings:
    """Return cached DuckLake settings for the selected project root."""
    settings = DuckLakeSettings()  # project_root_cached selects the root
    settings._lake_root = Path(project_root)
    return settings
