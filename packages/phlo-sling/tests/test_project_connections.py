"""``connections:`` entries as Sling connections, and the ``connection://`` export destination."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from phlo.capabilities import ConnectionTypeSpec
from phlo.capabilities.connection_types import Connection, ConnectionUnavailable, check_settings
from phlo.capabilities.export_destinations import (
    DeliveryFile,
    ExportDelivery,
    ExportDeliveryError,
    ExportTarget,
)
from phlo.capabilities.registry import clear_capabilities, get_capability_registry
from phlo.exceptions import PhloConfigError

from phlo_sling import cli_commands, export_destination
from phlo_sling.connections import (
    apply_project_connection_env,
    apply_sling_connection_env,
    project_connection_names,
    resolve_project_connections,
    target_bulk_options,
)
from phlo_sling.executor import SlingIngester
from phlo_sling.export_destination import ConnectionTableDestination, sling_error
from phlo_sling.plugin import SlingResourceProvider
from phlo_sling.registry import ReplicationConfig


class WarehouseType:
    """A connection type with one required setting and a probe that can fail."""

    probe_error: BaseException | None = None

    def check(self, connection: Connection) -> None:
        check_settings(connection, required=("host",), optional=("token",))

    def sling_connection(self, connection: Connection) -> dict[str, Any]:
        properties = {"type": "postgres", "host": connection.require("host")}
        if connection.get("token"):
            properties["password"] = connection.get("token")
        return properties

    def sqlalchemy_engine(self, connection: Connection) -> Any:
        raise ConnectionUnavailable("no engine here")

    def probe(self, connection: Connection) -> str:
        if self.probe_error is not None:
            raise self.probe_error
        return f"warehouse at {connection.require('host')}"


@pytest.fixture(autouse=True)
def registry():
    previous = get_capability_registry().list("connection_type")
    clear_capabilities("connection_type")
    get_capability_registry().register(
        "connection_type", ConnectionTypeSpec(name="wh", provider=WarehouseType())
    )
    yield
    clear_capabilities("connection_type")
    for spec in previous:
        get_capability_registry().register("connection_type", spec)


@pytest.fixture(autouse=True)
def clean_sling_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Deliveries write connections into os.environ; keep them out of other tests."""
    for name in ("WAREHOUSE", "BROKEN"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("WH_TOKEN", "s3cret")
    (tmp_path / "phlo.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "t",
                "connections": {
                    "warehouse": {
                        "type": "wh",
                        "host": "db.example",
                        "token": "${WH_TOKEN}",
                        "sling": {"use_bulk": False},
                    },
                    "broken": {"type": "wh", "token": "${MISSING_EVERYWHERE}"},
                },
            }
        ),
        encoding="utf-8",
    )
    return tmp_path


def test_names_come_from_phlo_yaml(project: Path) -> None:
    assert project_connection_names() == {"warehouse", "broken"}


def test_names_are_empty_without_a_project(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    assert project_connection_names() == set()


def test_only_named_entries_resolve_and_keys_are_upper_case(project: Path) -> None:
    resolved = resolve_project_connections(["Warehouse", "PHLO_POSTGRES", None])
    assert resolved == {
        "WAREHOUSE": {
            "type": "postgres",
            "host": "db.example",
            "password": "s3cret",
            "use_bulk": False,
        }
    }


def test_a_named_broken_entry_fails_before_sling_starts(project: Path) -> None:
    with pytest.raises(PhloConfigError, match="connections.broken"):
        resolve_project_connections(["broken"])


def test_phlo_yaml_replaces_an_environment_variable_of_the_same_name(project: Path) -> None:
    environ = {"WAREHOUSE": "postgresql://stale"}
    declared = apply_project_connection_env(["warehouse"], environ)
    assert json.loads(environ["WAREHOUSE"])["host"] == "db.example"
    assert declared == {"WAREHOUSE": environ["WAREHOUSE"]}


def test_a_stored_address_reaches_sling_by_its_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    secrets = tmp_path / ".phlo" / "secrets" / ".env"
    secrets.parent.mkdir(parents=True)
    secrets.write_text("CRM=postgresql://reader:pw@db/crm\nOTHER=postgresql://db/other\n")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    environ: dict[str, str] = {}

    apply_sling_connection_env(environ, names=["crm", None])

    assert environ["CRM"] == "postgresql://reader:pw@db/crm"
    assert "OTHER" not in environ

    environ = {"crm": "postgresql://elsewhere/crm"}
    apply_sling_connection_env(environ, names=["CRM"])
    assert "CRM" not in environ


def test_apply_sling_connection_env_adds_declared_connections(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("phlo_sling.connections.resolve_phlo_connections", lambda names: {})
    environ: dict[str, str] = {}
    applied = apply_sling_connection_env(environ, names=["warehouse"])
    assert set(applied) == {"WAREHOUSE"} == set(environ)


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        ({"WAREHOUSE": json.dumps({"use_bulk": False})}, {"use_bulk": False}),
        ({"WAREHOUSE": json.dumps({"use_bulk": "false"})}, {"use_bulk": False}),
        ({"WAREHOUSE": json.dumps({"use_bulk": True})}, {}),
        ({"WAREHOUSE": "postgresql://h/db"}, {}),
        ({"WAREHOUSE": "[]"}, {}),
        ({"WAREHOUSE": "null"}, {}),
        ({"WAREHOUSE": '"text"'}, {}),
        ({}, {}),
    ],
)
def test_target_bulk_options(environ: dict[str, str], expected: dict[str, Any]) -> None:
    assert target_bulk_options("warehouse", environ) == expected
    assert target_bulk_options(None, environ) == {}


