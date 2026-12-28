"""Regression tests for `phlo migrate schema` CLI commands.

Pins migrator resolution (explicit schema_migrator config, table_store
derivation, deterministic failure on ambiguity), history/export/scaffold/
plan/apply behavior, scaffold determinism, and clean error surfaces without
tracebacks.
"""

import contextlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import click
import pytest
import yaml
from click.testing import CliRunner
from pyiceberg.exceptions import NoSuchTableError

from phlo.capabilities.registry import CapabilityRegistry
from phlo.capabilities.specs import (
    FieldSpec,
    NormalizedSchema,
    SchemaChange,
    SchemaDiscoverySpec,
    SchemaMigrationPlan,
    SchemaMigrationSpec,
    TableStoreSpec,
)
from phlo.cli.commands import schema_migrate as schema_migrate_commands
from phlo.cli.main import cli
from phlo.schema_migration.planning import SchemaMigrationInstructions


def _envelope(result):
    """The JSON document a run printed: the result on stdout, or the error on stderr.

    A failure's error document is the last line of stderr.
    """
    return json.loads(result.stdout or result.stderr.strip().splitlines()[-1])


def test_schema_migrate_history_renders_timestamp_ms(monkeypatch) -> None:
    """Renders snapshot timestamp when migrator returns timestamp_ms keys."""

    class FakeMigrator:
        def get_schema_history(
            self, *, table_name: str, limit: int = 10
        ) -> list[dict[str, object]]:
            assert table_name == "warehouse.customers"
            assert limit == 5
            return [
                {
                    "snapshot_id": 123,
                    "timestamp_ms": 1709251200000,
                    "summary": {"operation": "append"},
                }
            ]

    monkeypatch.setattr(
        schema_migrate_commands,
        "_resolve_migrator",
        lambda: SchemaMigrationSpec(name="iceberg", provider=FakeMigrator()),
    )

    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["migrate", "schema", "history", "warehouse.customers", "--limit", "5"],
    )

    assert result.exit_code == 0
    assert "1709251200000" in result.output
    assert "123" in result.output


def test_schema_migrate_history_backend_failure_is_clean_error(monkeypatch) -> None:
    class FakeMigrator:
        def get_schema_history(self, *, table_name: str, limit: int = 10) -> list[dict]:
            raise RuntimeError("backend unavailable")

    monkeypatch.setattr(
        schema_migrate_commands,
        "_resolve_migrator",
        lambda: SchemaMigrationSpec(name="iceberg", provider=FakeMigrator()),
    )

    result = CliRunner().invoke(cli, ["migrate", "schema", "history", "warehouse.customers"])

    assert result.exit_code == 1
    assert (
        "Could not load schema history for warehouse.customers: backend unavailable"
        in result.output
    )
    assert "Traceback" not in result.output


def test_resolve_migrator_prefers_matching_table_store_default(monkeypatch) -> None:
    """Schema migrator follows the configured table_store when names align."""

    iceberg_migrator = object()
    delta_migrator = object()
    migrators = [
        SchemaMigrationSpec(name="delta", provider=delta_migrator),
        SchemaMigrationSpec(name="iceberg", provider=iceberg_migrator),
    ]

    class FakeRegistry:
        def list(self, family: str) -> list[SchemaMigrationSpec]:
            assert family == "schema_migrator"
            return migrators

    monkeypatch.setattr(schema_migrate_commands, "get_capability_registry", lambda: FakeRegistry())
    monkeypatch.setattr(
        schema_migrate_commands,
        "configured_capability_name",
        lambda capability_type: None if capability_type == "schema_migrator" else "iceberg",
    )
    monkeypatch.setattr("phlo.application.discovery.discover_capabilities", lambda: None)

    resolved = schema_migrate_commands._resolve_migrator()

    assert resolved.provider is iceberg_migrator


def test_resolve_migrator_prefers_explicit_schema_migrator_default(monkeypatch) -> None:
    """Explicit schema_migrator config wins over table_store-derived selection."""

    iceberg_migrator = object()
    delta_migrator = object()
    migrators = [
        SchemaMigrationSpec(name="delta", provider=delta_migrator),
        SchemaMigrationSpec(name="iceberg", provider=iceberg_migrator),
    ]

    class FakeRegistry:
        def list(self, family: str) -> list[SchemaMigrationSpec]:
            assert family == "schema_migrator"
            return migrators

    monkeypatch.setattr(schema_migrate_commands, "get_capability_registry", lambda: FakeRegistry())
    monkeypatch.setattr(
        schema_migrate_commands,
        "configured_capability_name",
        lambda capability_type: "delta" if capability_type == "schema_migrator" else "iceberg",
    )
    monkeypatch.setattr("phlo.application.discovery.discover_capabilities", lambda: None)

    resolved = schema_migrate_commands._resolve_migrator()

    assert resolved.provider is delta_migrator


