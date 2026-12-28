"""Run ``dagster asset materialize`` as a run Observatory can attribute.

``phlo materialize`` executes the Dagster CLI inside the code-location
container. That CLI accepts no run tags and records no code location, so its
runs carried neither ``phlo/ref`` nor a location identity, and phlo-api, which
attributes runs to environments by both, could not show them. This entry point
adds the tags and records the workspace's code location as the run's origin,
the same origin the webserver gives runs it launches. It also tags the run with
the process executing it and, first, fails earlier runs on this host whose
process died (see ``phlo_dagster.run_worker_health``).

Dagster cancels a run by asking the launcher that started it to stop it, and
no launcher started these: a cancel (from Observatory, phlo-api or
``phlo monitor``) only marked the run cancelling while it ran on to the end.
So a watcher thread looks every second for this process's runs that are
being cancelled and interrupts the process, as a launcher would, and the run
ends cancelled.

``--default-partition KEY`` is the partition ``phlo materialize`` picks when the
user names none. It applies only when the selected assets are partitioned, so an
unpartitioned asset still runs (Dagster refuses ``--partition`` for those).

``--partitions K1,K2,...`` runs one run per partition, in the order given, in
this one process, so the definitions load once. It stops at the first failed
partition unless ``--keep-going`` is given, and prints one
``PARTITION_RESULT_PREFIX`` line per partition for ``phlo materialize`` to read.

``--full-refresh`` rebuilds the selected assets' whole tables in one run without
a partition, which Dagster's own command refuses for partitioned assets. An asset
that does not declare it can is refused before the run starts.

Usage: ``python -m phlo_dagster.tagged_materialize [--location NAME]
[--default-partition KEY] [--partitions K1,K2] [--keep-going] [--full-refresh]
KEY=VALUE [...] -- <args>``
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import sys
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import yaml
from phlo.yaml_reader import load_yaml

from phlo_dagster import startup_gc
from phlo_dagster.selection import selection_terms, unmatched_term

_USAGE = (
    "usage: tagged_materialize [--location NAME] [--default-partition KEY]"
    " [--partitions K1,K2] [--keep-going] [--full-refresh]"
    " KEY=VALUE [...] -- <materialize args>"
)
_OPTIONS = ("--location", "--default-partition", "--partitions")
_FLAGS = ("--keep-going", "--full-refresh")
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
    if len(options.keys() & {"--default-partition", "--partitions", "--full-refresh"}) > 1:
        raise SystemExit(_USAGE)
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
        document = load_yaml(workspace.read_text(encoding="utf-8")) or {}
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


def _checking_selection(asset_cli: Any, materialize: Any) -> Any:
    """``materialize``, once every ``--select`` term names an asset, without what is turned off."""

    def execute(**kwargs: Any) -> Any:
        import click
        from dagster import AssetSelection
        from phlo.orchestrators.asset_selection import SelectionError
        from phlo.orchestrators.turned_off import TURNED_OFF_TAG, leave_out, left_out_words

        origin = asset_cli.get_repository_python_origin_from_cli_opts(kwargs["python_pointer_opts"])
        graph = asset_cli.recon_repository_from_origin(origin).get_definition().asset_graph
        terms = selection_terms(kwargs["select"])
        unmatched = unmatched_term(terms, graph)
        if unmatched is not None:
            raise click.ClickException(f"{unmatched!r} selects no assets")
        keys = {
            key.to_user_string(): TURNED_OFF_TAG in graph.get(key).tags
            for key in AssetSelection.from_coercible(terms).resolve(graph)
        }
        off = {key for key, turned_off in keys.items() if turned_off}
        try:
            left, out = leave_out(kwargs["select"], sorted(keys), off)
        except SelectionError as refused:
            raise click.ClickException(str(refused)) from refused
        if out:
            click.echo(left_out_words(out), err=True)
            kwargs["select"] = ",".join(left)
        return materialize(**kwargs)

    return execute


def _selection_is_partitioned(asset_cli: Any, select: str, python_pointer_opts: Any) -> bool:
    """Return whether any asset ``select`` names is partitioned.

    The definitions module is already imported by then, so loading the
    repository again here is cheap.
    """
    from dagster import AssetSelection

    origin = asset_cli.get_repository_python_origin_from_cli_opts(python_pointer_opts)
    repo_def = asset_cli.recon_repository_from_origin(origin).get_definition()
    asset_keys = AssetSelection.from_coercible(selection_terms(select)).resolve(
        repo_def.asset_graph
    )
    job_def = repo_def.get_implicit_job_def_for_assets(asset_keys)
    if job_def is None:
        # Mixed partitioning: let Dagster report it with the partition applied.
        return True
    return any(job_def.asset_layer.get(key).partitions_def is not None for key in asset_keys)


def _rebuild(asset_cli: Any) -> Any:
    """Run the selected assets as one full refresh, naming them in the run's tags."""

    def execute(**kwargs: Any) -> None:
        import click
        from dagster import AssetSelection
        from phlo.capabilities.asset_roles import FULL_REFRESH_TAG, SUPPORTED
        from phlo.orchestrators.asset_selection import SelectionError, plan_full_refresh

        origin = asset_cli.get_repository_python_origin_from_cli_opts(kwargs["python_pointer_opts"])
        repository = asset_cli.recon_repository_from_origin(origin).get_definition()
        graph = repository.asset_graph
        keys = AssetSelection.from_coercible(selection_terms(kwargs["select"])).resolve(graph)
        # Written with dots, as phlo's own keys are.
        named = {".".join(key.path): key for key in keys}
        able = {
            name
            for name, key in named.items()
            if graph.get(key).tags.get(FULL_REFRESH_TAG) == SUPPORTED
        }
        try:
            tags = plan_full_refresh(sorted(named), able)
        except SelectionError as error:
            raise click.ClickException(str(error)) from error
        job = repository.get_implicit_job_def_for_assets(keys)
        if job is None:
            raise click.ClickException(
                "The selected assets have different partitionings; rebuild them one at a time."
            )
        result = asset_cli.execute_job(
            job=asset_cli.recon_job_from_origin(
                asset_cli.JobPythonOrigin(job.name, repository_origin=origin)
            ),
            asset_selection=list(keys),
            instance=kwargs["instance"],
            tags=tags,
            run_config=asset_cli.get_run_config_from_cli_opts(
                kwargs["config"], kwargs["config_json"]
            ),
        )
        if not result.success:
            raise click.ClickException("Materialization failed.")

    return execute


