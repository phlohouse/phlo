"""Service hooks for dbt-related setup.

This module provides lifecycle hooks for dbt compilation and setup during
Phlo service operations. After ``phlo services start`` it installs declared dbt
packages and compiles the models in the orchestrator's container (the service
its adapter names for CLI execution), so the manifest carries compiled SQL.

Example:
    >>> # Run via command line
    >>> # python -m phlo_dbt.hooks compile
    >>>
    >>> # Or use in service lifecycle
    >>> from phlo_dbt.hooks import compile_dbt
    >>> exit_code = compile_dbt()
    >>> if exit_code == 0:
    ...     print("Compilation successful")


Invoked standalone during dbt service lifecycle operations rather than imported
by other phlo modules; drives compilation through phlo.cli.infrastructure.
"""

from __future__ import annotations

import argparse
import platform
import shlex
from pathlib import Path

import yaml
from phlo.cli.infrastructure.command import CommandError, run_command
from phlo.cli.infrastructure.utils import get_project_name
from phlo.infrastructure import find_service_container
from phlo.logging import get_logger
from phlo.plugins.compose.secret_env import with_secret_env
from phlo.yaml_reader import load_yaml

from phlo_dbt.exec_env import exec_command
from phlo_dbt.settings import get_settings

logger = get_logger(__name__)


def _find_orchestrator_container(project_name: str) -> str | None:
    """The running container of the active orchestrator's exec service, if it has one."""
    from phlo.orchestrators.selection import get_active_orchestrator

    service = get_active_orchestrator().exec_service_name()
    if not service:
        return None
    return find_service_container(
        project_name=project_name,
        service_name=service,
        legacy_names=(f"{project_name}-{service}-webserver-1",),
        include_pattern=rf"{project_name}.*{service}",
        exclude_substrings=("daemon",),
    )


def _orchestrator_exec(container_name: str, script: str) -> list[str]:
    """Exec ``script`` in the orchestrator's container as the identity it runs as.

    As root, dbt would leave a root-owned ``target/`` in the mounted project that
    the next run, as the host user, cannot write (#1542).
    """
    from phlo.cli.infrastructure.compose import RUNTIME_HOME
    from phlo.infrastructure.container_backend import (
        container_host_identity,
        select_project_container_backend,
    )

    backend = select_project_container_backend()
    identity = container_host_identity(backend.name) if platform.system() == "Linux" else None
    return backend.container_exec_cmd(
        container_name=container_name,
        user=f"{identity[0]}:{identity[1]}" if identity else None,
        env={"HOME": RUNTIME_HOME} if identity else None,
        command=with_secret_env(["bash", "-c", script]),
    )


def _container_path(local_path: Path, project_root: Path | None = None) -> Path:
    project_root = (project_root or Path.cwd()).resolve()
    try:
        return Path("/app") / local_path.resolve().relative_to(project_root)
    except ValueError:
        return local_path