def test_executor_carries_the_bulk_setting_under_explicit_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WAREHOUSE", json.dumps({"type": "postgres", "use_bulk": False}))
    ingester = SlingIngester(
        context=SimpleNamespace(job_name="test_job"),
        logger=SimpleNamespace(info=lambda *a, **k: None, error=lambda *a, **k: None),
        replication_config=ReplicationConfig(
            stream_name="public.users",
            table_name="users",
            source_conn="MY_PG",
            target_conn="warehouse",
        ),
        source_func=lambda _context: None,
    )
    assert ingester._connection_names() == ["MY_PG", "warehouse"]
    kwargs = ingester._build_sling_kwargs(partition_key=None)
    assert kwargs["tgt_options"]["use_bulk"] is False


def test_replication_file_names_its_connections(tmp_path: Path) -> None:
    replication = tmp_path / "replication.yaml"
    replication.write_text("source: warehouse\ntarget: PHLO_S3\nstreams: {}\n", encoding="utf-8")
    assert cli_commands._replication_connections(str(replication)) == ["warehouse", "PHLO_S3"]
    assert cli_commands._replication_connections(None) == []
    (tmp_path / "list.yaml").write_text("- a\n", encoding="utf-8")
    assert cli_commands._replication_connections(str(tmp_path / "list.yaml")) == []


# --- connection:// export destination ---


def test_plugin_offers_the_destination() -> None:
    (spec,) = SlingResourceProvider().get_export_destinations()
    assert spec.name == "connection_table"
    assert SlingResourceProvider().get_resources() == []


def target(url: str = "connection://warehouse/client", **options: Any) -> ExportTarget:
    return ExportTarget(name="client_warehouse", url=url, options=options)


def test_destination_claims_connection_urls_only() -> None:
    destination = ConnectionTableDestination()
    assert destination.match("connection://warehouse/client") == 10
    assert destination.match("postgresql://h/db") == 0


