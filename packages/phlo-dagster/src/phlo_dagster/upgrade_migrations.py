"""Data migrations ``phlo upgrade apply`` runs for Dagster's instance storage."""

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
)
