"""Finding this package's capabilities does not load pandas; using its checks does."""

from __future__ import annotations

import subprocess
import sys

import phlo_pandera

_FIND = """
import sys
from phlo_pandera.plugin import PanderaQualityProvider

[backend] = PanderaQualityProvider().get_quality_backends()
print(sorted({"pandas", "pandera"} & set(sys.modules)))
print(backend.provider.create_check("not_null", columns=["id"]))
"""


def test_a_process_that_only_looks_for_capabilities_does_not_load_pandas() -> None:
    """phlo-api is one: pandas and Pandera would take about 35 MB of it."""
    done = subprocess.run([sys.executable, "-c", _FIND], capture_output=True, text=True, check=True)
    loaded, check = done.stdout.splitlines()[-2:]
    assert loaded == "[]"
    assert "NullCheck" in check


def test_every_public_name_loads() -> None:
    assert set(phlo_pandera._EXPORTS) == set(phlo_pandera.__all__)
    for name in phlo_pandera.__all__:
        assert getattr(phlo_pandera, name) is not None
