"""Tests for the Nessie-to-Polaris migration (dry-run by default)."""

from __future__ import annotations

from types import SimpleNamespace

from phlo_polaris.migration import MigrationPlanEntry, import_tables, plan_migration


class FakeSourceCatalog:
    def __init__(self) -> None:
        self.loaded: list[tuple] = []

    def list_namespaces(self) -> list[tuple]:
        return [("bronze",), ("silver",)]

    def list_tables(self, namespace: str) -> list[tuple]:
        if namespace == "bronze":
            return [("bronze", "events")]
        return [("silver", "orders")]

    def load_table(self, identifier: tuple) -> SimpleNamespace:
        self.loaded.append(identifier)
        return SimpleNamespace(
            location=f"s3://lake/{identifier[-1]}",
            current_snapshot_id=7,
            metadata_location=f"s3://lake/{identifier[-1]}/metadata/00000-7.metadata.json",
        )


class FakeTargetCatalog:
    def __init__(self) -> None:
        self.registered: list[tuple[tuple[str, ...], str]] = []

    def create_namespace_if_not_exists(self, namespace: str) -> None:
        pass

    def register_table(self, identifier: tuple[str, ...], metadata_location: str) -> None:
        self.registered.append((identifier, metadata_location))


def test_plan_migration_inventories_all_tables() -> None:
    source = FakeSourceCatalog()
    entries = plan_migration(source_catalog=source)
    assert [(entry.namespace, entry.table_name) for entry in entries] == [
        ("bronze", "events"),
        ("silver", "orders"),
    ]


def test_import_registers_tables_without_touching_source_data() -> None:
    source = FakeSourceCatalog()
    target = FakeTargetCatalog()
    entries = [
        MigrationPlanEntry(namespace="bronze", table_name="events", location="s3://lake/events")
    ]

    results = import_tables(entries, source_catalog=source, target_catalog=target)

    assert results == [{"namespace": "bronze", "table": "events", "registered": True}]
    assert target.registered == [
        (("bronze", "events"), "s3://lake/events/metadata/00000-7.metadata.json")
    ]
    # Loading metadata is read-only against the source.
    assert source.loaded == [("bronze", "events")]


def test_a_confirmed_migration_that_registers_nothing_fails(monkeypatch) -> None:
    from click.testing import CliRunner

    from phlo_polaris import cli, migration

    entry = MigrationPlanEntry(namespace="bronze", table_name="events")
    failed = {"namespace": "bronze", "table": "events", "registered": False, "error": "refused"}
    monkeypatch.setattr(cli, "enforce_surface_mutation_authorization", lambda *_args: None)
    monkeypatch.setattr(migration, "plan_migration", lambda: [entry])
    monkeypatch.setattr(migration, "import_tables", lambda entries: [failed])

    result = CliRunner().invoke(cli.polaris_group, ["migrate-from-nessie", "--confirm"])

    assert result.exit_code == 1
    assert "bronze.events (refused)" in result.output


def test_a_bootstrap_that_fails_fails_the_command(monkeypatch) -> None:
    from click.testing import CliRunner

    from phlo_polaris import cli, hooks

    monkeypatch.setattr(cli, "enforce_surface_mutation_authorization", lambda *_args: None)
    monkeypatch.setattr(hooks, "bootstrap", lambda: 1)

    result = CliRunner().invoke(cli.polaris_group, ["bootstrap"])

    assert result.exit_code == 1
    assert "complete" not in result.output
