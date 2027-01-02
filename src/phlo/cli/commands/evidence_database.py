"""Reads for ``phlo compliance export-evidence`` what the project's database holds."""

from __future__ import annotations

import json
import subprocess

import click

from phlo.cli.commands.in_service import not_running_hint
from phlo.compliance.evidence.database import Evidence, nothing, read_database
from phlo.config.env import project_env_value
from phlo.config.process import get_process_settings
from phlo.config.project_database import project_database_url, project_has_database
from phlo.config.secrets import MissingSecretError
from phlo.logging import get_logger
from phlo.plugins.observatory_settings import StorageUnavailableError

logger = get_logger(__name__)

_READER = ("python", "-m", "phlo.compliance.evidence.database")


class DatabaseUnreadableError(RuntimeError):
    """The project has a database, and nobody here can read it."""


def read_project_database(project_id: str | None) -> Evidence | None:
    """Return the evidence in the project's database, or None for a project without one.

    In production only the stack's own services reach the database. When it does not
    answer here, one of them reads it.
    """
    own = get_process_settings().api_database_url
    runs = project_env_value("PHLO_RUN_EVIDENCE_DB_URL") or None
    named = project_env_value("PHLO_API_DB_URL") or runs
    if not named and not project_has_database():
        return None
    try:
        return read_database(named or project_database_url(), project_id, runs_dsn=runs)
    except (ImportError, MissingSecretError, StorageUnavailableError) as exc:
        reason: Exception = exc
    except Exception as exc:
        import psycopg2

        if not isinstance(exc, psycopg2.Error):
            raise
        reason = exc
    if not own and (command := _in_the_stack()):
        logger.debug("evidence_database_read_in_the_stack", reason=str(reason))
        return _read_there(command)
    raise DatabaseUnreadableError(str(reason).strip()) from reason


def _in_the_stack() -> list[str] | None:
    """How to run the reader in a service that reaches the database; None without one."""
    from phlo.cli.commands.services.common import load_compose_service_names
    from phlo.cli.commands.services.utils import ensure_phlo_dir
    from phlo.cli.infrastructure.compose import compose_base_cmd, host_identity_exec_args
    from phlo.cli.infrastructure.utils import get_project_name
    from phlo.config.project import runs_without_containers
    from phlo.orchestrators.selection import get_active_orchestrator
    from phlo.plugins.compose.secret_env import with_secret_env

    if runs_without_containers():
        return None
    try:
        phlo_dir = ensure_phlo_dir()
        there = set(load_compose_service_names(phlo_dir / "docker-compose.yml"))
    except (OSError, SystemExit, click.ClickException):
        return None
    # The API keeps the signed log, and has the key to check it with.
    service = "phlo-api" if "phlo-api" in there else get_active_orchestrator().exec_service_name()
    if service in there:
        return [
            *compose_base_cmd(
                phlo_dir=phlo_dir, project_name=get_project_name(), creates_containers=False
            ),
            "exec",
            "-T",
            *host_identity_exec_args(service),
            service,
            *with_secret_env(_READER),
        ]
    return None


def _read_there(command: list[str]) -> Evidence:
    try:
        done = subprocess.run(command, check=False, capture_output=True, text=True)
    except OSError as exc:
        raise DatabaseUnreadableError(str(exc)) from exc
    if done.returncode:
        said = done.stderr.strip().splitlines()
        raise DatabaseUnreadableError(
            not_running_hint(done.stderr).strip() or (said[-1] if said else "The service failed.")
        )
    try:
        # Whatever else the service prints comes before it.
        found = json.loads(done.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError) as exc:
        raise DatabaseUnreadableError("The service answered with something else.") from exc
    return {**nothing(), **found}
