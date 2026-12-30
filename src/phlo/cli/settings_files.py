"""Writing the project's settings files from a command."""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.cli.output import user_error
from phlo.config.project_file import (
    FileChange,
    ProjectFileError,
    refuse_edited_meanwhile,
    write_changes,
)

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path


def write_settings(root: Path, changes: Iterable[FileChange]) -> None:
    """Write the changed files, or stop the command when someone edited one in the meantime."""
    try:
        write_changes(root, changes)
    except ProjectFileError as exc:
        raise user_error(str(exc), reason_code="settings_edited") from exc


def stop_if_edited(root: Path, changes: Iterable[FileChange]) -> None:
    """Stop the command before it does anything that a refused change would leave half done."""
    try:
        refuse_edited_meanwhile(root, changes)
    except ProjectFileError as exc:
        raise user_error(str(exc), reason_code="settings_edited") from exc
