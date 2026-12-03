"""Data migrations ``phlo upgrade apply`` runs in the Dagster image."""

from phlo.upgrade.migrations import UpgradeMigration

UPGRADE_MIGRATIONS = (
    # Dagster has no read-only schema check; ``instance migrate`` is idempotent
    # and is what Dagster requires after an upgrade that changes its storage.
    UpgradeMigration(
        id="phlo-dagster.instance",
        service="dagster-daemon",
        description="bring Dagster's run and event storage up to the installed Dagster",
        apply=("dagster", "instance", "migrate"),
        stop=("dagster",),
    ),
    # Phlo's metadata-schema components installed in the Dagster image (run
    # evidence, lineage, checkpoints and so on), offline steps included.
    UpgradeMigration(
        id="phlo-dagster.metadata-schema",
        service="dagster-daemon",
        description="bring Phlo's metadata database schema up to this release",
        check=("python", "-m", "phlo.metadata_schema", "--check", "--json"),
        apply=("python", "-m", "phlo.metadata_schema", "--apply", "--backup-confirmed", "--json"),
    ),
)
