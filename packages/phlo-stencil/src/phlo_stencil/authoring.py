"""Write the files source that loads a folder of workbooks with one stencil."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from phlo.capabilities import PipelineContributionMode, PipelineWizardContribution
from phlo.capabilities.specs import PipelineAuthoringSpec
from phlo.project_layout import INGEST, part_of

from phlo_stencil.stencils import FOLDER, SUFFIX, stencil_path

CONTRIBUTION_ID = "stencil.workbooks"


def get_pipeline_wizard_contributions() -> list[PipelineWizardContribution]:
    """Return the Excel choice of the Sources page."""
    return [
        PipelineWizardContribution(
            id=CONTRIBUTION_ID,
            package="phlo-stencil",
            stage="source",
            label="Excel",
            description=(
                "Load workbooks that all have the same layout, such as forms and reports. "
                "You mark once where the values are."
            ),
            required_capabilities=["table_store"],
            fields=[],
            modes={PipelineContributionMode.APPLY},
            metadata={
                "browser_flow": "workbooks",
                "page": "/workbooks/new",
                "next": (
                    "You choose one workbook and show phlo where its values are. "
                    "phlo then loads every workbook with that layout."
                ),
            },
        )
    ]


def get_pipeline_authoring_providers() -> list[PipelineAuthoringSpec]:
    """Return the provider that writes the source."""
    return [
        PipelineAuthoringSpec(
            name="stencil",
            provider=WorkbooksAuthoringProvider(),
            metadata={"contribution_id": CONTRIBUTION_ID},
        )
    ]


class WorkbooksAuthoringProvider:
    """Write a pipeline module that loads a folder of workbooks."""

    def create_pipeline(self, *, project_root: Path, request: Mapping[str, Any]) -> dict[str, Any]:
        """Write ``domains/workbooks/ingest/<stencil>.py`` and return it.

        Raises: ValueError when the project does not have the stencil;
        FileExistsError when the module is there already.
        """
        if request.get("contribution_id") not in {None, "", CONTRIBUTION_ID}:
            raise ValueError(f"phlo-stencil cannot author {request.get('contribution_id')!r}")
        name = str(request.get("table") or "").strip()
        folder = str((request.get("values") or {}).get("folder") or f"inbox/{name}")
        if not name.isidentifier() or not stencil_path(project_root, name).is_file():
            raise ValueError(f"The project does not have {FOLDER}/{name}{SUFFIX}")
        path = project_root / part_of("workbooks", INGEST) / f"{name}.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as module:
            module.write(_render(name, folder))
        written = str(path.relative_to(project_root))
        return {
            "pipeline_type": "ingestion",
            "provider": "stencil",
            "domain": "workbooks",
            "table": name,
            "files": [written],
            "next_steps": [f"Run: phlo run --select files_{name}_workbooks+"],
            "metadata": {"validate": {"pipelines": [written]}},
        }


def _render(name: str, folder: str) -> str:
    return f'''"""Excel workbooks in {folder}, read with {FOLDER}/{name}{SUFFIX}."""

import phlo


@phlo.ingest.files(
    name="{name}_workbooks",
    location={json.dumps(folder)},
    include=["*.xlsx", "*.xlsm"],
    parsers={{"*.xlsx": "stencil:{name}", "*.xlsm": "stencil:{name}"}},
)
def {name}_workbooks():
    """Workbooks that fill {name}."""
'''
