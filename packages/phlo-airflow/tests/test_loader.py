"""The folder that the DAG loader reads a project's workflows from."""

from phlo_airflow.loader import project_paths


def test_dags_come_from_the_workflows_folder_of_the_project(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("PHLO_WORKFLOWS_PATH", raising=False)
    monkeypatch.delenv("WORKFLOWS_PATH", raising=False)
    config = tmp_path / "phlo.yaml"
    config.write_text("name: shop\n")
    assert project_paths(tmp_path) == (tmp_path, tmp_path / "workflows")

    config.write_text("name: shop\nenv: {PHLO_WORKFLOWS_PATH: jobs}\n")

    assert project_paths(tmp_path) == (tmp_path, tmp_path / "jobs")
