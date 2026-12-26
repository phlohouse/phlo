"""Tests for the schema registry CLI: invalid input surfaces as a clean user error.

Malformed schema files and registry backend failures both exit nonzero with a
readable message and never leak an unhandled traceback.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from click.testing import CliRunner

from phlo import schema_registry
from phlo.cli.commands import schema_registry_cli


def test_contracts_snapshot_rejects_invalid_schema_without_traceback(monkeypatch, tmp_path) -> None:
    schema_file = tmp_path / "schema.json"
    schema_file.write_text("{bad json", encoding="utf-8")
    monkeypatch.setenv("PHLO_REGISTRY_DB_URL", "postgresql://example")

    result = CliRunner().invoke(
        schema_registry_cli.contracts,
        [
            "snapshot",
            "--table",
            "warehouse.orders",
            "--schema-file",
            str(schema_file),
        ],
    )

    assert result.exit_code == 1
    assert "is not a schema or contract JSON file" in result.output
    assert "Traceback" not in result.output


def test_contracts_snapshot_stores_an_exported_contract_in_the_project_database(
    monkeypatch, tmp_path
) -> None:
    """The file that export-contract writes works as it is, with no database setting."""
    for name in ("PHLO_REGISTRY_DB_URL", "PHLO_LINEAGE_DB_URL", "DAGSTER_PG_DB_CONNECTION_STRING"):
        monkeypatch.delenv(name, raising=False)
    contract = tmp_path / "events.json"
    contract.write_text(
        '{"contract_version": 1, "normalized_schema": {"fields": '
        '[{"name": "id", "dtype": "int64", "nullable": false, "default": null, "metadata": {}}]}}',
        encoding="utf-8",
    )
    stored: list[tuple[str, str, list[str]]] = []

    class Registry:
        def __init__(self, url: str) -> None:
            self.url = url

        def snapshot_schema(self, table: str, schema: Any, **_kwargs: object) -> str:
            stored.append((self.url, table, [field.name for field in schema.fields]))
            return "snapshot-1"

    monkeypatch.setattr(schema_registry, "SchemaRegistry", Registry)
    monkeypatch.setattr(schema_registry, "project_database_url", lambda: "postgresql://project")

    result = CliRunner().invoke(
        schema_registry_cli.contracts,
        ["snapshot", "--table", "raw.events", "--schema-file", str(contract)],
    )

    assert result.exit_code == 0, result.output
    assert stored == [("postgresql://project", "raw.events", ["id"])]


def test_contracts_snapshot_authorizes_before_schema_file_read(monkeypatch, tmp_path) -> None:
    """A denied snapshot must not read its input or open the registry."""
    schema_file = tmp_path / "schema.json"
    schema_file.write_text('{"fields": []}', encoding="utf-8")
    authorization_call: tuple[tuple[object, ...], dict[str, object]] | None = None

    def deny_before_side_effect(*args, **kwargs) -> None:  # noqa: ANN002, ANN003
        nonlocal authorization_call
        authorization_call = (args, kwargs)
        raise SystemExit(1)

    monkeypatch.setattr(
        schema_registry_cli,
        "enforce_surface_mutation_authorization",
        deny_before_side_effect,
        raising=False,
    )
    monkeypatch.setattr(
        schema_registry_cli.Path,
        "open",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("schema must not open")),
    )

    result = CliRunner().invoke(
        schema_registry_cli.contracts,
        [
            "snapshot",
            "--table",
            "warehouse.orders",
            "--schema-file",
            str(schema_file),
        ],
    )

    assert result.exit_code == 1
    assert authorization_call is not None
    assert authorization_call[0][0] == "contracts.snapshot"
    assert authorization_call[1]["resource_id"] == "warehouse.orders"


def test_contracts_check_wraps_registry_failures(monkeypatch) -> None:
    class BrokenRegistry:
        def __init__(self, db_url: str) -> None:
            self.db_url = db_url

        def get_latest_snapshots(self, table: str, limit: int = 2):  # noqa: ANN201
            raise RuntimeError("database unavailable")

    monkeypatch.setenv("PHLO_REGISTRY_DB_URL", "postgresql://example")
    monkeypatch.setattr(schema_registry, "SchemaRegistry", BrokenRegistry)

    result = CliRunner().invoke(
        schema_registry_cli.contracts,
        ["check", "--table", "warehouse.orders"],
    )

    assert result.exit_code == 1
    assert "Failed to check schema compatibility: database unavailable" in result.output
    assert "Traceback" not in result.output


def test_contracts_check_wraps_schema_parse_failures(monkeypatch) -> None:
    class RegistryWithInvalidSnapshot:
        def __init__(self, db_url: str) -> None:
            self.db_url = db_url

        def get_latest_snapshots(self, table: str, limit: int = 2):  # noqa: ANN201
            return [
                SimpleNamespace(schema_json="{bad json"),
                SimpleNamespace(schema_json="{bad json"),
            ]

    monkeypatch.setenv("PHLO_REGISTRY_DB_URL", "postgresql://example")
    monkeypatch.setattr(schema_registry, "SchemaRegistry", RegistryWithInvalidSnapshot)

    result = CliRunner().invoke(
        schema_registry_cli.contracts,
        ["check", "--table", "warehouse.orders"],
    )

    assert result.exit_code == 1
    assert "Failed to check schema compatibility:" in result.output
    assert "Traceback" not in result.output


def test_contracts_check_of_a_schema_that_never_changed_is_safe(monkeypatch) -> None:
    """The registry keeps equal snapshots as one, so one is enough to answer."""

    class Registry:
        def __init__(self, db_url: str) -> None:
            pass

        def get_latest_snapshots(self, table: str, limit: int = 2) -> list[SimpleNamespace]:
            return [SimpleNamespace(schema_json='{"fields": [{"name": "id", "dtype": "int64"}]}')]

    monkeypatch.setenv("PHLO_REGISTRY_DB_URL", "postgresql://example")
    monkeypatch.setattr(schema_registry_cli, "SchemaRegistry", Registry)

    result = CliRunner().invoke(schema_registry_cli.contracts, ["check", "--table", "raw.events"])

    assert result.exit_code == 0, result.output
    assert "No changes detected" in result.output


def test_contracts_check_on_a_project_without_containers(monkeypatch, tmp_path) -> None:
    """It needs no database, and says what one snapshot can and cannot tell."""
    for name in ("PHLO_REGISTRY_DB_URL", "PHLO_LINEAGE_DB_URL", "DAGSTER_PG_DB_CONNECTION_STRING"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "phlo.yaml").write_text(
        "name: puddle\ninfrastructure:\n  container_backend: none\n", encoding="utf-8"
    )
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    schema = tmp_path / "schema.json"

    def snapshot(dtype: str) -> None:
        schema.write_text(f'{{"fields": [{{"name": "id", "dtype": "{dtype}"}}]}}')
        arguments = ["snapshot", "--table", "raw.orders", "--schema-file", str(schema)]
        result = CliRunner().invoke(schema_registry_cli.contracts, arguments)
        assert result.exit_code == 0, result.output

    def check() -> tuple[int, str]:
        result = CliRunner().invoke(
            schema_registry_cli.contracts, ["check", "--table", "raw.orders"]
        )
        return result.exit_code, result.output

    assert "No snapshot of raw.orders yet" in check()[1]
    snapshot("int64")
    assert "No changes detected" in check()[1]
    snapshot("string")
    assert check()[0] == 1
