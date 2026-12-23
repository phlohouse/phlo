"""Tests the dlt REST API source contribution to the workflow wizard.

Verifies that phlo-dlt registers a source-stage wizard contribution with the
expected browser payload fields and apply capability.
"""

from phlo.capabilities import WorkflowContributionMode

from phlo_dlt.plugin import get_workflow_wizard_contributions


def test_dlt_contributes_rest_api_source_wizard() -> None:
    contributions = get_workflow_wizard_contributions()

    contribution = contributions[0]
    payload = contribution.to_browser_dict()

    assert payload["id"] == "dlt.rest-api-source"
    assert payload["stage"] == "source"
    assert payload["package"] == "phlo-dlt"
    assert WorkflowContributionMode.APPLY in contribution.modes
    assert [field["name"] for field in payload["fields"]] == [
        "domain",
        "table_name",
        "unique_key",
        "api_base_url",
        "response_path",
        "pagination",
        "auth",
        "cron",
        "fields",
    ]


def test_dlt_contributes_csv_upload_source_with_upload_flow() -> None:
    uploads = [item.to_browser_dict() for item in get_workflow_wizard_contributions()[1:]]

    assert [(item["id"], item["metadata"]["browser_flow"]) for item in uploads] == [
        ("dlt.csv-table", "csv-table"),
        ("dlt.reviewed-csv-upload", "file-upload"),
    ]
    assert {item["stage"] for item in uploads} == {"source"}


def test_dlt_authoring_declares_every_source_contributions() -> None:
    from phlo_dlt.plugin import DLTIngestionProvider

    (spec,) = DLTIngestionProvider().get_workflow_authoring_providers()
    assert spec.metadata["contribution_ids"] == [
        "dlt.rest-api-source",
        "dlt.csv-table",
        "dlt.reviewed-csv-upload",
    ]


def test_dlt_authoring_refuses_urls_with_credentials_or_query(tmp_path) -> None:
    import pytest

    from phlo_dlt.plugin import DltWorkflowAuthoringProvider

    for url in ("https://user:pw@example.org", "https://example.org/?token=x", "ftp://example.org"):
        with pytest.raises(ValueError, match="API base URL"):
            DltWorkflowAuthoringProvider().create_workflow(
                project_root=tmp_path,
                request={
                    "values": {
                        "domain": "lab",
                        "table_name": "samples",
                        "unique_key": "id",
                        "api_base_url": url,
                    }
                },
            )
    assert list(tmp_path.iterdir()) == []


def test_scaffold_counts_packages_a_phlo_extra_already_brings(tmp_path) -> None:
    from phlo_dlt.scaffold import _ensure_project_dependencies

    pyproject = tmp_path / "pyproject.toml"
    original = '[project]\nname = "demo"\ndependencies = [\n    "phlo[defaults]",\n]\n'
    pyproject.write_text(original)

    assert _ensure_project_dependencies(tmp_path, ("phlo-dlt", "phlo-pandera")) == []
    assert pyproject.read_text() == original


def test_scaffold_reports_dependencies_it_cannot_write(tmp_path, monkeypatch) -> None:
    from pathlib import Path

    from phlo_dlt.scaffold import _ensure_project_dependencies

    (tmp_path / "pyproject.toml").write_text('[project]\ndependencies = [\n    "phlo",\n]\n')

    def read_only(self, *args, **kwargs):
        raise OSError(30, "Read-only file system")

    monkeypatch.setattr(Path, "write_text", read_only)
    assert _ensure_project_dependencies(tmp_path, ("phlo-dlt", "phlo-pandera")) == [
        "phlo-dlt",
        "phlo-pandera",
    ]