@pytest.mark.parametrize(
    ("installed", "configured_migrator", "table_store", "expected_message"),
    [
        (["iceberg"], "delta", None, "Configured schema migrator 'delta' is not registered"),
        (["delta"], None, "ducklake", "Tables in ducklake have no schema migrations"),
        (["delta", "iceberg"], None, None, "Multiple schema migrators are registered"),
        (
            ["delta", "iceberg"],
            None,
            "delta_lake",
            "Tables in delta_lake have no schema migrations",
        ),
    ],
    ids=["configured-missing", "only-another-store", "ambiguous", "table-store-mismatch"],
)
def test_resolve_migrator_requires_unambiguous_selection(
    monkeypatch, installed, configured_migrator, table_store, expected_message
) -> None:
    class FakeRegistry:
        def list(self, family: str) -> list[SchemaMigrationSpec]:
            assert family == "schema_migrator"
            return [SchemaMigrationSpec(name=name, provider=object()) for name in installed]

    monkeypatch.setattr(schema_migrate_commands, "get_capability_registry", lambda: FakeRegistry())
    monkeypatch.setattr(
        schema_migrate_commands,
        "configured_capability_name",
        lambda capability_type: (
            configured_migrator if capability_type == "schema_migrator" else table_store
        ),
    )
    monkeypatch.setattr(
        schema_migrate_commands,
        "list_capabilities",
        lambda capability_type: list(installed) if capability_type == "schema_migrator" else [],
    )
    monkeypatch.setattr("phlo.application.discovery.discover_capabilities", lambda: None)

    with pytest.raises(click.ClickException) as exc_info:
        schema_migrate_commands._resolve_migrator()

    assert exc_info.value.exit_code == 1
    assert expected_message in str(exc_info.value)


def _patch_schema_resolution(monkeypatch) -> None:
    class FakeExtractor:
        def extract(self, native_schema: object) -> NormalizedSchema:
            return NormalizedSchema(
                fields=[
                    FieldSpec(name="id", dtype="int64", nullable=False),
                    FieldSpec(name="name", dtype="string", nullable=True),
                ],
            )

    class FakeMigrator:
        def diff_schema(self, *, table_name: str, desired: NormalizedSchema) -> SchemaMigrationPlan:
            assert table_name == "warehouse.customers"
            assert len(desired.fields) >= 1
            return SchemaMigrationPlan(
                table_name=table_name,
                changes=[
                    SchemaChange(
                        field_name="name",
                        change_type="add",
                        new_value="string",
                        classification="safe",
                    )
                ],
                classification="safe",
                recommendations=[],
                requires_approval=False,
            )

    class CustomerSchema:
        __name__ = "CustomerSchema"

    monkeypatch.setattr(schema_migrate_commands, "_resolve_extractor", lambda: FakeExtractor())
    monkeypatch.setattr(
        schema_migrate_commands,
        "_resolve_migrator",
        lambda: SchemaMigrationSpec(name="iceberg", provider=FakeMigrator()),
    )
    monkeypatch.setattr(
        schema_migrate_commands,
        "_find_native_schema",
        lambda table_name, schema_class: CustomerSchema,
    )
    monkeypatch.setattr(
        schema_migrate_commands, "_select_default_table_store_name", lambda: "iceberg"
    )
    monkeypatch.setattr(
        schema_migrate_commands,
        "_collect_contract_metadata",
        lambda table_name: {
            "owner": "platform-team",
            "consumers": [{"name": "analytics", "contact": "#analytics", "usage": None}],
            "sla": {"quality_threshold": 0.99},
        },
    )
    monkeypatch.setattr(schema_migrate_commands, "_collect_quality_checks", lambda table_name: [])
    monkeypatch.setattr(schema_migrate_commands, "_collect_transform_refs", lambda table_name: [])


def test_schema_migrate_export_contract_writes_default_path(monkeypatch, tmp_path: Path) -> None:
    """Writes a contract file to default location."""
    _patch_schema_resolution(monkeypatch)
    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        result = runner.invoke(cli, ["migrate", "schema", "export-contract", "warehouse.customers"])
        assert result.exit_code == 0

        contract_path = Path(".phlo/contracts/warehouse__customers.json")
        assert contract_path.exists()
        payload = json.loads(contract_path.read_text(encoding="utf-8"))
        assert payload["table_name"] == "warehouse.customers"
        assert payload["schema_migrator"] == "iceberg"
        assert payload["contract_version"] == 1
        assert payload["contract_metadata"]["owner"] == "platform-team"


@pytest.mark.parametrize(
    ("installed", "explicit_migrator", "expected_migrator"),
    [
        (("delta", "iceberg"), None, "iceberg"),
        (("delta", "iceberg"), "delta", "delta"),
    ],
    ids=["table-store-fallback", "explicit-precedence"],
)
def test_export_contract_records_the_migrator_that_built_its_plan(
    monkeypatch, tmp_path, installed, explicit_migrator, expected_migrator
) -> None:
    """Contract metadata names the provider selected by real capability resolution."""

    class CustomerSchema:
        pass

    class Extractor:
        def discover_schemas(self):
            return {"CustomerSchema": CustomerSchema}

        def extract(self, native_schema):
            assert native_schema is CustomerSchema
            return NormalizedSchema(fields=[FieldSpec(name="id", dtype="int64")])

    class Migrator:
        def __init__(self, name):
            self.name = name

        def diff_schema(self, *, table_name, desired):
            assert table_name == "warehouse.customers"
            assert desired == NormalizedSchema(fields=[FieldSpec(name="id", dtype="int64")])
            return SchemaMigrationPlan(
                table_name=table_name,
                changes=[],
                classification="safe",
                recommendations=[f"Review plan from {self.name}"],
            )

    registry = CapabilityRegistry()
    for name in installed:
        registry.register(
            "schema_migrator", SchemaMigrationSpec(name=name, provider=Migrator(name))
        )
    registry.register("table_store", TableStoreSpec(name="iceberg", provider=object()))
    registry.register("schema_discovery", SchemaDiscoverySpec(name="test", provider=Extractor()))
    monkeypatch.setattr("phlo.capabilities.registry._GLOBAL_REGISTRY", registry)
    monkeypatch.setattr("phlo.application.discovery.discover_capabilities", lambda: None)
    monkeypatch.setattr(schema_migrate_commands, "discover_capabilities", lambda: None)
    monkeypatch.chdir(tmp_path)
    defaults = {"table_store": "iceberg"}
    if explicit_migrator is not None:
        defaults["schema_migrator"] = explicit_migrator
    monkeypatch.setenv("PHLO_DEFAULT_CAPABILITIES", json.dumps(defaults))

    destination = schema_migrate_commands.export_contract_for_table(
        table_name="warehouse.customers", schema_class="CustomerSchema"
    )

    assert destination == Path(".phlo/contracts/warehouse__customers.json")
    payload = json.loads(destination.read_text(encoding="utf-8"))
    assert payload["table_store"] == "iceberg"
    assert payload["migration_plan"]["recommendations"] == [f"Review plan from {expected_migrator}"]
    assert payload["schema_migrator"] == expected_migrator


