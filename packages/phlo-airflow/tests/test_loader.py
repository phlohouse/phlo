"""The folder that the DAG loader reads a project's pipelines from."""

from phlo_airflow.loader import project_paths


def test_dags_come_from_the_pipelines_folder_of_the_project(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("PHLO_DOMAINS_PATH", raising=False)
    monkeypatch.delenv("DOMAINS_PATH", raising=False)
    config = tmp_path / "phlo.yaml"
    config.write_text("name: shop\n")
    assert project_paths(tmp_path) == (tmp_path, tmp_path / "domains")

    config.write_text("name: shop\nenv: {PHLO_DOMAINS_PATH: jobs}\n")

    assert project_paths(tmp_path) == (tmp_path, tmp_path / "jobs")
