"""Run ``dagster asset materialize`` as a run Observatory can attribute.

``phlo materialize`` executes the Dagster CLI inside the code-location
container. That CLI accepts no run tags and records no code location, so its
runs carried neither ``phlo/ref`` nor a location identity, and phlo-api, which
attributes runs to environments by both, could not show them. This entry point
adds the tags and records the workspace's code location as the run's origin,
the same origin the webserver gives runs it launches. It also tags the run with
the process executing it and, first, fails earlier runs on this host whose
process died (see ``phlo_dagster.run_worker_health``).

``--default-partition KEY`` is the partition ``phlo materialize`` picks when the
user names none. It applies only when the selected assets are partitioned, so an
unpartitioned asset still runs (Dagster refuses ``--partition`` for those).

``--partitions K1,K2,...`` runs one run per partition, in the order given, in
this one process, so the definitions load once. It stops at the first failed
partition unless ``--keep-going`` is given, and prints one
``PARTITION_RESULT_PREFIX`` line per partition for ``phlo materialize`` to read.

Usage: ``python -m phlo_dagster.tagged_materialize [--location NAME]
[--default-partition KEY] [--partitions K1,K2] [--keep-going] KEY=VALUE [...] -- <args>``
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

from phlo_dagster import startup_gc

_USAGE = (
    "usage: tagged_materialize [--location NAME] [--default-partition KEY]"
    " [--partitions K1,K2] [--keep-going] KEY=VALUE [...] -- <materialize args>"
)
_OPTIONS = ("--location", "--default-partition", "--partitions")
_FLAGS = ("--keep-going",)
PARTITION_RESULT_PREFIX = "phlo-partition-result "


def _split(argv: Sequence[str]) -> tuple[dict[str, str], dict[str, str], list[str]]:
    items = list(argv)
    if "--" not in items:
        raise SystemExit(_USAGE)
    index = items.index("--")
    head, rest = items[:index], items[index + 1 :]
    options: dict[str, str] = {}
    while head[:1] and head[0] in (*_OPTIONS, *_FLAGS):
        if head[0] in options:
            raise SystemExit(_USAGE)
        if head[0] in _FLAGS:
            options[head[0]] = "true"
            head = head[1:]
            continue
        if len(head) < 2 or not head[1] or head[1] in (*_OPTIONS, *_FLAGS):
            raise SystemExit(_USAGE)
        options[head[0]] = head[1]
        head = head[2:]
    tags: dict[str, str] = {}
    for item in head:
        key, sep, value = item.partition("=")
        if not sep or not key or not value:
            raise SystemExit(f"invalid run tag {item!r}; expected KEY=VALUE")
        tags[key] = value
    return options, tags, rest


def _workspace_server(location: str | None, workspace: Path) -> dict[str, Any]:
    """Return the workspace's gRPC server entry for ``location``."""
    try:
        document = yaml.safe_load(workspace.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise SystemExit(f"cannot read the Dagster workspace {workspace}: {exc}") from exc
    servers = [
        entry["grpc_server"]
        for entry in document.get("load_from") or []
        if isinstance(entry, dict) and isinstance(entry.get("grpc_server"), dict)
    ]
    matches = [
        server for server in servers if location is None or server.get("location_name") == location
    ]
    if len(matches) != 1 or not matches[0].get("location_name"):
        wanted = f"code location {location!r}" if location else "a single code location"
        raise SystemExit(f"the Dagster workspace {workspace} does not name {wanted}")
    return matches[0]


def _remote_origin(server: dict[str, Any], job_name: str) -> Any:
    from dagster._core.definitions.repository_definition.valid_definitions import (
        SINGLETON_REPOSITORY_NAME,
    )
    from dagster._core.remote_origin import (
        GrpcServerCodeLocationOrigin,
        RemoteJobOrigin,
        RemoteRepositoryOrigin,
    )

    code_location = GrpcServerCodeLocationOrigin(
        host=server.get("host", "localhost"),
        port=server.get("port"),
        socket=server.get("socket"),
        location_name=server["location_name"],
    )
    return RemoteJobOrigin(
        repository_origin=RemoteRepositoryOrigin(
            code_location_origin=code_location,
            repository_name=SINGLETON_REPOSITORY_NAME,
        ),
        job_name=job_name,
    )


def _selection_is_partitioned(asset_cli: Any, select: str, python_pointer_opts: Any) -> bool:
    """Return whether any asset ``select`` names is partitioned.

    The definitions module is already imported by then, so loading the
    repository again here is cheap.
    """
    from dagster import AssetSelection

    origin = asset_cli.get_repository_python_origin_from_cli_opts(python_pointer_opts)
    repo_def = asset_cli.recon_repository_from_origin(origin).get_definition()
    asset_keys = AssetSelection.from_coercible(select.split(",")).resolve(repo_def.asset_graph)
    job_def = repo_def.get_implicit_job_def_for_assets(asset_keys)
    if job_def is None:
        # Mixed partitioning: let Dagster report it with the partition applied.
        return True
    return any(job_def.asset_layer.get(key).partitions_def is not None for key in asset_keys)


def _fail_orphaned_runs(fail: Any) -> None:
    """Fail earlier in-process runs on this host whose process died, before a new one."""
    from dagster import DagsterInstance

    try:
        with DagsterInstance.get() as instance:
            fail(instance)
    except Exception:
        return


def _error_text(error: BaseException) -> str:
    message = getattr(error, "message", None) or str(error)
    return f"{type(error).__name__}: {message}" if message else type(error).__name__


def _each_partition(
    execute: Any, keys: Sequence[str], *, keep_going: bool, run_ids: list[str]
) -> Any:
    """Run ``execute`` (Dagster's materialize) once per partition key, in order."""

    def materialize_each(**kwargs: Any) -> None:
        import click

        failed: list[str] = []
        for key in keys:
            started = len(run_ids)
            outcome: dict[str, Any] = {"partition": key, "status": "success"}
            try:
                execute(**{**kwargs, "partition": key, "partition_range": None})
            except Exception as error:
                outcome.update(status="failure", error=_error_text(error))
                failed.append(key)
            if len(run_ids) > started:
                outcome["run_id"] = run_ids[-1]
            print(PARTITION_RESULT_PREFIX + json.dumps(outcome), flush=True)
            if failed and not keep_going:
                break
        if failed:
            raise click.ClickException(f"Materialization failed for {', '.join(failed)}.")

    return materialize_each


# Selection syntax that can name more than one asset.
_MANY_ASSETS = frozenset(",*+:= ")


def _single_asset(rest: Sequence[str]) -> bool:
    """Whether the materialize arguments select exactly one asset by name."""
    items = list(rest)
    for index, item in enumerate(items):
        value = None
        if item == "--select" and index + 1 < len(items):
            value = items[index + 1]
        elif item.startswith("--select="):
            value = item.partition("=")[2]
        if value is not None:
            return bool(value) and not _MANY_ASSETS.intersection(value)
    return False


def _run_one_step_in_process(rest: Sequence[str]) -> None:
    """Run a one-asset materialization in this process unless the user chose an executor.

    One asset is one step, so the multiprocess executor gains nothing from a
    worker process and costs one: the worker starts Python and loads every
    definition again, seconds before the asset's own work begins.
    """
    if not _single_asset(rest):
        return
    from phlo_dagster.settings import DagsterSettings

    chosen = DagsterSettings()
    if not (chosen.phlo_force_in_process_executor or chosen.phlo_force_multiprocess_executor):
        os.environ["PHLO_FORCE_IN_PROCESS_EXECUTOR"] = "true"


def main(argv: Sequence[str] | None = None) -> int:
    """Start the Dagster materialize command as a tagged run of the workspace location."""
    options, tags, rest = _split(sys.argv[1:] if argv is None else argv)
    _run_one_step_in_process(rest)
    location = options.get("--location")
    default_partition = options.get("--default-partition")
    partitions = [key for key in (options.get("--partitions") or "").split(",") if key]
    if partitions and default_partition is not None:
        raise SystemExit(_USAGE)
    server = None
    if location is not None or tags:
        workspace = Path(os.environ.get("DAGSTER_HOME", "/opt/dagster")) / "workspace.yaml"
        server = _workspace_server(location, workspace)

    import dagster._cli.asset as asset_cli
    from dagster import DagsterInstance
    from dagster._cli import main as dagster_main

    from phlo_dagster.run_worker_health import (
        RUN_WORKER_TAG,
        cli_worker_id,
        fail_orphaned_cli_runs,
    )

    execute_job = asset_cli.execute_job
    execute_materialize = asset_cli.execute_materialize_command
    create_run_for_job = DagsterInstance.create_run_for_job
    extra = {RUN_WORKER_TAG: cli_worker_id(), **tags}
    _fail_orphaned_runs(fail_orphaned_cli_runs)
    run_ids: list[str] = []

    def tagged_execute_job(*args: Any, tags: dict[str, str] | None = None, **kwargs: Any) -> Any:
        # The definitions are loaded: the run collects garbage as usual.
        startup_gc.resume()
        # Tags the CLI computed itself, such as the partition, win.
        result = execute_job(*args, tags={**extra, **(tags or {})}, **kwargs)
        if getattr(result, "run_id", None):
            run_ids.append(str(result.run_id))
        return result

    def defaulted_materialize(**kwargs: Any) -> Any:
        if (
            kwargs.get("partition") is None
            and kwargs.get("partition_range") is None
            and _selection_is_partitioned(
                asset_cli, kwargs["select"], kwargs["python_pointer_opts"]
            )
        ):
            kwargs["partition"] = default_partition
        return execute_materialize(**kwargs)

    # The Dagster CLI calls these by name, so replace them where they are looked up.
    replacements: list[tuple[Any, str, Any]] = [(asset_cli, "execute_job", tagged_execute_job)]
    if server is not None:
        located = server

        def located_create_run(self: Any, job_def: Any, *args: Any, **kwargs: Any) -> Any:
            if kwargs.get("remote_job_origin") is None:
                kwargs["remote_job_origin"] = _remote_origin(located, job_def.name)
            return create_run_for_job(self, job_def, *args, **kwargs)

        replacements.append((DagsterInstance, "create_run_for_job", located_create_run))
    if default_partition is not None:
        replacements.append((asset_cli, "execute_materialize_command", defaulted_materialize))
    if partitions:
        each = _each_partition(
            execute_materialize,
            partitions,
            keep_going="--keep-going" in options,
            run_ids=run_ids,
        )
        replacements.append((asset_cli, "execute_materialize_command", each))
    for owner, name, replacement in replacements:
        setattr(owner, name, replacement)
    sys.argv = ["dagster", "asset", "materialize", *rest]
    result = dagster_main()
    return int(result or 0)


def _exit_now(code: int) -> None:
    """Exit after the exit handlers, skipping the interpreter's teardown.

    Tearing down an interpreter that loaded Dagster, dlt and every definition
    takes over a second and does nothing the run needs: the exit handlers
    (which flush logs and telemetry) and the output streams are run and
    flushed first.
    """
    import atexit

    atexit._run_exitfuncs()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (OSError, ValueError):
            pass
    os._exit(code)


def _exit_code(code: object) -> int:
    if code is None:
        return 0
    if isinstance(code, int):
        return code
    print(code, file=sys.stderr)
    return 1


if __name__ == "__main__":
    startup_gc.pause()
    try:
        returned = main()
    except SystemExit as exit_:
        returned = _exit_code(exit_.code)
    _exit_now(returned)
