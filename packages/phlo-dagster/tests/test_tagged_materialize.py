"""`phlo run` runs carry the ref they write, so Observatory can show them."""

from __future__ import annotations

import gc
import sys
import time
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
from phlo.plugins.compose.secret_env import with_secret_env

from phlo_dagster import materialization_command, tagged_materialize

if TYPE_CHECKING:
    from pathlib import Path


class _Backend:
    name = "docker"

    def container_exec_cmd(self, *, container_name, user, env, workdir, command, interactive=False):
        # The command loads the service's credentials from its secret file first.
        wrapper = with_secret_env([])
        assert command[: len(wrapper)] == wrapper
        return ["docker", "exec", container_name, *command[len(wrapper) :]]


def test_command_tags_runs_with_the_default_environment_ref(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify the run is started through the tagging entry point with the ref."""
    monkeypatch.setattr(materialization_command, "_default_run_target", lambda: ("main", "defs"))
    monkeypatch.setattr(materialization_command, "load_project_env", dict)
    argv = materialization_command.build_materialization_command(
        _Backend(), "dagster", "orders", "2026-02-03"
    )
    assert argv[3:11] == [
        "python",
        "-m",
        "phlo_dagster.tagged_materialize",
        "--location",
        "defs",
        "phlo/ref=main",
        "--",
        "-m",
    ]
    assert argv[-4:] == ["--select", "orders", "--partition", "2026-02-03"]


def test_command_tags_the_host_user_who_launched_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify the host user is recorded, so the commit that publishes the run names them."""
    monkeypatch.setattr(materialization_command, "_default_run_target", lambda: None)
    monkeypatch.setattr(materialization_command, "load_project_env", dict)
    monkeypatch.setattr(materialization_command, "_host_user", lambda: "local:ana")
    argv = materialization_command.build_materialization_command(
        _Backend(), "dagster", "orders", None
    )
    assert argv[3:8] == [
        "python",
        "-m",
        "phlo_dagster.tagged_materialize",
        "phlo/launched_by=local:ana",
        "--",
    ]


def test_command_passes_a_chosen_partition_as_a_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify a CLI-chosen partition reaches Dagster only as a default."""
    monkeypatch.setattr(materialization_command, "_default_run_target", lambda: None)
    monkeypatch.setattr(materialization_command, "load_project_env", dict)
    argv = materialization_command.build_materialization_command(
        _Backend(), "dagster", "orders", "2026-02-03", partition_is_default=True
    )
    assert argv[3:9] == [
        "python",
        "-m",
        "phlo_dagster.tagged_materialize",
        "--default-partition",
        "2026-02-03",
        "--",
    ]
    assert "--partition" not in argv


def test_command_without_environments_still_tags_the_run_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify a project without environments runs untagged apart from its worker."""
    monkeypatch.setattr(materialization_command, "_default_run_target", lambda: None)
    monkeypatch.setattr(materialization_command, "load_project_env", dict)
    argv = materialization_command.build_materialization_command(
        _Backend(), "dagster", "orders", None
    )
    assert argv[3:7] == ["python", "-m", "phlo_dagster.tagged_materialize", "--"]


def _workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "workspace.yaml").write_text(
        "load_from:\n  - grpc_server:\n      host: code\n      port: 4000\n"
        "      location_name: defs\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("DAGSTER_HOME", str(tmp_path))


def test_entry_point_records_tags_and_the_code_location(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify the run gets the tags, the CLI's own tags win, and the run has a location."""
    import dagster as dg
    import dagster._cli as dagster_cli
    import dagster._cli.asset as asset_cli

    _workspace(tmp_path, monkeypatch)
    seen: dict = {}

    @dg.asset
    def orders() -> None:
        return None

    job = dg.define_asset_job("__ASSET_JOB", selection=[orders])
    job_def = dg.Definitions(assets=[orders], jobs=[job]).resolve_job_def("__ASSET_JOB")

    def fake_execute_job(*_args, tags=None, **_kwargs):
        seen["tags"] = tags
        with dg.DagsterInstance.ephemeral() as instance:
            run = instance.create_run_for_job(job_def, tags=tags)
            seen["origin"] = run.remote_job_origin
        return SimpleNamespace(success=True)

    def fake_main():
        seen["argv"] = list(tagged_materialize.sys.argv)
        asset_cli.execute_job(None, tags={"dagster/partition": "2026-02-03", "phlo/ref": "cli"})
        seen["collecting"] = gc.isenabled()
        return 0

    monkeypatch.setattr(asset_cli, "execute_job", fake_execute_job)
    monkeypatch.setattr(dagster_cli, "main", fake_main)
    monkeypatch.setattr(
        dg.DagsterInstance, "create_run_for_job", dg.DagsterInstance.create_run_for_job
    )
    monkeypatch.setattr(tagged_materialize.sys, "argv", list(tagged_materialize.sys.argv))
    argv = ["--location", "defs", "phlo/ref=main", "extra=1", "--", "--select", "orders"]
    tagged_materialize.startup_gc.pause()
    assert tagged_materialize.main(argv) == 0
    # Executing the run resumes garbage collection paused for the startup.
    assert seen["collecting"]
    gc.unfreeze()
    assert seen["argv"] == ["dagster", "asset", "materialize", "--select", "orders"]
    assert seen["tags"].pop("phlo/run_worker").startswith("cli:")
    assert seen["tags"] == {"phlo/ref": "cli", "extra": "1", "dagster/partition": "2026-02-03"}
    assert seen["origin"].location_name == "defs"
    assert seen["origin"].repository_origin.repository_name == "__repository__"
    assert seen["origin"].job_name == "__ASSET_JOB"


def test_entry_point_refuses_an_unknown_code_location(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify a location the workspace does not serve fails before Dagster starts."""
    _workspace(tmp_path, monkeypatch)
    with pytest.raises(SystemExit, match="does not name code location 'other'"):
        tagged_materialize.main(["--location", "other", "phlo/ref=main", "--"])


@pytest.mark.parametrize(
    "argv",
    [
        ["phlo/ref=main"],
        ["bad", "--"],
        ["=x", "--"],
        ["--location", "--"],
        ["--default-partition", "--"],
        ["--full-refresh", "--default-partition", "2026-02-03", "--"],
        ["--location", "a", "--location", "b", "--"],
    ],
)
def test_entry_point_rejects_malformed_arguments(argv: list[str]) -> None:
    """Verify missing separators and malformed tags fail before Dagster starts."""
    with pytest.raises(SystemExit):
        tagged_materialize.main(argv)


def _definitions_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    (tmp_path / "phlo_partition_defs.py").write_text(
        "import dagster as dg\n"
        "daily = dg.DailyPartitionsDefinition(start_date='2026-01-01')\n"
        "@dg.asset(partitions_def=daily)\n"
        "def daily_orders() -> None:\n"
        "    return None\n"
        "@dg.asset\n"
        "def kafka_orders() -> None:\n"
        "    return None\n"
        "defs = dg.Definitions(assets=[daily_orders, kafka_orders])\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    return "phlo_partition_defs"


@pytest.mark.parametrize(
    ("selected", "expected"), [("daily_orders", "2026-02-03"), ("kafka_orders", None)]
)
def test_entry_point_applies_the_default_partition_only_to_partitioned_assets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, selected: str, expected: str | None
) -> None:
    """Verify Dagster gets the default for a partitioned asset and none for an unpartitioned one."""
    import dagster._cli as dagster_cli
    import dagster._cli.asset as asset_cli

    module = _definitions_module(tmp_path, monkeypatch)
    seen: dict = {}

    def fake_execute_materialize(**kwargs):
        seen["partition"] = kwargs["partition"]

    def fake_main():
        asset_cli.execute_materialize_command(
            instance=None,
            select=selected,
            partition=None,
            partition_range=None,
            config=(),
            config_json=None,
            python_pointer_opts=asset_cli.PythonPointerOpts(
                module_name=module, working_directory=str(tmp_path)
            ),
        )
        return 0

    monkeypatch.setattr(asset_cli, "execute_materialize_command", fake_execute_materialize)
    monkeypatch.setattr(dagster_cli, "main", fake_main)
    monkeypatch.setattr(tagged_materialize.sys, "argv", list(tagged_materialize.sys.argv))

    assert tagged_materialize.main(["--default-partition", "2026-02-03", "--"]) == 0
    assert seen == {"partition": expected}


def _ordered_defs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failing: str) -> Path:
    built = tmp_path / "built.txt"
    (tmp_path / "phlo_ordered_defs.py").write_text(
        "import dagster as dg\n"
        "from pathlib import Path\n"
        "daily = dg.DailyPartitionsDefinition(start_date='2026-01-01')\n"
        "@dg.asset(partitions_def=daily)\n"
        "def daily_orders(context) -> None:\n"
        f"    with Path({str(built)!r}).open('a') as out:\n"
        "        out.write(context.partition_key + '\\n')\n"
        f"    if context.partition_key == {failing!r}:\n"
        "        raise ValueError('bad rows')\n"
        "defs = dg.Definitions(assets=[daily_orders])\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "phlo_ordered_defs", raising=False)
    monkeypatch.setenv("DAGSTER_HOME", str(tmp_path))
    monkeypatch.setattr(tagged_materialize.sys, "argv", list(tagged_materialize.sys.argv))
    import dagster._cli.asset as asset_cli

    # The entry point replaces these for the life of its process; undo that after the test.
    for name in ("execute_job", "execute_materialize_command"):
        monkeypatch.setattr(asset_cli, name, getattr(asset_cli, name))
    return built


def _outcomes(output: str) -> list[dict]:
    import json

    prefix = tagged_materialize.PARTITION_RESULT_PREFIX
    return [
        json.loads(line[len(prefix) :]) for line in output.splitlines() if line.startswith(prefix)
    ]


_DAGSTER_CLI_SUPERSEDED = "ignore::dagster_shared.utils.warnings.SupersessionWarning"


@pytest.mark.parametrize(
    ("keep_going", "built_keys", "statuses"),
    [
        (False, ["2026-02-03", "2026-02-01"], ["success", "failure"]),
        (True, ["2026-02-03", "2026-02-01", "2026-02-02"], ["success", "failure", "success"]),
    ],
)
def test_entry_point_builds_several_partitions_in_order_in_one_process(
    capsys: pytest.CaptureFixture[str],
    keep_going: bool,
    built_keys: list[str],
    statuses: list[str],
) -> None:
    """Verify the order given is kept and a failure stops the rest unless told otherwise."""
    import click

    built: list[str] = []
    run_ids: list[str] = []

    def fake_execute(**kwargs: Any) -> None:
        key = kwargs["partition"]
        assert kwargs["partition_range"] is None
        built.append(key)
        run_ids.append(f"run-{key}")
        if key == "2026-02-01":
            raise click.ClickException("Materialization failed.")

    runner = tagged_materialize._each_partition(
        fake_execute,
        ["2026-02-03", "2026-02-01", "2026-02-02"],
        keep_going=keep_going,
        run_ids=run_ids,
    )

    with pytest.raises(click.ClickException, match="2026-02-01"):
        runner(select="daily_orders")

    assert built == built_keys
    outcomes = _outcomes(capsys.readouterr().out)
    assert [item["status"] for item in outcomes] == statuses
    assert [item["partition"] for item in outcomes] == built_keys
    assert [item["run_id"] for item in outcomes] == [f"run-{key}" for key in built_keys]
    assert "Materialization failed" in outcomes[1]["error"]


@pytest.mark.filterwarnings(_DAGSTER_CLI_SUPERSEDED)
def test_entry_point_succeeds_when_every_partition_builds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    built = _ordered_defs(tmp_path, monkeypatch, failing="never")
    argv = [
        "--partitions",
        "2026-02-02,2026-02-03",
        "--",
        "-m",
        "phlo_ordered_defs",
        "-d",
        str(tmp_path),
    ]
    argv += ["--select", "daily_orders"]

    with pytest.raises(SystemExit) as exit_info:
        tagged_materialize.main(argv)

    assert exit_info.value.code in (0, None)
    assert built.read_text().split() == ["2026-02-02", "2026-02-03"]
    assert [item["status"] for item in _outcomes(capsys.readouterr().out)] == ["success"] * 2


@pytest.mark.filterwarnings(_DAGSTER_CLI_SUPERSEDED)
@pytest.mark.parametrize("selection", ["group:typo", "daily_orders,group:typo"])
@pytest.mark.parametrize(
    "options",
    [["--default-partition", "2026-02-03"], ["--partitions", "2026-02-02,2026-02-03"], []],
)
def test_entry_point_refuses_a_term_that_selects_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    options: list[str],
    selection: str,
) -> None:
    """Verify a mistyped group builds nothing, where Dagster alone builds every asset."""
    built = _ordered_defs(tmp_path, monkeypatch, failing="never")
    argv = [*options, "--", "-m", "phlo_ordered_defs", "-d", str(tmp_path), "--select", selection]

    with pytest.raises(SystemExit) as exit_info:
        tagged_materialize.main(argv)

    assert exit_info.value.code not in (0, None)
    captured = capsys.readouterr()
    assert "'group:typo' selects no assets" in captured.err
    assert not _outcomes(captured.out)
    assert not built.exists()


@pytest.mark.parametrize(
    ("rest", "single"),
    [
        (["-m", "defs", "--select", "dlt_events"], True),
        (["-m", "defs", "--select=group/dlt_events"], True),
        (["-m", "defs", "--select", "a,b"], False),
        (["-m", "defs", "--select", "tag:bronze"], False),
        (["-m", "defs", "--select", "dlt_events+"], False),
        (["-m", "defs", "--select", "*"], False),
        (["-m", "defs"], False),
    ],
)
def test_one_named_asset_runs_in_process(
    monkeypatch: pytest.MonkeyPatch, rest: list[str], single: bool
) -> None:
    """One asset is one step: no worker process that loads every definition again."""
    for name in ("PHLO_FORCE_IN_PROCESS_EXECUTOR", "PHLO_FORCE_MULTIPROCESS_EXECUTOR"):
        # Set first so the variable the function writes is restored afterwards.
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)

    tagged_materialize._run_one_step_in_process(rest)

    import os

    assert (os.environ.get("PHLO_FORCE_IN_PROCESS_EXECUTOR") == "true") is single


def test_a_chosen_executor_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHLO_FORCE_IN_PROCESS_EXECUTOR", "")
    monkeypatch.delenv("PHLO_FORCE_IN_PROCESS_EXECUTOR")
    monkeypatch.setenv("PHLO_FORCE_MULTIPROCESS_EXECUTOR", "true")

    tagged_materialize._run_one_step_in_process(["--select", "dlt_events"])

    import os

    assert "PHLO_FORCE_IN_PROCESS_EXECUTOR" not in os.environ


@pytest.mark.parametrize(("code", "expected"), [(None, 0), (0, 0), (3, 3), ("boom", 1)])
def test_exit_codes_survive_the_fast_exit(code: object, expected: int) -> None:
    assert tagged_materialize._exit_code(code) == expected


def test_split_property_roundtrip_and_mutual_exclusion() -> None:
    from hypothesis import given
    from hypothesis import strategies as st

    ident = st.text(
        alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_/",
        min_size=1,
        max_size=16,
    )
    mode = st.sampled_from(
        [
            [],
            ["--default-partition", "2026-02-03"],
            ["--partitions", "2026-02-01,2026-02-02"],
            ["--partitions", "2026-02-01", "--keep-going"],
            ["--full-refresh"],
        ]
    )

    @given(
        location=st.one_of(st.none(), ident),
        mode_args=mode,
        tags=st.dictionaries(ident, ident, max_size=4),
        rest=st.lists(ident, max_size=5),
    )
    def check(
        location: str | None,
        mode_args: list[str],
        tags: dict[str, str],
        rest: list[str],
    ) -> None:
        argv: list[str] = []
        if location is not None:
            argv.extend(["--location", location])
        argv.extend(mode_args)
        argv.extend(f"{k}={v}" for k, v in tags.items())
        argv.append("--")
        argv.extend(rest)

        options, parsed_tags, parsed_rest = tagged_materialize._split(argv)
        assert parsed_tags == tags
        assert parsed_rest == rest
        if location is not None:
            assert options["--location"] == location
        else:
            assert "--location" not in options

    check()


def test_a_cancelled_run_is_interrupted_then_ended_if_it_does_not_stop() -> None:
    """Verify the watcher interrupts once a run is cancelling, and gives up after the grace."""
    import threading

    looks: list[int] = []
    interrupted = threading.Event()
    ended: list[list[str]] = []
    stop = threading.Event()

    def cancelling() -> list[str]:
        looks.append(1)
        return ["run-1"] if len(looks) >= 2 else []

    watcher = tagged_materialize.watch_for_cancel(
        cancelling,
        interrupted.set,
        lambda ids: ended.append(list(ids)),
        stop=stop,
        every=0.01,
        grace=0.05,
    )
    watcher.join(timeout=5)

    assert interrupted.is_set()
    assert watcher.cancelled == ["run-1"]
    assert ended == [["run-1"]]


def test_a_run_that_stops_within_the_grace_is_not_ended() -> None:
    """Verify a run that ends after the interrupt is left to record its own end."""
    import threading

    stop = threading.Event()
    ended: list[list[str]] = []
    watcher = tagged_materialize.watch_for_cancel(
        lambda: ["run-1"],
        stop.set,  # the interrupt ends the run at once
        lambda ids: ended.append(list(ids)),
        stop=stop,
        every=0.01,
        grace=5,
    )
    watcher.join(timeout=5)

    assert ended == [] and watcher.cancelled == ["run-1"]


def test_this_process_s_cancelling_runs_are_found_and_recorded_cancelled() -> None:
    """Verify only this worker's cancelling runs are found, and are recorded cancelled."""
    import dagster as dg
    from dagster import DagsterRunStatus

    @dg.asset
    def orders() -> None:
        return None

    job_def = dg.Definitions(assets=[orders]).resolve_implicit_global_asset_job_def()
    with dg.DagsterInstance.ephemeral() as instance:
        mine = instance.create_run_for_job(job_def, tags={"phlo/run_worker": "cli:me"})
        other = instance.create_run_for_job(job_def, tags={"phlo/run_worker": "cli:other"})
        for run in (mine, other):
            instance.report_run_canceling(run)

        found = tagged_materialize._cancelling(instance, "cli:me")()
        tagged_materialize._finish_cancelled(instance, found)

        assert list(found) == [mine.run_id]
        assert instance.get_run_by_id(mine.run_id).status == DagsterRunStatus.CANCELED
        assert instance.get_run_by_id(other.run_id).status == DagsterRunStatus.CANCELING


@pytest.mark.filterwarnings(_DAGSTER_CLI_SUPERSEDED)
def test_entry_point_rebuilds_partitioned_assets_whole_and_refuses_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Dagster's own command refuses a partitioned asset without a partition."""
    built = _ordered_defs(tmp_path, monkeypatch, failing="never")
    module = tmp_path / "phlo_ordered_defs.py"
    module.write_text(
        module.read_text(encoding="utf-8")
        .replace(
            "partitions_def=daily", "partitions_def=daily, tags={'phlo/full_refresh': 'supported'}"
        )
        .replace("context.partition_key +", "context.run.tags['phlo/full_refresh_asset'] +")
        .replace("    if context.partition_key == 'never'", "    if context.has_partition_key")
        .replace("defs = ", "@dg.asset\ndef load() -> None: ...\ndefs = ")
        .replace("assets=[daily_orders]", "assets=[daily_orders, load]"),
        encoding="utf-8",
    )

    def run(selection: str) -> object:
        argv = ["--full-refresh", "--", "-m", "phlo_ordered_defs", "-d", str(tmp_path)]
        with pytest.raises(SystemExit) as exit_info:
            tagged_materialize.main([*argv, "--select", selection])
        return exit_info.value.code

    assert run("daily_orders,load") == 1
    assert "No full refresh of load" in capsys.readouterr().err
    assert not built.exists()
    assert run("daily_orders") in (0, None)
    assert built.read_text().split() == ["daily_orders"]


def test_a_stopped_command_cancels_its_run_once_that_has_started(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify a run is marked after its start, which would replace an earlier mark."""
    import threading

    import dagster as dg
    from dagster import DagsterRunStatus

    @dg.asset
    def orders() -> None:
        return None

    stopped: list[Any] = []
    monkeypatch.setattr(
        "phlo.cli.launcher_link.stop_with_launcher", lambda *, interrupt: stopped.append(interrupt)
    )
    monkeypatch.setattr(tagged_materialize, "CANCEL_POLL_SECONDS", 0.01)
    stop = threading.Event()
    job_def = dg.Definitions(assets=[orders]).resolve_implicit_global_asset_job_def()
    # In files as a project's is: threads that share one in memory lock each other out.
    with dg.instance_for_test() as instance:
        run = instance.create_run_for_job(job_def, tags={"phlo/run_worker": "cli:me"})
        gone = tagged_materialize.cancel_with_launcher(instance, "cli:me", stop=stop)
        assert not gone.is_set()
        command_ended = threading.Thread(target=stopped[0], daemon=True)
        command_ended.start()
        try:
            assert gone.wait(5)

            def status() -> DagsterRunStatus:
                found = instance.get_run_by_id(run.run_id)
                assert found is not None
                return found.status

            time.sleep(0.05)  # reason: time for a cancel that comes too early to show
            assert status() == DagsterRunStatus.NOT_STARTED
            instance.report_dagster_event(
                dg.DagsterEvent(
                    event_type_value=dg.DagsterEventType.PIPELINE_START.value, job_name=run.job_name
                ),
                run.run_id,
            )
            until = time.monotonic() + 5
            while status() != DagsterRunStatus.CANCELING and time.monotonic() < until:
                time.sleep(0.01)  # reason: polls the instance, as the command does
        finally:
            # Left running, it prints into the tests after this one.
            stop.set()
            command_ended.join(5)
        assert status() == DagsterRunStatus.CANCELING


@pytest.mark.filterwarnings(_DAGSTER_CLI_SUPERSEDED)
def test_entry_point_leaves_out_what_is_turned_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    built = _ordered_defs(tmp_path, monkeypatch, failing="never")
    module = tmp_path / "phlo_ordered_defs.py"
    module.write_text(
        module.read_text().replace(
            "defs = dg.Definitions(assets=[daily_orders])",
            "@dg.asset(partitions_def=daily, deps=[daily_orders], tags={'phlo/turned_off': 'true'})\n"
            "def daily_sales() -> None:\n"
            f"    Path({str(built)!r}).write_text('wrong')\n"
            "defs = dg.Definitions(assets=[daily_orders, daily_sales])",
        )
    )
    argv = ["--partitions", "2026-02-02", "--", "-m", "phlo_ordered_defs", "-d", str(tmp_path)]
    with pytest.raises(SystemExit) as exit_info:
        tagged_materialize.main([*argv, "--select", "daily_orders+"])
    assert exit_info.value.code in (0, None)
    assert "Left out, because turned off: daily_sales" in capsys.readouterr().err
    assert built.read_text().split() == ["2026-02-02"]


@pytest.mark.filterwarnings(_DAGSTER_CLI_SUPERSEDED)
def test_entry_point_refuses_the_name_of_what_is_turned_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    built = _ordered_defs(tmp_path, monkeypatch, failing="never")
    module = tmp_path / "phlo_ordered_defs.py"
    tagged = "@dg.asset(partitions_def=daily, tags={'phlo/turned_off': 'true'})"
    module.write_text(module.read_text().replace("@dg.asset(partitions_def=daily)", tagged))
    argv = ["--partitions", "2026-02-02", "--", "-m", "phlo_ordered_defs", "-d", str(tmp_path)]
    with pytest.raises(SystemExit) as exit_info:
        tagged_materialize.main([*argv, "--select", "daily_orders"])
    assert exit_info.value.code not in (0, None)
    assert "phlo assets on daily_orders" in capsys.readouterr().err
    assert not built.exists()
