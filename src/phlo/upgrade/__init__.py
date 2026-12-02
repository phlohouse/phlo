"""Upgrade a Phlo lakehouse project in place, with a backup and a rollback.

``plan_upgrade`` resolves the target package set and generated-file changes
without changing the project. ``apply_upgrade`` backs the lakehouse up, swaps
packages, generated files and images, runs provider data migrations and
verifies the stack, rolling everything back on failure. ``rollback_upgrade``
returns an applied upgrade to its starting point from the same backup.
"""

from phlo.upgrade.engine import (
    UpgradeError,
    UpgradeJournal,
    UpgradePlan,
    apply_upgrade,
    load_journal,
    load_plan,
    plan_upgrade,
    rollback_upgrade,
)
from phlo.upgrade.migrations import UpgradeMigration, discover_migrations

__all__ = (
    "UpgradeError",
    "UpgradeJournal",
    "UpgradeMigration",
    "UpgradePlan",
    "apply_upgrade",
    "discover_migrations",
    "load_journal",
    "load_plan",
    "plan_upgrade",
    "rollback_upgrade",
)
