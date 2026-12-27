"""Guard the lazy-import contract of ``phlo_testing`` and ``phlo_testing.fixtures``."""

from __future__ import annotations

import subprocess
import sys


def test_importing_phlo_testing_and_fixtures_keeps_heavy_dependencies_lazy() -> None:
    """Importing phlo_testing.fixtures during pytest startup must not load pandas, duckdb, or dlt."""
    code = (
        "import sys\n"
        "import phlo_testing\n"
        "import phlo_testing.fixtures\n"
        "loaded = [name for name in ('pandas', 'duckdb', 'dlt') if name in sys.modules]\n"
        "assert not loaded, f'eagerly imported heavy dependencies: {loaded}'\n"
        "# Submodule attribute access remains supported via lazy __getattr__.\n"
        "assert hasattr(phlo_testing.hooks, 'MockHookBus')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
