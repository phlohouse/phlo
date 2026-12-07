"""DuckLake settings: where the catalogue and the table data live.

By default both live in the project, under ``.phlo/ducklake/``: the catalogue
is a SQLite file and the data is Parquet beside it. Inside the stack's
containers the project is mounted at the same root, so every process sees the
same lake. ``DUCKLAKE_CATALOG`` points the catalogue at another backend, for
example ``postgres:host=db dbname=lake user=lake`` for a catalogue several
machines share.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, PrivateAttr

from phlo.config.base import BaseConfig
from phlo.config.cache import project_root_cached
from phlo.exceptions import PhloConfigError

# DuckLake metadata backends and the DuckDB extension each needs.
CATALOG_BACKENDS: dict[str, str | None] = {
    "sqlite": "sqlite",
    "duckdb": None,
    "postgres": "postgres",
    "mysql": "mysql",
}


class DuckLakeSettings(BaseConfig):
    """Location and naming of the project's DuckLake."""

    ducklake_catalog: str = Field(
        default="",
        description=(
            "DuckLake catalogue as <backend>:<location> (sqlite, postgres, mysql or duckdb). "
            "Empty means a SQLite file at .phlo/ducklake/catalog.sqlite in the project. "
            "A duckdb catalogue file allows only one process at a time."
        ),
    )
    ducklake_data_path: str = Field(
        default="",
        description="Directory holding the Parquet table data. Empty means .phlo/ducklake/data.",
    )
    ducklake_catalog_name: str = Field(
        default="lake",
        description="Catalog name the lake's tables are queried under (lake.raw.events).",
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

    _lake_root: Path | None = PrivateAttr(default=None)

    def _root(self) -> Path:
        if self._lake_root is not None:
            return self._lake_root
        from phlo.config.env import resolve_project_root

        return Path(resolve_project_root(None))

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
        backend, sep, location = raw.partition(":")
        backend = backend.strip().lower()
        if not sep or backend not in CATALOG_BACKENDS or not location.strip():
            raise PhloConfigError(
                message=f"DUCKLAKE_CATALOG={raw!r} is not <backend>:<location>",
                suggestions=[
                    "Use sqlite:/path/catalog.sqlite (the default backend)",
                    "Or postgres:host=... dbname=... user=... for a shared catalogue",
                    f"Backends: {', '.join(sorted(CATALOG_BACKENDS))}",
                ],
            )
        location = location.strip()
        if backend in {"sqlite", "duckdb"} and not Path(location).is_absolute():
            location = str(self._root() / location)
        return backend, location

    def data_path(self) -> str:
        """Return the data directory, with a trailing slash as DuckLake expects."""
        raw = self.ducklake_data_path.strip()
        if not raw:
            path = str(self.lake_dir() / "data")
        elif "://" in raw or Path(raw).is_absolute():
            path = raw
        else:
            path = str(self._root() / raw)
        return path if path.endswith("/") else path + "/"

    def extension_directory(self) -> str:
        """Return the DuckDB extension directory to use."""
        raw = self.ducklake_extension_directory.strip()
        if raw:
            return raw
        return str(self._root() / ".phlo" / "duckdb" / "extensions")

    def attach_path(self) -> str:
        """Return the ``ATTACH`` target, for example ``ducklake:sqlite:/lake/catalog.sqlite``."""
        backend, location = self.catalog()
        return f"ducklake:{backend}:{location}"

    def extensions(self) -> tuple[str, ...]:
        """Return the DuckDB extensions the catalogue needs, ducklake first."""
        backend, _ = self.catalog()
        extra = CATALOG_BACKENDS[backend]
        return ("ducklake", extra) if extra else ("ducklake",)

    def prepare_local_paths(self) -> None:
        """Create the local catalogue and data directories when they live on disk."""
        backend, location = self.catalog()
        if backend in {"sqlite", "duckdb"}:
            Path(location).parent.mkdir(parents=True, exist_ok=True)
        data = self.data_path()
        if "://" not in data:
            Path(data).mkdir(parents=True, exist_ok=True)


@project_root_cached
def get_settings(project_root: Path) -> DuckLakeSettings:
    """Return cached DuckLake settings for the selected project root."""
    settings = DuckLakeSettings()  # project_root_cached selects the root
    settings._lake_root = Path(project_root)
    return settings
