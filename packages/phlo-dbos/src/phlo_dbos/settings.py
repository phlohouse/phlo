"""Where runs on DBOS keep their state and how much they run at once."""

from __future__ import annotations

from pathlib import Path

from phlo.config.base import BaseConfig
from phlo.config.cache import project_root_cached
from phlo.config.process_base import ProcessOverrides
from pydantic import Field, PrivateAttr


class DbosSettings(BaseConfig):
    """Settings of the DBOS orchestrator."""

    phlo_dbos_database_url: str = Field(
        default="",
        description=(
            "Database that keeps runs, their finished steps and schedules, for example "
            "postgresql://user:password@host/phlo_runs. Empty means a SQLite file at "
            ".phlo/dbos/runs.sqlite in the project."
        ),
    )
    phlo_dbos_max_concurrency: int = Field(
        default=8, ge=1, description="Assets one launch runs at the same time"
    )
    phlo_dbos_max_launches: int = Field(
        default=4, ge=1, description="Launches phlo worker runs at the same time"
    )
    phlo_dbos_history_days: int = Field(
        default=90, ge=1, description="Days finished runs are kept in the run database"
    )

    _root: Path = PrivateAttr(default=Path())

    @property
    def state_dir(self) -> Path:
        """The folder holding the SQLite file and this machine's locks."""
        return self._root / ".phlo" / "dbos"

    @property
    def database_url(self) -> str:
        """The run database's SQLAlchemy URL."""
        url = self.phlo_dbos_database_url.strip()
        if not url:
            return f"sqlite:///{self.state_dir / 'runs.sqlite'}"
        for scheme in ("postgresql://", "postgres://"):
            if url.startswith(scheme):
                return "postgresql+psycopg://" + url.removeprefix(scheme)
        return url


class DbosProcessSettings(ProcessOverrides):
    """What the ``dbos-worker`` container, or the command that runs one in it, says."""

    phlo_dbos_in_worker: bool = Field(
        False,
        validation_alias="PHLO_DBOS_IN_WORKER",
        description="Set in the dbos-worker container, where phlo commands run what they are asked to instead of handing it over; default false.",
    )
    phlo_dbos_launched_by: str | None = Field(
        None,
        validation_alias="PHLO_DBOS_LAUNCHED_BY",
        description="Who ran `phlo materialize` on the host, passed to the command in the dbos-worker container; no default.",
    )


def get_process_settings() -> DbosProcessSettings:
    """The environment of this process now."""
    return DbosProcessSettings()


@project_root_cached
def get_settings(project_root: Path) -> DbosSettings:
    """Return cached DBOS settings for the selected project root."""
    settings = DbosSettings()
    settings._root = Path(project_root)
    return settings