@pytest.mark.parametrize(
    ("url", "options", "message"),
    [
        ("connection:///client", {}, "connection://<connection name>/<schema>"),
        ("connection://warehouse", {}, "must name one schema"),
        ("connection://warehouse/a/b", {}, "must name one schema"),
        ("connection://warehouse/client", {"mode": "merge"}, "mode must be"),
        ("connection://nope/client", {}, "connections has no 'nope'"),
    ],
)
def test_check_refuses_bad_targets(
    project: Path, url: str, options: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        ConnectionTableDestination().check(target(url, **options))


def test_check_and_probe_use_the_connection(project: Path) -> None:
    destination = ConnectionTableDestination()
    destination.check(target())
    assert destination.probe(target()) == "warehouse at db.example; tables go to schema client"


def test_probe_reports_an_unreachable_warehouse(project: Path, monkeypatch) -> None:
    monkeypatch.setattr(WarehouseType, "probe_error", OSError("refused"))
    with pytest.raises(ExportDeliveryError, match="OSError: refused"):
        ConnectionTableDestination().probe(target())


def delivery(tmp_path: Path) -> ExportDelivery:
    pq.write_table(pa.table({"id": [1, 2], "tags": [["a"], None]}), tmp_path / "summary.parquet")
    (tmp_path / "lines.csv").write_text("order_id\n1\n", encoding="utf-8")
    (tmp_path / "readme.txt").write_text("hello", encoding="utf-8")
    files = tuple(
        DeliveryFile(name=name, path=path, source=tmp_path / path, size_bytes=1, checksum="x")
        for name, path in (
            ("summary", "summary.parquet"),
            ("lines", "lines.csv"),
            ("readme", "readme.txt"),
        )
    )
    return ExportDelivery(
        export="monthly_orders", run_id="r1", run_key="2026-12-18_r1", files=files, manifest={}
    )


class RecordingSling:
    calls: list[dict[str, Any]] = []
    fail: str | None = None

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs

    def run(self, print_output: bool = True) -> None:
        if self.fail:
            raise RuntimeError(self.fail)
        with pa.OSFile(self.kwargs["src_stream"].removeprefix("file://")) as file:
            rows = pa.ipc.open_file(file).read_all()
        RecordingSling.calls.append({**self.kwargs, "rows": rows})


@pytest.fixture
def recording_sling(monkeypatch: pytest.MonkeyPatch) -> type[RecordingSling]:
    import sling

    RecordingSling.calls = []
    RecordingSling.fail = None
    monkeypatch.setattr(sling, "Sling", RecordingSling)
    return RecordingSling


def test_replace_loads_each_table_with_sling(
    project: Path, tmp_path: Path, recording_sling: type[RecordingSling]
) -> None:
    receipt = ConnectionTableDestination().deliver(
        target(tables={"lines": "audit.order_lines"}), delivery(tmp_path)
    )
    assert receipt.location == "connection://warehouse/client"
    assert receipt.items == ("client.monthly_orders_summary", "audit.order_lines")
    assert receipt.skipped
    summary, lines = recording_sling.calls
    assert summary["tgt_conn"] == "warehouse"
    assert summary["tgt_object"] == "client.monthly_orders_summary"
    assert summary["mode"] == "full-refresh"
    assert summary["tgt_options"] == {"use_bulk": False}
    assert "primary_key" not in summary
    assert summary["rows"].column("tags").to_pylist() == ['["a"]', None]
    assert lines["tgt_object"] == "audit.order_lines"
    # Sling would otherwise store the text NULL as an empty cell.
    assert summary["src_options"]["null_if"] == ""
    assert not Path(summary["src_stream"].removeprefix("file://")).exists()


def test_append_tags_rows_with_the_run(
    project: Path, tmp_path: Path, recording_sling: type[RecordingSling]
) -> None:
    ConnectionTableDestination().deliver(target(mode="append"), delivery(tmp_path))
    first = recording_sling.calls[0]
    assert first["mode"] == "incremental"
    assert first["primary_key"] == ["_phlo_export_run", "_phlo_export_row"]
    rows = first["rows"]
    assert rows.column("_phlo_export_run").to_pylist() == ["2026-12-18_r1"] * 2
    assert rows.column("_phlo_export_row").to_pylist() == [0, 1]


def test_a_sling_failure_names_the_table_and_the_reason(
    project: Path, tmp_path: Path, recording_sling: type[RecordingSling]
) -> None:
    recording_sling.fail = (
        "\x1b[31m~ execution failed\x1b[0m\npermission denied on schema\n\n"
        "  sling assist --id x\nreturn code 1"
    )
    with pytest.raises(ExportDeliveryError) as caught:
        ConnectionTableDestination().deliver(target(), delivery(tmp_path))
    assert str(caught.value) == (
        "loading client.monthly_orders_summary failed: permission denied on schema"
    )


def test_a_broken_connection_fails_the_delivery(
    project: Path, tmp_path: Path, recording_sling: type[RecordingSling]
) -> None:
    with pytest.raises(ExportDeliveryError, match="connections.broken"):
        ConnectionTableDestination().deliver(
            target("connection://broken/client"), delivery(tmp_path)
        )
    assert recording_sling.calls == []


def test_sling_error_without_text() -> None:
    assert sling_error(RuntimeError("")) == "RuntimeError"


def test_module_names_its_scheme() -> None:
    assert export_destination.SCHEME == "connection"


def test_cli_run_carries_the_targets_bulk_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    from click.testing import CliRunner

    captured: dict[str, Any] = {}

    class FakeSling:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)

        def run(self) -> None:
            return None

    def apply(**_: Any) -> dict[str, str]:
        monkeypatch.setenv("WAREHOUSE", json.dumps({"type": "snowflake", "use_bulk": False}))
        return {}

    monkeypatch.delenv("WAREHOUSE", raising=False)
    monkeypatch.setattr("phlo_sling.cli_commands.apply_sling_connection_env", apply)
    monkeypatch.setattr("sling.Sling", FakeSling)
    result = CliRunner().invoke(
        cli_commands.run_command,
        ["--source", "warehouse", "--stream", "shop.orders", "--target", "warehouse"],
    )
    assert result.exit_code == 0, result.output
    assert captured["tgt_options"] == {"use_bulk": False}


def test_sling_download_messages_go_to_stderr(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    """The sling package prints its first-use binary download; --json output must stay clean."""
    import importlib
    import types

    from phlo_sling import runtime

    noisy = types.ModuleType("sling")
    noisy_bin = types.SimpleNamespace(SLING_BIN="/opt/sling")

    def fake_import(name: str) -> object:
        print("Downloading sling binary (1.0) for linux/amd64...")
        return noisy if name == "sling" else noisy_bin

    monkeypatch.setattr(importlib, "import_module", fake_import)
    assert runtime.sling_module() is noisy
    assert runtime.sling_binary() == "/opt/sling"
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.count("Downloading sling binary") == 2
