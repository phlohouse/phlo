"""One at a time: deleting a table's old files, and going back to an old version of it.

Going back makes old files current again. A cleanup that looked just before would
still delete them, and no catalogue can refuse that, so the two wait for each other.
The lock is a file in the project, which its containers share. The process that holds
it frees it by ending, however that happens.
"""

from __future__ import annotations

import contextlib
import hashlib
from collections.abc import Generator
from pathlib import Path

from phlo.config.process import get_process_settings
from phlo.exceptions import PhloConfigError
from phlo.process_lock import wait_for_lock

from phlo_iceberg.storage import storage_path_key

_FOLDER = Path(".phlo") / "state" / "table-files"


class TableFilesBusy(PhloConfigError):
    """Another process deletes old files of the table, or goes back to a version of it."""

    def __init__(self) -> None:
        super().__init__(
            message="Old files of this table are being deleted, or an old version of it is "
            "being brought back.",
            suggestions=["Try again when that is done"],
        )


@contextlib.contextmanager
def table_files_lock(table_location: str, *, seconds: float = 30) -> Generator[None]:
    """Hold the lock on the files below ``table_location``; TableFilesBusy after ``seconds``.

    Outside a project there is no lock, and no second process that knows the table.
    """
    root = Path(get_process_settings().get("PHLO_PROJECT_PATH") or ".")
    if not (root / ".phlo").is_dir():
        yield
        return
    folder = root / _FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    key = storage_path_key(table_location).rstrip("/")
    path = folder / f"{hashlib.sha256(key.encode()).hexdigest()[:24]}.lock"
    path.touch()
    # Containers of the project may run as other users. Only the owner can, or has to, do this.
    for shared, mode in ((folder, 0o777), (path, 0o666)):
        with contextlib.suppress(PermissionError):
            shared.chmod(mode)
    lock = wait_for_lock(path, seconds=seconds)
    try:
        lock.__enter__()
    except TimeoutError as exc:
        raise TableFilesBusy from exc
    with contextlib.ExitStack() as held:
        held.push(lock)
        yield
