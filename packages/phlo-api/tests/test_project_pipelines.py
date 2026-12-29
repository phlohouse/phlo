"""Observatory's read model imports the project's pipelines from its own folder."""

import sys

from phlo_api.observatory_api import observatory


def test_pipelines_come_from_the_folder_that_the_project_names(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("PHLO_DOMAINS_PATH", raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    (tmp_path / "phlo.yaml").write_text("name: shop\nenv: {PHLO_DOMAINS_PATH: jobs}\n")
    (tmp_path / "jobs").mkdir()
    (tmp_path / "jobs" / "orders.py").write_text(
        "from pathlib import Path\nPath(__file__).with_suffix('.seen').touch()\n"
    )

    observatory._import_project_pipelines(tmp_path)

    sys.modules.pop("phlo_observatory_observatory_pipeline_orders", None)
    assert (tmp_path / "jobs" / "orders.seen").exists()
