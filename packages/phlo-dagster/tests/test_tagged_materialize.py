"""`phlo materialize` runs carry the ref they write, so Observatory can show them."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from phlo.plugins.compose.secret_env import with_secret_env

from phlo_dagster import materialization_command, tagged_materialize


class _Backend:
    name = "docker"

    def container_exec_cmd(self, *, container_name, user, env, workdir, command):
        # The command loads the service's credentials from its secret file first.
        wrapper = with_secret_env([])
        assert command[: len(wrapper)] == wrapper
        return ["docker", "exec", container_name, *command[len(wrapper) :]]


def test_command_tags_runs_with_the_default_environment_ref(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify the run is started through the tagging entry point with the ref."""
    monkeypatch.setattr(materialization_command, "_default_run_target", lambda: ("main", "defs"))
    monkeypatch.setattr(materialization_command, "load_project_env", lambda: {})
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


def test_command_passes_a_chosen_partition_as_a_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify a CLI-chosen partition reaches Dagster only as a default."""
    monkeypatch.setattr(materialization_command, "_default_run_target", lambda: None)
    monkeypatch.setattr(materialization_command, "load_project_env", lambda: {})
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
    monkeypatch.setattr(materialization_command, "load_project_env", lambda: {})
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
        return 0

    monkeypatch.setattr(asset_cli, "execute_job", fake_execute_job)
    monkeypatch.setattr(dagster_cli, "main", fake_main)
    monkeypatch.setattr(
        dg.DagsterInstance, "create_run_for_job", dg.DagsterInstance.create_run_for_job
    )
    monkeypatch.setattr(tagged_materialize.sys, "argv", list(tagged_materialize.sys.argv))
    argv = ["--location", "defs", "phlo/ref=main", "extra=1", "--", "--select", "orders"]
    assert tagged_materialize.main(argv) == 0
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