def test_schema_migrate_scaffold_yaml_reads_contract(monkeypatch, tmp_path: Path) -> None:
    """Generates migration scaffold YAML from an existing contract file."""
    _patch_schema_resolution(monkeypatch)
    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        export_result = runner.invoke(
            cli, ["migrate", "schema", "export-contract", "warehouse.customers"]
        )
        assert export_result.exit_code == 0

        result = runner.invoke(cli, ["migrate", "schema", "scaffold-yaml", "warehouse.customers"])
        assert result.exit_code == 0

        yaml_path = Path(".phlo/migrations/warehouse__customers.yaml")
        assert yaml_path.exists()
        payload = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        assert payload["table_name"] == "warehouse.customers"
        assert payload["classification"] == "safe"
        assert payload["renames"] == {}
        assert payload["operations"][0]["change_type"] == "add"
        assert payload["operations"][0]["operation_id"]


def test_schema_migrate_scaffold_yaml_backend_failure_is_clean_error(
    monkeypatch, tmp_path: Path
) -> None:
    """Backend failures while scaffolding do not leak tracebacks."""
    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        contract_path = Path(".phlo/contracts/warehouse__customers.json")
        contract_path.parent.mkdir(parents=True, exist_ok=True)
        contract_path.write_text(
            json.dumps(
                {
                    "contract_version": 1,
                    "table_name": "warehouse.customers",
                    "normalized_schema": {"fields": [], "metadata": {}},
                }
            ),
            encoding="utf-8",
        )
        monkeypatch.setattr(
            schema_migrate_commands,
            "_resolve_migrator",
            lambda **kwargs: (_ for _ in ()).throw(RuntimeError("backend unavailable")),
        )

        result = runner.invoke(cli, ["migrate", "schema", "scaffold-yaml", "warehouse.customers"])

        assert result.exit_code == 1
        assert "backend unavailable" in result.output
        assert "Traceback" not in result.output


def test_schema_migrate_plan_passes_yaml_and_cli_renames(monkeypatch, tmp_path: Path) -> None:
    """Plan reads default migration YAML and additive CLI rename flags."""

    class FakeExtractor:
        def extract(self, native_schema: object) -> NormalizedSchema:
            return NormalizedSchema(fields=[FieldSpec(name="email", dtype="string")])

    class FakeMigrator:
        def diff_schema(
            self,
            *,
            table_name: str,
            desired: NormalizedSchema,
            instructions: SchemaMigrationInstructions | None = None,
        ) -> SchemaMigrationPlan:
            assert table_name == "warehouse.customers"
            assert instructions is not None
            assert instructions.renames == {
                "customer_email": "email",
                "surname": "last_name",
            }
            return SchemaMigrationPlan(
                table_name=table_name,
                changes=[
                    SchemaChange(
                        field_name="customer_email",
                        change_type="rename",
                        old_value="customer_email",
                        new_value="email",
                        classification="safe",
                    )
                ],
                classification="safe",
            )

    class CustomerSchema:
        pass

    monkeypatch.setattr(schema_migrate_commands, "_resolve_extractor", lambda: FakeExtractor())
    monkeypatch.setattr(
        schema_migrate_commands,
        "_resolve_migrator",
        lambda: SchemaMigrationSpec(name="iceberg", provider=FakeMigrator()),
    )
    monkeypatch.setattr(
        schema_migrate_commands,
        "_find_native_schema",
        lambda table_name, schema_class: CustomerSchema,
    )

    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        migration_path = Path(".phlo/migrations/warehouse__customers.yaml")
        migration_path.parent.mkdir(parents=True, exist_ok=True)
        migration_path.write_text(
            yaml.safe_dump(
                {
                    "table_name": "warehouse.customers",
                    "renames": {"customer_email": "email"},
                }
            ),
            encoding="utf-8",
        )

        result = runner.invoke(
            cli,
            [
                "migrate",
                "schema",
                "plan",
                "warehouse.customers",
                "--rename",
                "surname=last_name",
            ],
        )

    assert result.exit_code == 0
    assert "rename" in result.output


def test_schema_migrate_rename_conflict_tells_user_to_sort_yaml_or_cli(
    monkeypatch, tmp_path: Path
) -> None:
    """Conflicting YAML/CLI rename instructions fail before planning."""
    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        migration_path = Path(".phlo/migrations/warehouse__customers.yaml")
        migration_path.parent.mkdir(parents=True, exist_ok=True)
        migration_path.write_text(
            yaml.safe_dump(
                {
                    "table_name": "warehouse.customers",
                    "renames": {"customer_email": "email"},
                }
            ),
            encoding="utf-8",
        )

        result = runner.invoke(
            cli,
            [
                "migrate",
                "schema",
                "diff",
                "warehouse.customers",
                "--rename",
                "customer_email=primary_email",
            ],
        )

    assert result.exit_code == 1
    assert "Sort out the YAML or CLI flags" in result.output


