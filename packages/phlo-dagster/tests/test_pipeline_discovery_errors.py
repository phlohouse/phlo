"""Ensure pipeline import failures remain visible to Dagster callers.

Discovery imports each pipeline independently to report every broken module,
but an import failure must prevent an incomplete asset graph from loading.
"""

from __future__ import annotations

import sys
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import patch

import dagster as dg
import pytest
from phlo.exceptions import PhloDiscoveryError

from phlo_dagster.adapter import DagsterOrchestratorAdapter
from phlo_dagster.framework.discovery import discover_user_pipelines

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def isolated_pipeline_modules(monkeypatch: pytest.MonkeyPatch) -> None:
    """Restore temporary pipeline module names after each discovery test."""
    monkeypatch.setitem(sys.modules, "domains.healthy", object())
    monkeypatch.setitem(sys.modules, "domains.broken", object())


@pytest.mark.parametrize(
    ("source", "exception_name", "exception_detail"),
    [
        ("def broken(:\n", "SyntaxError", "invalid syntax"),
        (
            "raise RuntimeError('import dependency unavailable')\n",
            "RuntimeError",
            "import dependency unavailable",
        ),
        (
            "def reject(_pipeline):\n"
            "    raise ValueError('decorator registration rejected')\n\n"
            "@reject\n"
            "def broken():\n"
            "    pass\n",
            "ValueError",
            "decorator registration rejected",
        ),
    ],
    ids=("syntax", "import", "decorator"),
)
def test_pipeline_import_failures_name_the_module_path_and_root_error(
    tmp_path: Path,
    source: str,
    exception_name: str,
    exception_detail: str,
    isolated_pipeline_modules: None,
) -> None:
    pipelines = tmp_path / "domains"
    pipelines.mkdir()
    healthy_path = pipelines / "healthy.py"
    imported_marker = tmp_path / "healthy-pipeline-imported"
    healthy_path.write_text(f"from pathlib import Path\nPath({str(imported_marker)!r}).touch()\n")
    broken_path = pipelines / "broken.py"
    broken_path.write_text(source)

    with pytest.raises(PhloDiscoveryError) as exc_info:
        discover_user_pipelines(pipelines, clear_registries=True)

    message = str(exc_info.value)
    assert "module=domains.broken" in message
    assert f"path={broken_path}" in message
    assert exception_name in message
    assert exception_detail in message
    # Failure-oriented context: the traceback itself, not only the root error line.
    assert "Traceback (most recent call last):" in message
    assert f'File "{broken_path}"' in message
    assert imported_marker.exists()


def test_build_definitions_surfaces_pipeline_discovery_errors() -> None:
    from phlo_dagster.framework import definitions

    with (
        patch.object(definitions, "get_settings", return_value=SimpleNamespace()),
        patch.object(
            definitions,
            "discover_user_pipelines",
            side_effect=PhloDiscoveryError("broken module=domains.broken path=domains/broken.py"),
        ),
        pytest.raises(PhloDiscoveryError, match="domains.broken"),
    ):
        definitions.build_definitions(domains_path="domains")


def test_a_relative_pipelines_folder_counts_from_the_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated_pipeline_modules: None
) -> None:
    """A command in a container starts in a folder of the image, not in the project."""
    from phlo_dagster.framework import definitions

    project, elsewhere = tmp_path / "project", tmp_path / "elsewhere"
    (project / "domains").mkdir(parents=True)
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(project))
    monkeypatch.setenv("PHLO_DOMAINS_PATH", "domains")

    with (
        patch("phlo_dagster.framework.discovery.import_pipeline_modules", return_value=[]) as load,
        patch(
            "phlo_dagster.framework.assembly.build_pipeline_definitions",
            return_value=dg.Definitions(),
        ),
    ):
        DagsterOrchestratorAdapter().load_user_pipelines()
        definitions.build_definitions()

    assert [call.args[0] for call in load.call_args_list] == [project / "domains"] * 2
