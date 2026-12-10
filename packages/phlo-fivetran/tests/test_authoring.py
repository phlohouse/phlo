"""The Sources page form writes a Fivetran workflow that loads and validates."""

from __future__ import annotations

import ast
import importlib.util

import pytest

from phlo_fivetran.authoring import CONTRIBUTION_ID, FivetranWorkflowAuthoringProvider
from phlo_fivetran.decorator import clear_fivetran_assets, get_fivetran_assets
from phlo_fivetran.plugin import FivetranIngestionProvider


def _request(**values):
    return {
        "contribution_id": CONTRIBUTION_ID,
        "values": {
            "domain": "crm",
            "table_name": "salesforce",
            "connection_id": "sf_conn",
            **values,
        },
    }


def _load(path):
    spec = importlib.util.spec_from_file_location("written_workflow", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_contribution_declares_the_fields_every_source_kind_needs():
    [contribution] = FivetranIngestionProvider().get_workflow_wizard_contributions()
    assert contribution.stage == "source"
    assert {"domain", "table_name", "unique_key", "connection_id"} <= {
        field.name for field in contribution.fields
    }
    [spec] = FivetranIngestionProvider().get_workflow_authoring_providers()
    assert spec.metadata["contribution_id"] == contribution.id


def test_writes_a_module_with_tables_read_from_fivetran(fake_fivetran, tmp_path):
    clear_fivetran_assets()
    result = FivetranWorkflowAuthoringProvider().create_workflow(
        project_root=tmp_path, request=_request()
    )
    path = tmp_path / result["files"][0]
    assert result["files"] == ["workflows/ingestion/crm/salesforce_fivetran.py"]
    source = path.read_text()
    ast.parse(source)
    assert "'salesforce.account'" in source and "'salesforce.opportunity'" in source
    assert not any("were not read" in step for step in result["next_steps"])
    assert not any("Set secrets" in step for step in result["next_steps"])
    _load(path)
    [spec] = get_fivetran_assets()
    assert spec.key == "fivetran_salesforce"
    assert spec.metadata["output_tables"] == ["salesforce.account", "salesforce.opportunity"]
    clear_fivetran_assets()


def test_without_secrets_it_writes_the_module_and_says_why_tables_are_missing(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("FIVETRAN_API_KEY", raising=False)
    monkeypatch.delenv("FIVETRAN_API_SECRET", raising=False)
    result = FivetranWorkflowAuthoringProvider().create_workflow(
        project_root=tmp_path, request=_request(schedule_owner="fivetran")
    )
    source = (tmp_path / result["files"][0]).read_text()
    assert "tables=" not in source
    assert "schedule='fivetran'" in source
    assert any("FIVETRAN_API_KEY is not set" in step for step in result["next_steps"])
    assert (
        "Set secrets: phlo secrets set FIVETRAN_API_KEY and phlo secrets set FIVETRAN_API_SECRET"
        in result["next_steps"]
    )


def test_typed_tables_are_used_as_given(tmp_path):
    result = FivetranWorkflowAuthoringProvider().create_workflow(
        project_root=tmp_path,
        request=_request(tables="salesforce.account\nsalesforce.user", schedule="0 6 * * *"),
    )
    source = (tmp_path / result["files"][0]).read_text()
    assert "'salesforce.user'" in source and "cron='0 6 * * *'" in source


@pytest.mark.parametrize(
    ("values", "match"),
    [
        ({"domain": "CRM"}, "Domain"),
        ({"table_name": "1x"}, "Source name"),
        ({"connection_id": "x'); import os; ('"}, "Connection id"),
        ({"tables": "account"}, "schema.table"),
        ({"schedule_owner": "cron"}, "phlo or fivetran"),
        ({"schedule_owner": "fivetran", "schedule": "0 * * * *"}, "only applies"),
    ],
)
def test_refuses_bad_values(tmp_path, values, match):
    with pytest.raises(ValueError, match=match):
        FivetranWorkflowAuthoringProvider().create_workflow(
            project_root=tmp_path, request=_request(**{"tables": "salesforce.account", **values})
        )


def test_refuses_another_contribution_and_existing_files(tmp_path):
    provider = FivetranWorkflowAuthoringProvider()
    with pytest.raises(ValueError, match="cannot author"):
        provider.create_workflow(
            project_root=tmp_path, request={**_request(), "contribution_id": "files.source"}
        )
    provider.create_workflow(project_root=tmp_path, request=_request(tables="a.b"))
    with pytest.raises(FileExistsError):
        provider.create_workflow(project_root=tmp_path, request=_request(tables="a.b"))