def test_schema_migrate_apply_refuses_rename_when_migrator_does_not_support_it(
    monkeypatch,
    tmp_path: Path,
) -> None:
    """Apply stops when the selected migrator cannot execute an explicit rename."""

    class FakeExtractor:
        def extract(self, native_schema: object) -> NormalizedSchema:
            return NormalizedSchema(fields=[FieldSpec(name="email", dtype="string")])

    class FakeMigrator:
        def supported_changes(self) -> set[str]:
            return {"add", "drop"}

        def diff_schema(
            self,
            *,
            table_name: str,
            desired: NormalizedSchema,
            instructions: SchemaMigrationInstructions | None = None,
        ) -> SchemaMigrationPlan:
            return SchemaMigrationPlan(
                table_name=table_name,
                changes=[
                    SchemaChange(
                        field_name="customer_email",
                        change_type="rename",
                        old_value="customer_email",
                        new_value="email",
                        classification="safe",
                    )
                ],
                classification="safe",
            )

        def apply_plan(
            self, *, plan: SchemaMigrationPlan, approved: bool = False
        ) -> dict[str, object]:
            raise AssertionError("apply_plan should not run for unsupported rename")

    class CustomerSchema:
        pass

    monkeypatch.setattr(schema_migrate_commands, "_resolve_extractor", lambda: FakeExtractor())
    monkeypatch.setattr(
        schema_migrate_commands,
        "_resolve_migrator",
        lambda: SchemaMigrationSpec(name="iceberg", provider=FakeMigrator()),
    )
    monkeypatch.setattr(
        schema_migrate_commands,
        "_find_native_schema",
        lambda table_name, schema_class: CustomerSchema,
    )

    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        result = runner.invoke(
            cli,
            [
                "migrate",
                "schema",
                "apply",
                "warehouse.customers",
                "--rename",
                "customer_email=email",
            ],
        )

    assert result.exit_code == 1
    assert "unsupported change type" in result.output
    assert "rename" in result.output


def test_schema_migrate_apply_dry_run_refuses_unsupported_rename(
    monkeypatch, tmp_path: Path
) -> None:
    """Dry-run still answers whether the selected migrator can apply the plan."""

    class FakeExtractor:
        def extract(self, native_schema: object) -> NormalizedSchema:
            return NormalizedSchema(fields=[FieldSpec(name="email", dtype="string")])

    class FakeMigrator:
        def supported_changes(self) -> set[str]:
            return {"add", "drop"}

        def diff_schema(
            self,
            *,
            table_name: str,
            desired: NormalizedSchema,
            instructions: SchemaMigrationInstructions | None = None,
        ) -> SchemaMigrationPlan:
            return SchemaMigrationPlan(
                table_name=table_name,
                changes=[
                    SchemaChange(
                        field_name="customer_email",
                        change_type="rename",
                        old_value="customer_email",
                        new_value="email",
                        classification="safe",
                    )
                ],
                classification="safe",
            )

    class CustomerSchema:
        pass

    monkeypatch.setattr(schema_migrate_commands, "_resolve_extractor", lambda: FakeExtractor())
    monkeypatch.setattr(
        schema_migrate_commands,
        "_resolve_migrator",
        lambda: SchemaMigrationSpec(name="iceberg", provider=FakeMigrator()),
    )
    monkeypatch.setattr(
        schema_migrate_commands,
        "_find_native_schema",
        lambda table_name, schema_class: CustomerSchema,
    )

    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        result = runner.invoke(
            cli,
            [
                "migrate",
                "schema",
                "apply",
                "warehouse.customers",
                "--rename",
                "customer_email=email",
                "--dry-run",
            ],
        )

    assert result.exit_code == 1
    assert "unsupported change type" in result.output
    assert "Dry run" not in result.output


def test_schema_migrate_scaffold_yaml_is_deterministic(monkeypatch, tmp_path: Path) -> None:
    """Stable operation IDs are emitted for identical plans."""
    _patch_schema_resolution(monkeypatch)
    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        contract_path = Path(".phlo/contracts/warehouse__customers.json")
        contract_path.parent.mkdir(parents=True, exist_ok=True)
        contract_path.write_text(
            json.dumps(
                {
                    "contract_version": 1,
                    "table_name": "warehouse.customers",
                    "normalized_schema": {
                        "fields": [
                            {
                                "name": "id",
                                "dtype": "int64",
                                "nullable": False,
                                "default": None,
                                "metadata": {},
                            }
                        ],
                        "metadata": {},
                    },
                    "quality_checks": [],
                    "transform_refs": [],
                }
            ),
            encoding="utf-8",
        )

        first = runner.invoke(cli, ["migrate", "schema", "scaffold-yaml", "warehouse.customers"])
        assert first.exit_code == 0
        first_yaml = yaml.safe_load(Path(".phlo/migrations/warehouse__customers.yaml").read_text())
        first_operation_id = first_yaml["operations"][0]["operation_id"]

        second = runner.invoke(
            cli, ["migrate", "schema", "scaffold-yaml", "warehouse.customers", "--force"]
        )
        assert second.exit_code == 0
        second_yaml = yaml.safe_load(Path(".phlo/migrations/warehouse__customers.yaml").read_text())
        assert second_yaml["operations"][0]["operation_id"] == first_operation_id


