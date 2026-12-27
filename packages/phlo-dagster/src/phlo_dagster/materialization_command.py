"""Build container commands for Dagster asset materialization.

Forward host identity and project pretty-drain settings. Contract refresh
is left unset unless the caller explicitly enables or disables it.
"""

import getpass
import platform
from collections.abc import Mapping, Sequence

from phlo.cli.infrastructure.container_backend import ContainerBackend, container_host_identity
from phlo.cli.launcher_link import LAUNCHER_LINK_ENV
from phlo.config.env import load_project_env
from phlo.orchestrators.backfills import backfill_tags
from phlo.plugins.compose.secret_env import with_secret_env

# Who ran ``phlo materialize`` on the host, for the commit that publishes it.
# A host user name is self-declared, so it is kept apart from ``phlo/actor``,
# which only an authenticated API launch sets.
PHLO_LAUNCHED_BY_TAG = "phlo/launched_by"


def launched_by() -> str | None:
    """Name who runs this CLI: its configured principal, else the local user.

    A launcher the host CLI runs in the Dagster container is told the host's
    answer, since the container's own user is not the person.
    """
    from phlo.cli.authorization import CliPrincipalResolver

    from phlo_dagster.settings import get_process_settings

    if passed := get_process_settings().phlo_launched_by:
        return passed

    subject = CliPrincipalResolver.resolve().subject
    if subject and subject != "anonymous":
        return subject
    try:
        user = getpass.getuser()
    except (OSError, KeyError, ImportError):
        return None
    return f"local:{user}" if user else None


def _host_user() -> str | None:
    return launched_by()


def _default_run_target() -> tuple[str, str | None] | None:
    """Return the default environment's Nessie ref and code location, if configured."""
    from phlo.config.project import get_default_environment, get_environment_targets

    try:
        target = get_environment_targets()[get_default_environment()]
    except (OSError, ValueError, TypeError, KeyError):
        return None
    if not target.nessie_ref:
        return None
    return target.nessie_ref, target.dagster_location or None


def _partition_options(
    partition: str | None,
    partitions: Sequence[str],
    partition_is_default: bool,
    keep_going: bool,
    full_refresh: bool,
) -> list[str]:
    """What the entry point is told to build: several partitions, a default one, or all."""
    if len(partitions) > 1 and (partition or partition_is_default):
        raise ValueError("Pass either one partition or several partitions, not both")
    if full_refresh:
        if partition or partitions:
            raise ValueError("A full refresh takes no partition")
        return ["--full-refresh"]
    if partition and partition_is_default:
        return ["--default-partition", partition]
    if len(partitions) > 1:
        several = ["--partitions", ",".join(partitions)]
        return [*several, "--keep-going"] if keep_going else several
    return []


def _journal_env(project_env: Mapping[str, str], session: str | None) -> dict[str, str]:
    """What the run needs for its journal, which `phlo logs --run` and the live view read.

    The project can turn it off with PHLO_RUN_JOURNAL=false.
    """
    env = {"PHLO_RUN_JOURNAL": project_env.get("PHLO_RUN_JOURNAL") or "true"}
    if keep := project_env.get("PHLO_RUN_KEEP_DEBUG"):
        env["PHLO_RUN_KEEP_DEBUG"] = keep
    if session:
        env["PHLO_RUN_SESSION"] = session
    return env


def build_materialization_command(
    backend: ContainerBackend,
    container_name: str,
    selection: str,
    partition: str | None,
    *,
    refresh_contracts: bool | None = None,
    partition_is_default: bool = False,
    session: str | None = None,
    partitions: Sequence[str] = (),
    keep_going: bool = False,
    full_refresh: bool = False,
    linked: bool = False,
    tags: Mapping[str, str] | None = None,
) -> list[str]:
    """Build an exec command for a selected container without discovering services.

    ``partition_is_default`` marks a partition the CLI chose itself; it is
    passed on as a default that only partitioned selections use. ``session``
    names this command in the run journal so the caller can follow its events.
    ``partitions`` (two or more) runs one run per partition, in order, in one
    process; ``keep_going`` carries on after a failed partition. ``full_refresh``
    rebuilds whole tables, so it takes no partition. ``linked`` is for
    a command started with :func:`phlo.cli.launcher_link.linked_process`: the run
    is cancelled when this process goes away. ``tags`` go on every run; several
    ``partitions`` get those that say they belong together.
    """
    partition_options = _partition_options(
        partition, partitions, partition_is_default, keep_going, full_refresh
    )
    host_platform = platform.system()
    exec_env = {
        "PHLO_HOST_PLATFORM": host_platform,
        "PHLO_PROJECT_PATH": "/app",
    }
    if refresh_contracts is not None:
        exec_env["PHLO_AUTO_REFRESH_CONTRACTS"] = "1" if refresh_contracts else "0"
        exec_env["PHLO_CONTRACT_REFRESH_SELECTION"] = selection
    project_env = load_project_env()
    for pretty_var in ("PHLO_OBSERVE_PRETTY", "PHLO_OBSERVE_PRETTY_VERBOSE", "OBSERVE_DRAINS"):
        if project_env.get(pretty_var):
            exec_env[pretty_var] = project_env[pretty_var]
    # Record the ref the run writes and its code location, so phlo-api shows
    # the run in its environment like runs launched from Observatory.
    exec_env.update(_journal_env(project_env, session))
    if linked:
        exec_env[LAUNCHER_LINK_ENV] = "1"
    target = _default_run_target()
    default_partition = partition if partition and partition_is_default else None
    # The tagged entry point also records which process runs the run, so a run
    # whose process dies (with its container) is failed instead of left running.
    launcher = ["python", "-m", "phlo_dagster.tagged_materialize"]
    if target is not None and target[1]:
        launcher.extend(["--location", target[1]])
    launcher.extend(partition_options)
    if len(partitions) == 1 and not partition:
        partition = partitions[0]
    if target is not None:
        launcher.append(f"phlo/ref={target[0]}")
    if host_user := _host_user():
        launcher.append(f"{PHLO_LAUNCHED_BY_TAG}={host_user}")
    launcher += [
        f"{name}={value}" for name, value in {**backfill_tags(partitions), **(tags or {})}.items()
    ]
    launcher.append("--")
    command = [
        *launcher,
        "-m",
        "phlo_dagster.framework.definitions",
        "--select",
        selection,
    ]
    if partition and default_partition is None:
        command.extend(["--partition", partition])
    # The Dagster CLI needs the service's credentials, which docker exec does not
    # inherit from the container's entrypoint, so load them from its secret file.
    return backend.container_exec_cmd(
        container_name=container_name,
        user=":".join(map(str, container_host_identity(backend.name)))
        if host_platform == "Linux"
        else None,
        env=exec_env,
        workdir="/app",
        command=with_secret_env(command),
        interactive=linked,
    )
