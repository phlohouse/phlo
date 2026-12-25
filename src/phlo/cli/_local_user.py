"""Name whoever runs a command when no sign-in names them."""

from __future__ import annotations

import getpass
import os


def local_user() -> str:
    """Return the computer's name for the user, or their number where it has none.

    A container runs commands under the number of the project folder's owner, which
    usually has no name inside it.
    """
    try:
        return getpass.getuser()
    except (OSError, KeyError, ImportError):
        return f"uid-{os.getuid()}"