def test_schema_migrate_scaffold_yaml_recent_reads_recent_contracts(
    monkeypatch, tmp_path: Path
) -> None:
    """Scaffold recent contract additions into migration YAML files."""
    _patch_schema_resolution(monkeypatch)
    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        contracts_dir = Path(".phlo/contracts")
        contracts_dir.mkdir(parents=True, exist_ok=True)

        recent_contract = contracts_dir / "warehouse__customers.json"
        recent_contract.write_text(
            json.dumps(
                {
                    "contract_version": 1,
                    "table_name": "warehouse.customers",
                    "normalized_schema": {
                        "fields": [
                            {
                                "name": "id",
                                "dtype": "int64",
                                "nullable": False,
                                "default": None,
                                "metadata": {},
                            }
                        ],
                        "metadata": {},
                    },
                    "quality_checks": [],
                    "transform_refs": [],
                }
            ),
            encoding="utf-8",
        )

        stale_contract = contracts_dir / "warehouse__orders.json"
        stale_contract.write_text(
            json.dumps(
                {
                    "contract_version": 1,
                    "table_name": "warehouse.orders",
                    "normalized_schema": {
                        "fields": [
                            {
                                "name": "id",
                                "dtype": "int64",
                                "nullable": False,
                                "default": None,
                                "metadata": {},
                            }
                        ],
                        "metadata": {},
                    },
                    "quality_checks": [],
                    "transform_refs": [],
                }
            ),
            encoding="utf-8",
        )
        stale_ts = recent_contract.stat().st_mtime - (48 * 3600)
        os.utime(stale_contract, (stale_ts, stale_ts))

        result = runner.invoke(
            cli,
            ["migrate", "schema", "scaffold-yaml-recent", "--since-hours", "24"],
        )
        assert result.exit_code == 0
        assert "Generated 1 migration scaffolds." in result.output

        assert Path(".phlo/migrations/warehouse__customers.yaml").exists()
        assert not Path(".phlo/migrations/warehouse__orders.yaml").exists()


def test_schema_migrate_scaffold_yaml_recent_continues_after_error(
    monkeypatch, tmp_path: Path
) -> None:
    """Recent scaffold continues processing valid contracts after per-item failures."""
    _patch_schema_resolution(monkeypatch)
    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        contracts_dir = Path(".phlo/contracts")
        contracts_dir.mkdir(parents=True, exist_ok=True)

        valid_contract = contracts_dir / "warehouse__customers.json"
        valid_contract.write_text(
            json.dumps(
                {
                    "contract_version": 1,
                    "table_name": "warehouse.customers",
                    "normalized_schema": {
                        "fields": [
                            {
                                "name": "id",
                                "dtype": "int64",
                                "nullable": False,
                                "default": None,
                                "metadata": {},
                            }
                        ],
                        "metadata": {},
                    },
                    "quality_checks": [],
                    "transform_refs": [],
                }
            ),
            encoding="utf-8",
        )

        broken_contract = contracts_dir / "warehouse__broken.json"
        broken_contract.write_text("{not-json}", encoding="utf-8")

        result = runner.invoke(
            cli,
            ["migrate", "schema", "scaffold-yaml-recent", "--since-hours", "24"],
        )
        assert result.exit_code == 1
        assert "Generated 1 migration scaffolds." in result.output
        assert "Encountered 1 errors while scaffolding recent contracts." in result.output
        assert Path(".phlo/migrations/warehouse__customers.yaml").exists()


def test_find_native_schema_uses_schema_discovery_capability(monkeypatch) -> None:
    """Schema lookup depends on the neutral schema discovery capability."""

    class PrimarySchema:
        pass

    class FakeDiscovery:
        def discover_schemas(self) -> dict[str, type[PrimarySchema]]:
            return {"RawContractDemo": PrimarySchema}

    monkeypatch.setattr(schema_migrate_commands, "_resolve_extractor", lambda: FakeDiscovery())

    resolved = schema_migrate_commands._find_native_schema(
        table_name="raw.contract_demo",
        schema_class="RawContractDemo",
    )
    assert resolved is PrimarySchema


def test_discover_schema_for_table_uses_schema_discovery_capability(monkeypatch) -> None:
    """Table lookup depends on the neutral schema discovery capability."""

    class RawContractDemo:
        pass

    class FakeDiscovery:
        def discover_schemas(self) -> dict[str, type[RawContractDemo]]:
            return {"RawContractDemo": RawContractDemo}

    monkeypatch.setattr(schema_migrate_commands, "_resolve_extractor", lambda: FakeDiscovery())

    resolved = schema_migrate_commands._discover_schema_for_table("raw.contract_demo")
    assert resolved is RawContractDemo


@pytest.mark.parametrize(
    ("table", "classes", "found"),
    [
        ("raw.orders", ["OrdersArchive", "Orders"], "Orders"),
        ("raw.orders", ["OrdersArchive", "RawOrdersSchema"], "RawOrdersSchema"),
        ("raw.orders", ["OrderSchema", "OrderLineSchema"], "OrderSchema"),
        ("raw.countries", ["CountrySchema"], "CountrySchema"),
        ("raw.orders", ["OrdersArchive"], None),
        ("raw.id", ["CustomerIds"], None),
    ],
)
def test_a_table_gets_the_schema_of_its_own_name(monkeypatch, table, classes, found) -> None:
    discovery = SimpleNamespace(discover_schemas=lambda: {name: name for name in classes})
    monkeypatch.setattr(schema_migrate_commands, "_resolve_extractor", lambda: discovery)
    assert schema_migrate_commands._discover_schema_for_table(table) == found


def test_two_schemas_that_fit_a_table_are_a_question(monkeypatch) -> None:
    discovery = SimpleNamespace(
        discover_schemas=lambda: {"RawOrders": object, "OrdersSchema": object}
    )
    monkeypatch.setattr(schema_migrate_commands, "_resolve_extractor", lambda: discovery)
    with pytest.raises(click.ClickException, match="OrdersSchema, RawOrders"):
        schema_migrate_commands._discover_schema_for_table("raw.orders")


