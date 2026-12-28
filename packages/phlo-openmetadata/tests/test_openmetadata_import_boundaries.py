"""Import boundary checks for phlo-openmetadata optional peers.

Imports the package's modules in a process of their own. Importing them again
in this one would leave a second copy of each on the package, and later tests
would patch the copy that nothing uses.
"""

from __future__ import annotations

import subprocess
import sys

_IMPORT_ALONE = """
import importlib, sys

for name in (
    "phlo_openmetadata.cli_openmetadata",
    "phlo_openmetadata.settings",
    "phlo_openmetadata.hooks_plugin",
):
    importlib.import_module(name)
peers = ("phlo_nessie", "phlo_trino", "phlo_lineage")
print(",".join(sorted(name for name in sys.modules if name.startswith(peers))))
"""


def test_openmetadata_modules_import_without_peer_packages() -> None:
    """OpenMetadata generic modules should not import peer packages at import time."""
    result = subprocess.run(
        [sys.executable, "-c", _IMPORT_ALONE], capture_output=True, text=True, check=False
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ""
