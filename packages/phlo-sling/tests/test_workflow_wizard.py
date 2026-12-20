"""Tests the sling replication source contribution to the workflow wizard.

Verifies that phlo-sling registers a source-stage wizard contribution with
the expected browser payload fields and apply capability.
"""

from phlo.capabilities import WorkflowContributionMode

from phlo_sling.plugin import get_workflow_wizard_contributions


def test_sling_contributes_replication_source_wizard() -> None:
    contributions = get_workflow_wizard_contributions()

    contribution = contributions[0]
    payload = contribution.to_browser_dict()

    assert payload["id"] == "sling.replication-source"
    assert payload["stage"] == "source"
    assert payload["package"] == "phlo-sling"
    assert WorkflowContributionMode.APPLY in contribution.modes
    assert [field["name"] for field in payload["fields"]] == [
        "domain",
        "source_name",
        "source_stream",
        "table_name",
        "unique_key",
        "replication_mode",
        "update_key",
        "schedule",
    ]


def _create(tmp_path, **values):
    from phlo_sling.plugin import SlingWorkflowAuthoringProvider

    base = {
        "domain": "crm",
        "source_name": "MY_POSTGRES",
        "source_stream": "public.customers",
        "table_name": "customers",
        "unique_key": "customer_id",
        "replication_mode": "incremental",
        "update_key": "updated_at",
    }
    return SlingWorkflowAuthoringProvider().create_workflow(
        project_root=tmp_path, request={"values": {**base, **values}}
    )


def test_sling_authoring_writes_an_asset_that_loads(tmp_path) -> None:
    import ast

    result = _create(tmp_path)

    asset = tmp_path / "workflows/ingestion/crm/customers_sling.py"
    tree = ast.parse(asset.read_text())
    call = next(node for node in tree.body if isinstance(node, ast.FunctionDef)).decorator_list[0]
    keywords = {item.arg: ast.literal_eval(item.value) for item in call.keywords}
    assert keywords["update_key"] == "updated_at"
    assert keywords["primary_key"] == "customer_id"
    # The decorator is the whole configuration: no second file to drift from it.
    assert result["files"] == ["workflows/ingestion/crm/customers_sling.py"]
    assert result["metadata"] == {"validate": {"workflows": result["files"]}}


def test_sling_authored_workflow_passes_shared_validation(tmp_path) -> None:
    from phlo.workflow_validation import check_workflow_file

    result = _create(tmp_path)

    check = check_workflow_file(tmp_path / result["files"][0])

    assert check.valid, check.findings
    assert check.providers == ("sling",)
    assert check.asset_keys == ("sling_customers",)


def test_sling_authoring_never_splices_values_into_code(tmp_path) -> None:
    import ast

    hostile = 'x", cron="* * * * *"); import os; os.system("id"); ("'
    _create(tmp_path, source_stream=hostile, source_name=hostile)

    tree = ast.parse((tmp_path / "workflows/ingestion/crm/customers_sling.py").read_text())
    assert [type(node).__name__ for node in tree.body] == ["Expr", "ImportFrom", "FunctionDef"]
    call = next(node for node in tree.body if isinstance(node, ast.FunctionDef)).decorator_list[0]
    keywords = {item.arg: ast.literal_eval(item.value) for item in call.keywords}
    assert keywords["stream_name"] == hostile
    assert keywords["source_conn"] == hostile


def test_sling_incremental_without_update_key_is_refused_before_writing(tmp_path) -> None:
    import pytest

    with pytest.raises(ValueError, match="update key"):
        _create(tmp_path, update_key="")
    assert not (tmp_path / "workflows").exists()
