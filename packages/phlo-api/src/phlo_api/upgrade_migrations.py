"""Data migrations ``phlo upgrade apply`` runs for the API's Postgres schema."""

from phlo.upgrade.migrations import UpgradeMigration

_COMMAND = ("python", "-m", "phlo_api.migrations")

UPGRADE_MIGRATIONS = (
    UpgradeMigration(
        id="phlo-api.004-configurable-environments",
        service="phlo-api",
        description="widen incident and query-usage environment constraints",
        check=(*_COMMAND, "--check", "--json"),
        apply=(*_COMMAND, "--apply", "--backup-confirmed", "--json"),
    ),
)