def test_collect_quality_checks_parses_contract_tags(monkeypatch) -> None:
    """Quality check payload includes parsed owner/consumers/sla from tags."""

    class FakeRegistry:
        def list(self, family: str):
            if family == "asset":

                class Asset:
                    key = "sling_contract_demo"
                    tags = {"asset_type": "ingestion"}
                    metadata = {"table_name": "contract_demo"}

                return [Asset()]
            assert family == "check"

            class Check:
                asset_key = "sling_contract_demo"
                name = "quality_contract_demo"
                severity = "error"
                blocking = True
                description = "quality checks"
                tags = {
                    "contract_owner": "platform-team",
                    "contract_consumers": "analytics,ml-pipeline",
                    "contract_sla": '{"quality_threshold": 0.99}',
                }

            return [Check()]

    monkeypatch.setattr(schema_migrate_commands, "get_capability_registry", lambda: FakeRegistry())
    checks = schema_migrate_commands._collect_quality_checks("raw.contract_demo")
    assert len(checks) == 1
    assert checks[0]["owner"] == "platform-team"
    assert checks[0]["consumers"] == ["analytics", "ml-pipeline"]
    assert checks[0]["sla"] == {"quality_threshold": 0.99}


def test_collect_contract_metadata_filters_matching_asset(monkeypatch) -> None:
    """Contract metadata should be sourced from the matching asset only."""

    class FakeRegistry:
        def list(self, family: str):
            assert family == "asset"

            class OtherAsset:
                key = "dlt_other"
                tags = {"asset_type": "ingestion"}
                metadata = {
                    "table_name": "warehouse.other",
                    "owner": "wrong-team",
                    "consumers": [{"name": "ignore"}],
                    "sla": {"quality_threshold": 0.5},
                }

            class MatchingAsset:
                key = "airbyte.contract_demo"
                tags = {"asset_type": "ingestion"}
                metadata = {
                    "output_tables": ["raw.contract_demo"],
                    "owner": "platform-team",
                    "consumers": [
                        {"name": "analytics", "contact": "#analytics", "usage": None},
                        "ignore-me",
                    ],
                    "sla": {"quality_threshold": 0.99},
                }

            return [OtherAsset(), MatchingAsset()]

    monkeypatch.setattr(schema_migrate_commands, "get_capability_registry", lambda: FakeRegistry())

    metadata = schema_migrate_commands._collect_contract_metadata("raw.contract_demo")

    assert metadata["owner"] == "platform-team"
    assert metadata["consumers"] == [{"name": "analytics", "contact": "#analytics", "usage": None}]
    assert metadata["sla"] == {"quality_threshold": 0.99}


def test_collect_transform_refs_filters_and_deduplicates(monkeypatch) -> None:
    """Only declared transform assets that depend on the target table are returned."""

    class FakeRegistry:
        def list(self, family: str):
            assert family == "asset"

            class Source:
                key = "sling_contract_demo"
                tags = {"asset_type": "ingestion"}
                metadata = {"table_name": "contract_demo"}
                deps: list[str] = []

            class MatchingByKey:
                key = "transform_a"
                tags = {"asset_type": "transform"}
                deps = ["sling_contract_demo"]

            class MatchingByShortName:
                key = "transform_b"
                tags = {"asset_type": "transform"}
                deps = ["contract_demo"]

            class DuplicateMatch:
                key = "transform_a"
                tags = {"asset_type": "transform"}
                deps = ["sling_contract_demo"]

            class NotATransform:
                key = "other"
                tags = {"asset_type": "publish"}
                deps = ["sling_contract_demo"]

            class Irrelevant:
                key = "transform_c"
                tags = {"asset_type": "transform"}
                deps = ["dlt_other"]

            return [
                Source(),
                MatchingByKey(),
                MatchingByShortName(),
                DuplicateMatch(),
                NotATransform(),
                Irrelevant(),
            ]

    monkeypatch.setattr(schema_migrate_commands, "get_capability_registry", lambda: FakeRegistry())

    refs = schema_migrate_commands._collect_transform_refs("raw.contract_demo")

    assert refs == ["transform_a", "transform_b"]


@pytest.mark.parametrize(
    ("contract", "error"),
    [
        (
            {"table_name": "warehouse.other"},
            "Contract table mismatch: expected 'warehouse.customers', found 'warehouse.other'",
        ),
        ({"table_name": "warehouse.customers"}, "Contract missing normalized_schema payload"),
        (
            {"table_name": "warehouse.customers", "normalized_schema": {"fields": {}}},
            "Invalid normalized_schema payload in contract",
        ),
        (
            {"table_name": "warehouse.customers", "normalized_schema": {"metadata": []}},
            "Invalid normalized_schema payload in contract",
        ),
    ],
)
def test_schema_migrate_scaffold_rejects_invalid_contract_before_discovery(
    monkeypatch, contract, error, tmp_path: Path
) -> None:
    """Malformed contracts fail cleanly before provider discovery or output writes."""

    def unexpected_resolution():
        pytest.fail("Malformed contracts must be rejected before resolving the migrator")

    monkeypatch.setattr(schema_migrate_commands, "_resolve_migrator", unexpected_resolution)
    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        source = Path("contract.json")
        source.write_text(json.dumps(contract), encoding="utf-8")
        result = runner.invoke(
            cli,
            [
                "migrate",
                "schema",
                "scaffold-yaml",
                "warehouse.customers",
                "--from-contract",
                str(source),
            ],
        )
        assert result.exit_code == 1
        assert error in result.output.replace("\n", "")
        assert not Path(".phlo/migrations").exists()


