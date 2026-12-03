"""Data migrations ``phlo upgrade apply`` runs in the API image."""

from phlo.upgrade.migrations import UpgradeMigration

_COMMAND = ("python", "-m", "phlo.metadata_schema")

UPGRADE_MIGRATIONS = (
    # Every metadata-schema component installed in the API image, including the
    # steps that only run with writers stopped (ADR 0072).
    UpgradeMigration(
        id="phlo-api.metadata-schema",
        service="phlo-api",
        description="bring Phlo's metadata database schema up to this release",
        check=(*_COMMAND, "--check", "--json"),
        apply=(*_COMMAND, "--apply", "--backup-confirmed", "--json"),
    ),
)
