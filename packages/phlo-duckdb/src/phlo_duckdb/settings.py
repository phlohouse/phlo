"""DuckDB engine settings: resource limits and where extensions are kept."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, PrivateAttr

from phlo.config.base import BaseConfig
from phlo.config.cache import project_root_cached


class DuckDBSettings(BaseConfig):
    """Limits for queries the DuckDB engine runs in-process."""

    duckdb_threads: int = Field(default=0, description="Worker threads per query (0: all cores)")
    duckdb_memory_limit: str = Field(
        default="", description="Memory limit per connection, for example 4GB (empty: DuckDB's)"
    )
    duckdb_extension_directory: str = Field(
        default="",
        description=(
            "Where DuckDB keeps extensions. Empty means .phlo/duckdb/extensions in the "
            "project, so containers need no writable home directory."
        ),
    )
    duckdb_dbt_threads: int = Field(default=1, description="dbt threads on DuckDB")

    _engine_root: Path | None = PrivateAttr(default=None)

    def extension_directory(self) -> str:
        """Return the extension directory to use."""
        if self.duckdb_extension_directory.strip():
            return self.duckdb_extension_directory.strip()
        if self._engine_root is None:
            from phlo.config.env import resolve_project_root

            root = Path(resolve_project_root(None))
        else:
            root = self._engine_root
        return str(root / ".phlo" / "duckdb" / "extensions")


@project_root_cached
def get_settings(project_root: Path) -> DuckDBSettings:
    """Return cached DuckDB settings for the selected project root."""
    settings = DuckDBSettings()  # project_root_cached selects the root
    settings._engine_root = Path(project_root)
    return settings