def _fail_orphaned_runs(fail: Any) -> None:
    """Fail earlier in-process runs on this host whose process died, before a new one."""
    from dagster import DagsterInstance

    try:
        with DagsterInstance.get() as instance:
            fail(instance)
    except Exception:
        return


CANCEL_POLL_SECONDS = 1.0
CANCEL_GRACE_SECONDS = 10.0
# phlo materialize reads this exit code as a cancelled run (as a shell does SIGINT).
CANCELLED_EXIT_CODE = 130


def watch_for_cancel(
    cancelling: Callable[[], Sequence[str]],
    interrupt: Callable[[], None],
    give_up: Callable[[Sequence[str]], None],
    *,
    stop: threading.Event,
    every: float = CANCEL_POLL_SECONDS,
    grace: float = CANCEL_GRACE_SECONDS,
) -> CancelWatcher:
    """Interrupt once a run of this process is being cancelled; look every ``every`` seconds.

    A step blocked in a call that does not return to Python (a sleep, a slow
    request) does not see the interrupt. If the run has not ended ``grace``
    seconds later, ``give_up`` records the runs cancelled and ends the
    process, as Dagster's multiprocess executor ends a step by ending its
    process. The ids of the runs it interrupted for are in the returned
    watcher's ``cancelled``.
    """

    def watch() -> None:
        while not stop.wait(every):
            try:
                found = list(cancelling())
            except Exception:
                # The run storage did not answer: look again next time.
                continue
            if found:
                thread.cancelled.extend(found)
                interrupt()
                if not stop.wait(grace):
                    give_up(found)
                return

    thread = CancelWatcher(target=watch, name="phlo-cancel-watch", daemon=True)
    thread.start()
    return thread


class CancelWatcher(threading.Thread):
    """The thread that watches for a cancel; ``cancelled`` holds the runs it interrupted for."""

    cancelled: list[str]

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.cancelled = []


def _cancelling(instance: Any, worker: str) -> Callable[[], Sequence[str]]:
    """The runs this process executes that are being cancelled."""
    from dagster import DagsterRunStatus, RunsFilter

    from phlo_dagster.run_worker_health import RUN_WORKER_TAG

    def check() -> Sequence[str]:
        return instance.get_run_ids(
            RunsFilter(tags={RUN_WORKER_TAG: worker}, statuses=[DagsterRunStatus.CANCELING])
        )

    return check


def _finish_cancelled(instance: Any, run_ids: Sequence[str]) -> None:
    """Record as cancelled the interrupted runs that the interrupt left cancelling."""
    from dagster import DagsterRunStatus

    for run_id in run_ids:
        run = instance.get_run_by_id(run_id)
        if run is not None and run.status == DagsterRunStatus.CANCELING:
            instance.report_run_canceled(run, message="Cancelled while running in this process.")


def cancel_with_launcher(instance: Any, worker: str, *, stop: threading.Event) -> threading.Event:
    """Cancel this process's runs when the command that started it goes away.

    Dagster takes an interrupt that nobody asked for as a failure, so a run is
    marked as being cancelled, and the watcher then interrupts it. Marked before
    it has started, the start would replace the mark: such a run gets it once it
    has. The returned event is set from then on, and no new run may start.
    """
    from phlo.cli.launcher_link import stop_with_launcher

    gone = threading.Event()

    def cancel() -> None:
        from dagster import DagsterRunStatus, RunsFilter

        from phlo_dagster.run_worker_health import RUN_WORKER_TAG

        started = RunsFilter(tags={RUN_WORKER_TAG: worker}, statuses=[DagsterRunStatus.STARTED])
        gone.set()
        while True:
            try:
                for run in instance.get_runs(started):
                    instance.report_run_canceling(run, message="phlo materialize was stopped.")
            except Exception as error:
                # The run storage did not answer: ask again next time.
                print(f"phlo: could not cancel the run yet ({_error_text(error)})", file=sys.stderr)
            if stop.wait(CANCEL_POLL_SECONDS):
                return

    stop_with_launcher(interrupt=cancel)
    return gone


