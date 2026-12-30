"""What phlo-stencil adds to Observatory: its pages, their code, and what they may ask."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from phlo.plugins.observatory import discover_observatory_extensions

from phlo_stencil.observatory_plugin import StencilObservatoryExtension

_UI = Path(__file__).parents[1] / "observatory_ui"


def test_the_package_registers_its_pages_with_code_for_each() -> None:
    [extension] = [e for e in discover_observatory_extensions() if e.metadata.name == "stencil"]
    ui = extension.get_manifest().ui
    assert [route.path for route in ui.routes] == ["/workbooks", "/workbooks/new"]
    for part in [*ui.routes, *ui.slots]:
        code = extension.asset_root.joinpath(part.module.lstrip("/")).read_text(encoding="utf-8")
        assert part.export in code.rsplit("export {", 1)[1]


def test_the_browser_test_goes_by_the_same_manifest() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed")  # reason: the built page can only be loaded by Node
    script = (
        f"import {{ extension }} from {json.dumps((_UI / 'smoke.mjs').as_uri())};"
        "console.log(JSON.stringify(extension.manifest))"
    )
    said = subprocess.run(
        [node, "--input-type=module", "-e", script], check=True, capture_output=True, text=True
    )
    ui = StencilObservatoryExtension().get_manifest().ui
    assert json.loads(said.stdout)["ui"] == ui.model_dump(exclude_defaults=True)