def test_a_store_without_contracts_has_none_to_refresh(monkeypatch) -> None:
    registry = SimpleNamespace(
        list=lambda family: [] if family == "schema_migrator" else [object()]
    )
    monkeypatch.setattr(schema_migrate_commands, "get_capability_registry", lambda: registry)
    monkeypatch.setattr(schema_migrate_commands, "discover_capabilities", lambda: None)
    assert schema_migrate_commands.refresh_contracts_for_selection(selection="dlt_orders") == 0


def test_refresh_contracts_skips_missing_tables_without_warning(monkeypatch) -> None:
    """First materialization can refresh before the Iceberg table exists."""

    class FakeLogger:
        def __init__(self) -> None:
            self.debug_events: list[tuple[str, dict[str, object]]] = []
            self.warning_events: list[tuple[str, dict[str, object]]] = []

        def debug(self, event: str, **kwargs: object) -> None:
            self.debug_events.append((event, kwargs))

        def warning(self, event: str, **kwargs: object) -> None:
            self.warning_events.append((event, kwargs))

    class FakeAsset:
        key = "dlt_orders"
        tags = {"asset_type": "ingestion"}
        metadata = {"table_name": "raw.orders"}

    class FakeRegistry:
        def list(self, family: str) -> list:
            if family == "schema_migrator":
                return [SimpleNamespace(name="iceberg")]
            assert family == "asset"
            return [FakeAsset()]

    logger = FakeLogger()
    calls: list[str] = []

    def _missing_table(*, table_name: str, force: bool = True) -> Path:
        calls.append(table_name)
        raise NoSuchTableError(f"Table does not exist: {table_name}")

    monkeypatch.setattr(schema_migrate_commands, "get_capability_registry", lambda: FakeRegistry())
    monkeypatch.setattr(schema_migrate_commands, "discover_capabilities", lambda: None)
    monkeypatch.setattr(schema_migrate_commands, "export_contract_for_table", _missing_table)
    monkeypatch.setattr(schema_migrate_commands, "logger", logger)

    refreshed = schema_migrate_commands.refresh_contracts_for_selection(selection="dlt_orders")

    assert refreshed == 0
    assert calls == ["raw.orders"]
    assert logger.warning_events == []
    assert logger.debug_events == [
        (
            "schema_contract_refresh_skipped_table_missing",
            {"table_name": "raw.orders", "selection": "dlt_orders"},
        )
    ]


@pytest.mark.parametrize(
    ("selection", "expected"),
    [
        ("dlt_orders", ["raw.orders"]),
        ("dlt_orders, dlt_customers", ["raw.customers", "raw.orders"]),
        ("dlt_orders,orders_mart", ["raw.orders"]),
        ("orders_mart", []),
        ("group:sales", ["raw.customers", "raw.orders", "raw.returns"]),
        ("dlt_*", ["raw.customers", "raw.orders", "raw.returns"]),
        ("", ["raw.customers", "raw.orders", "raw.returns"]),
    ],
)
def test_refresh_contracts_covers_the_selection_and_discovers_once(
    monkeypatch, selection, expected
) -> None:
    """A key list refreshes only its ingestion tables; discovery runs once per refresh."""

    def asset(key: str, table: str) -> SimpleNamespace:
        return SimpleNamespace(
            key=key, tags={"asset_type": "ingestion"}, metadata={"table_name": table}
        )

    class FakeRegistry:
        def list(self, family: str) -> list[SimpleNamespace]:
            if family == "schema_migrator":
                return [SimpleNamespace(name="iceberg")]
            assert family == "asset"
            return [
                asset("dlt_orders", "raw.orders"),
                asset("dlt_customers", "raw.customers"),
                asset("dlt_returns", "raw.returns"),
            ]

    discoveries: list[str] = []
    exported: list[str] = []

    def _export(*, table_name: str, force: bool = True) -> Path:
        # Each export resolves the migrator and extractor, as the real one does.
        schema_migrate_commands._resolve_extractor()
        exported.append(table_name)
        return Path(f"{table_name}.json")

    monkeypatch.setattr(schema_migrate_commands, "get_capability_registry", lambda: FakeRegistry())
    monkeypatch.setattr(
        schema_migrate_commands, "discover_capabilities", lambda: discoveries.append("all")
    )
    monkeypatch.setattr(schema_migrate_commands, "resolve_capability", lambda *_a, **_k: None)
    monkeypatch.setattr(schema_migrate_commands, "export_contract_for_table", _export)

    refreshed = schema_migrate_commands.refresh_contracts_for_selection(selection=selection)

    assert sorted(exported) == expected
    assert refreshed == len(expected)
    assert discoveries == ["all"]
    # Outside a refresh, capability resolution discovers again.
    schema_migrate_commands._resolve_extractor()
    assert discoveries == ["all", "all"]


@pytest.mark.parametrize(
    "options,expected_exit,applied",
    [
        (["--dry-run"], 0, False),
        ([], 2, False),
        (["--yes"], 0, True),
    ],
)
def test_apply_json_preview_and_confirmation(monkeypatch, options, expected_exit, applied):
    calls = []

    class Migrator:
        def apply_plan(self, **kwargs):
            calls.append(kwargs)
            return {"snapshot_id": 42}

    plan = SchemaMigrationPlan(
        "warehouse.customers", [SchemaChange("email", "drop")], "breaking", requires_approval=True
    )
    monkeypatch.setattr(
        schema_migrate_commands, "_build_migration_plan", lambda **kwargs: (Migrator(), plan)
    )
    result = CliRunner().invoke(
        schema_migrate_commands.schema_migrate_group,
        ["apply", "warehouse.customers", "--json", *options],
    )
    assert result.exit_code == expected_exit, result.output
    payload = _envelope(result)
    assert bool(calls) is applied
    if expected_exit == 0:
        assert payload["data"]["applied"] is applied
        assert payload["data"]["plan"]["changes"][0]["field_name"] == "email"
    else:
        assert payload["errors"]


