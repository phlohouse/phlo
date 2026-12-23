"""Load the project in one folder and say how it went: ``python -m phlo.deploy.check``.

``phlo deploy`` runs this in a separate copy of the version it is about to put
live, with the packages that version asks for. Settings are read and every
workflow and model is imported; nothing is run and no service is needed.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from phlo.deploy.answers import answer


def load(root: Path) -> dict[str, object]:
    """Read the settings and import everything; what the project has, or raise."""
    from phlo.config.env import load_project_env
    from phlo.config.project import load_project_model
    from phlo.orchestrators.selection import active_orchestrator_name
    from phlo.orchestrators.workflows import load_workflow_specs

    load_project_model(root)
    env = load_project_env(root, include_os=False)
    for name, value in env.items():
        os.environ.setdefault(name, value)
    folder = env.get("PHLO_WORKFLOWS_PATH") or env.get("WORKFLOWS_PATH") or "workflows"
    assets = load_workflow_specs(root / folder).assets
    return {"assets": len(assets), "orchestrator": active_orchestrator_name()}


def main() -> int:
    """Print how many assets the project in this folder has, or what is wrong with it."""
    return answer(lambda: load(Path.cwd()))


if __name__ == "__main__":
    sys.exit(main())
