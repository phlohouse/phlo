"""phlo.toml, the files it includes and the contracts folder: the settings of SQL models.

The transform engine reads them itself, by the same rules (:mod:`phlo.config.split_files`).
This is for the parts of phlo that need them without it.
"""

from __future__ import annotations

import tomllib
from typing import TYPE_CHECKING, Any

from phlo.config.split_files import Folder, SplitFormat, merge

if TYPE_CHECKING:
    from pathlib import Path

WORKSPACE_FILE = "phlo.toml"
CONTRACTS = "contracts"
_FORMAT = SplitFormat(
    main=WORKSPACE_FILE,
    suffixes=(".toml",),
    parse=tomllib.loads,
    always=(f"{CONTRACTS}/**/*.toml",),
)


def read_workspace_document(workspace: Path) -> dict[str, Any]:
    """The settings as one document.

    Raises OSError when there is no phlo.toml, and ValueError when the files cannot be
    read as one configuration.
    """
    files = Folder(workspace)
    main = _FORMAT.document(WORKSPACE_FILE, files.read(WORKSPACE_FILE))
    documents = {WORKSPACE_FILE: main}
    for name in _FORMAT.names(main, files):
        documents[name] = _FORMAT.document(name, files.read(name))
    return merge(documents)


def workspace_file_names(workspace: Path) -> list[str]:
    """phlo.toml, what it includes and the contracts, as far as they can be told."""
    files = Folder(workspace)
    try:
        main = _FORMAT.document(WORKSPACE_FILE, files.read(WORKSPACE_FILE))
        return [WORKSPACE_FILE, *_FORMAT.names(main, files)]
    except (OSError, ValueError):
        return [WORKSPACE_FILE]  # The engine reports what is wrong.