def test_apply_json_backend_failure_is_not_success(monkeypatch):
    class Migrator:
        def apply_plan(self, **kwargs):
            raise RuntimeError("backend unavailable")

    plan = SchemaMigrationPlan("warehouse.customers", [SchemaChange("email", "add")], "safe")
    monkeypatch.setattr(
        schema_migrate_commands, "_build_migration_plan", lambda **kwargs: (Migrator(), plan)
    )
    result = CliRunner().invoke(
        schema_migrate_commands.schema_migrate_group, ["apply", "warehouse.customers", "--json"]
    )
    assert result.exit_code == 1
    assert _envelope(result)["errors"]
    assert "applied successfully" not in result.stdout


def test_apply_declined_confirmation_does_not_mutate(monkeypatch):
    calls = []

    class Migrator:
        def apply_plan(self, **kwargs):
            calls.append(kwargs)

    plan = SchemaMigrationPlan(
        "warehouse.customers", [SchemaChange("email", "drop")], "breaking", requires_approval=True
    )
    monkeypatch.setattr(
        schema_migrate_commands, "_build_migration_plan", lambda **kwargs: (Migrator(), plan)
    )
    from phlo.cli import output
    from phlo.cli.main import cli

    def decline(*args, **kwargs):
        raise click.Abort()

    monkeypatch.setattr(output, "is_interactive", lambda: True)
    monkeypatch.setattr(output.click, "confirm", decline)
    result = CliRunner().invoke(cli, ["migrate", "schema", "apply", "warehouse.customers"])
    assert result.exit_code == 130, result.output
    assert "Cancelled." in result.stderr
    assert not calls


def test_native_schemas_are_discovered_once_per_refresh() -> None:
    """Every table of one refresh reuses the first discovery; outside one, each call discovers."""
    calls: list[int] = []

    class Provider:
        def discover_schemas(self) -> dict[str, object]:
            calls.append(1)
            return {"Orders": object}

    provider = Provider()
    token = schema_migrate_commands._REFRESH_SCHEMAS.set({})
    try:
        first = schema_migrate_commands._native_schemas(provider)
        assert schema_migrate_commands._native_schemas(provider) is first
    finally:
        schema_migrate_commands._REFRESH_SCHEMAS.reset(token)
    assert len(calls) == 1

    schema_migrate_commands._native_schemas(provider)
    schema_migrate_commands._native_schemas(provider)
    assert len(calls) == 3


def test_discover_schema_for_table_prefers_the_schema_named_after_it(monkeypatch) -> None:
    class EventsArchiveSchema:
        pass

    class EventsSchema:
        pass

    discovery = SimpleNamespace(
        discover_schemas=lambda: {
            "EventsArchiveSchema": EventsArchiveSchema,
            "EventsSchema": EventsSchema,
        }
    )
    monkeypatch.setattr(schema_migrate_commands, "_resolve_extractor", lambda: discovery)

    assert schema_migrate_commands._discover_schema_for_table("raw.events") is EventsSchema


@pytest.mark.parametrize("command", ["plan", "apply", "history", "export-contract"])
def test_a_table_that_is_not_there_is_named_without_a_traceback(monkeypatch, command) -> None:
    def missing(**_kwargs: object) -> None:
        raise LookupError("Table does not exist: raw.nope")

    migrator = SimpleNamespace(diff_schema=missing, get_schema_history=missing)
    spec = SchemaMigrationSpec(name="store", provider=migrator)
    monkeypatch.setattr(schema_migrate_commands, "_resolve_migrator", lambda: spec)
    monkeypatch.setattr(
        schema_migrate_commands,
        "_resolve_desired_schema",
        lambda *_args: (spec, NormalizedSchema(fields=[]), None),
    )

    result = CliRunner().invoke(cli, ["migrate", "schema", command, "raw.nope"])

    assert result.exit_code == 1
    assert "There is no table raw.nope" in result.output
    assert not result.exception or isinstance(result.exception, SystemExit)


def test_a_load_without_a_quality_schema_is_no_warning(monkeypatch) -> None:
    """A load may have no schema, or keep it beside the load: nothing failed."""
    said: list[tuple[str, str]] = []
    asset = SimpleNamespace(
        key="dlt_orders", tags={"asset_type": "ingestion"}, metadata={"table_name": "raw.orders"}
    )
    found = {"schema_migrator": [SimpleNamespace(name="iceberg")], "asset": [asset]}
    monkeypatch.setattr(
        schema_migrate_commands,
        "get_capability_registry",
        lambda: SimpleNamespace(list=found.__getitem__),
    )
    monkeypatch.setattr(schema_migrate_commands, "discover_capabilities", lambda: None)
    monkeypatch.setattr(schema_migrate_commands, "_resolve_migrator", lambda: found)
    monkeypatch.setattr(schema_migrate_commands, "_resolve_extractor", lambda: found)
    monkeypatch.setattr(schema_migrate_commands, "_find_native_schema", lambda *_args: None)
    monkeypatch.setattr(
        schema_migrate_commands,
        "logger",
        SimpleNamespace(
            debug=lambda event, **_: said.append(("debug", event)),
            warning=lambda event, **_: said.append(("warning", event)),
        ),
    )

    assert schema_migrate_commands.refresh_contracts_for_selection(selection="dlt_orders") == 0
    assert said == [("debug", "schema_contract_refresh_skipped_no_schema")]