def declares_packages(project_dir: Path) -> bool:
    """Whether the dbt project declares packages for ``dbt deps`` to install.

    A project without ``packages.yml`` or ``dependencies.yml``, or with empty
    ones, has nothing to install, and ``dbt deps`` would only spend its
    start-up time. A file that cannot be read counts as declaring packages,
    so ``dbt deps`` reports the problem.
    """
    for name in ("packages.yml", "dependencies.yml"):
        path = project_dir / name
        if not path.exists():
            continue
        try:
            document = load_yaml(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            return True
        if document is None:
            continue
        if not isinstance(document, dict):
            return True
        if document.get("packages") or document.get("projects"):
            return True
    return False


def compile_dbt() -> int:
    """Compile dbt models in the orchestrator's container when a dbt project exists.

    Installs declared packages and compiles models. Intended as a service hook
    that runs once ``phlo services start`` has seen the services healthy.
    Nothing is restarted: the orchestrator reads the manifest when it next
    loads definitions, and ``phlo materialize`` reads it when it runs. Returns a process-style status code: 0 on success
    and also when no dbt project exists; failures surface via the return code
    and structured log events rather than exceptions.

    Example:
        >>> from phlo_dbt.hooks import compile_dbt
        >>> exit_code = compile_dbt()
        >>> if exit_code == 0:
        ...     print("dbt models compiled")
        ... else:
        ...     print("Warning: Compilation had issues")

    """
    settings = get_settings()
    activated_projects = settings.dbt_project_paths
    existing_projects = [
        project for project in activated_projects if (project / "dbt_project.yml").exists()
    ]
    for skipped_project in activated_projects:
        if skipped_project not in existing_projects:
            logger.warning(
                "dbt_hook_compile_skipped_project_missing",
                dbt_project_path=str(skipped_project),
            )
    if not existing_projects:
        logger.info(
            "dbt_hook_compile_skipped_project_missing",
            dbt_project_path=str(activated_projects[0]),
        )
        return 0

    project_name = get_project_name()
    container_name = _find_orchestrator_container(project_name)
    if container_name is None:
        logger.info("dbt_hook_compile_skipped_no_orchestrator_container")
        return 0
    logger.info(
        "dbt_hook_compile_container_resolved",
        project_name=project_name,
        container_name=container_name,
    )

    compiled_projects: list[Path] = []
    try:
        for local_project in existing_projects:
            # The profile is the container's: the orchestrator wrote it while
            # loading definitions, with the engine's service address.
            # Writing it here would give it the host's published port, which
            # the container cannot reach, and the changed profile would make
            # the next dbt run parse the whole project again.
            profiles_dir = settings.dbt_profiles_path_for(local_project)
            container_project = _container_path(local_project)
            container_profiles = _container_path(profiles_dir)

            logger.info(
                "dbt_hook_compile_started",
                dbt_project_path=str(local_project),
            )
            if declares_packages(local_project):
                deps_result = run_command(
                    _orchestrator_exec(
                        container_name,
                        f"cd {container_project} && dbt deps --profiles-dir {container_profiles}",
                    ),
                    timeout_seconds=60,
                    check=False,
                )
                if deps_result.returncode != 0:
                    logger.warning(
                        "dbt_hook_deps_failed",
                        project_name=project_name,
                        container_name=container_name,
                        dbt_project_path=str(local_project),
                        returncode=deps_result.returncode,
                        stderr=deps_result.stderr,
                    )

            compile_result = run_command(
                _orchestrator_exec(
                    container_name,
                    f"cd {container_project} && "
                    + shlex.join(
                        exec_command(
                            ["dbt", "compile", "--profiles-dir", str(container_profiles)],
                            project_dir=str(container_project),
                        )
                    ),
                ),
                timeout_seconds=120,
                check=False,
            )
            if compile_result.returncode == 0:
                compiled_projects.append(local_project)
                logger.info(
                    "dbt_hook_compile_succeeded",
                    project_name=project_name,
                    container_name=container_name,
                    dbt_project_path=str(local_project),
                )
            else:
                logger.warning(
                    "dbt_hook_compile_failed",
                    project_name=project_name,
                    container_name=container_name,
                    dbt_project_path=str(local_project),
                    returncode=compile_result.returncode,
                    stderr=compile_result.stderr,
                )

    except CommandError as exc:
        logger.exception(
            "dbt_hook_compile_command_error",
            project_name=project_name,
            container_name=container_name,
            error=str(exc),
        )
    except OSError as exc:
        logger.exception(
            "dbt_hook_compile_os_error",
            project_name=project_name,
            container_name=container_name,
            error=str(exc),
        )

    logger.info(
        "dbt_hook_compile_finished",
        project_name=project_name,
        container_name=container_name,
        compiled_count=len(compiled_projects),
    )
    return 0


def main() -> int:
    """Run the dbt hook CLI entrypoint, returning a process-style status code."""
    parser = argparse.ArgumentParser(description="Phlo dbt hooks")
    parser.add_argument("action", choices=["compile"])
    args = parser.parse_args()

    if args.action == "compile":
        return compile_dbt()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