def _refuse_when_stopped(gone: threading.Event) -> None:
    """End the command when the one that started it went away before a run began."""
    if gone.is_set():
        print("phlo: stopped before the run started.", file=sys.stderr)
        raise SystemExit(CANCELLED_EXIT_CODE)


def _end_cancelled(instance: Any) -> Callable[[Sequence[str]], None]:
    def end(run_ids: Sequence[str]) -> None:
        print(
            f"phlo: the run did not stop within {CANCEL_GRACE_SECONDS:.0f}s of its cancel;"
            " ending it.",
            file=sys.stderr,
        )
        try:
            _finish_cancelled(instance, run_ids)
        finally:
            _exit_now(CANCELLED_EXIT_CODE)

    return end


def _interrupt_self() -> None:
    # A real signal: it also wakes a step blocked in a sleep or a socket read.
    os.kill(os.getpid(), signal.SIGINT)


def _error_text(error: BaseException) -> str:
    message = getattr(error, "message", None) or str(error)
    return f"{type(error).__name__}: {message}" if message else type(error).__name__


def _each_partition(
    execute: Any,
    keys: Sequence[str],
    *,
    keep_going: bool,
    run_ids: list[str],
    cancelled: Callable[[], bool] = lambda: False,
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
            if cancelled() or (failed and not keep_going):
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


def _reading_selections(dagster_materialize: Any) -> Any:
    """Dagster's materialize, reading ``--select`` as phlo does everywhere else."""

    def execute(**kwargs: Any) -> Any:
        return dagster_materialize(
            **{**kwargs, "select": ",".join(selection_terms(kwargs["select"]))}
        )

    return execute


def main(argv: Sequence[str] | None = None) -> int:
    """Start the Dagster materialize command as a tagged run of the workspace location."""
    options, tags, rest = _split(sys.argv[1:] if argv is None else argv)
    _run_one_step_in_process(rest)
    location = options.get("--location")
    default_partition = options.get("--default-partition")
    partitions = [key for key in (options.get("--partitions") or "").split(",") if key]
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
    execute_materialize = _reading_selections(asset_cli.execute_materialize_command)
    create_run_for_job = DagsterInstance.create_run_for_job
    worker = cli_worker_id()
    extra = {RUN_WORKER_TAG: worker, **tags}
    _fail_orphaned_runs(fail_orphaned_cli_runs)
    stop_watching = threading.Event()
    watcher = None
    gone = threading.Event()
    try:
        instance = DagsterInstance.get()
        watcher = watch_for_cancel(
            _cancelling(instance, worker),
            _interrupt_self,
            _end_cancelled(instance),
            stop=stop_watching,
        )
        gone = cancel_with_launcher(instance, worker, stop=stop_watching)
    except Exception as error:
        # No run storage to watch: the run still runs, but say it cannot be cancelled.
        print(f"phlo: a cancel will not stop this run ({_error_text(error)})", file=sys.stderr)
    run_ids: list[str] = []

    def tagged_execute_job(*args: Any, tags: dict[str, str] | None = None, **kwargs: Any) -> Any:
        # The definitions are loaded: the run collects garbage as usual.
        startup_gc.resume()
        _refuse_when_stopped(gone)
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
    replacements: list[tuple[Any, str, Any]] = [
        (asset_cli, "execute_job", tagged_execute_job),
        (asset_cli, "execute_materialize_command", execute_materialize),
    ]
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
            cancelled=lambda: gone.is_set() or (watcher is not None and bool(watcher.cancelled)),
        )
        replacements.append((asset_cli, "execute_materialize_command", each))
    if "--full-refresh" in options:
        replacements.append((asset_cli, "execute_materialize_command", _rebuild(asset_cli)))
    # Outermost, so a selection is refused once however many partitions it has.
    materialize = {name: replacement for _, name, replacement in replacements}[
        "execute_materialize_command"
    ]
    replacements.append(
        (
            asset_cli,
            "execute_materialize_command",
            _checking_selection(asset_cli, materialize),
        )
    )
    for owner, name, replacement in replacements:
        setattr(owner, name, replacement)
    sys.argv = ["dagster", "asset", "materialize", *rest]
    try:
        result = dagster_main()
    finally:
        stop_watching.set()
        if watcher is not None and watcher.cancelled:
            _finish_cancelled(instance, watcher.cancelled)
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
        with contextlib.suppress(OSError, ValueError):
            stream.flush()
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
