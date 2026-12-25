"""What every part of backup and restore raises when it cannot go on."""

from __future__ import annotations


class BackupError(RuntimeError):
    """A backup or restore could not be completed; the message says what to do."""


__all__ = ["BackupError"]
