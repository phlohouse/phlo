"""Whole-lakehouse backup and in-place restore for a phlo project.

Import the public API from here::

    from phlo.backup import create_backup, restore_backup

The engine drives the project's own Compose and env files on disk and never
relies on installed plugins, so a different phlo version (for example an
upgrade rollback) can restore a backup taken by this one.
"""

from phlo.backup.engine import (
    BackupBusy,
    BackupError,
    BackupResult,
    RestoreResult,
    VerifyResult,
    create_backup,
    list_backups,
    replace_postgres_data,
    resolve_backup,
    restore_backup,
    steps_of_backup,
    verify_backup,
)
from phlo.backup.stack import StackError

__all__ = [
    "BackupBusy",
    "BackupError",
    "BackupResult",
    "RestoreResult",
    "StackError",
    "VerifyResult",
    "create_backup",
    "list_backups",
    "replace_postgres_data",
    "resolve_backup",
    "restore_backup",
    "steps_of_backup",
    "verify_backup",
]
