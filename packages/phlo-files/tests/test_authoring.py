"""The Sources page form writes a files source that loads and validates."""

from __future__ import annotations

import ast

import pytest

from phlo_files.authoring import (
    CONTRIBUTION_ID,
    FilesWorkflowAuthoringProvider,
    get_workflow_authoring_providers,
    get_workflow_wizard_contributions,
)
from phlo_files.plugin import FilesIngestionProvider


def _request(**values):
    return {
        "contribution_id": CONTRIBUTION_ID,
        "values": {"domain": "docs", "table_name": "partner", "location": "inbox", **values},
    }


def test_the_contribution_declares_the_fields_every_source_kind_needs():
    [contribution] = FilesIngestionProvider().get_workflow_wizard_contributions()
    assert contribution.stage == "source"
    names = {field.name for field in contribution.fields}
    assert {"domain", "table_name", "unique_key", "location", "credentials"} <= names
    [spec] = FilesIngestionProvider().get_workflow_authoring_providers()
    assert spec.metadata["contribution_id"] == contribution.id
    assert (
        get_workflow_wizard_contributions()[0].id
        == get_workflow_authoring_providers()[0].metadata["contribution_id"]
    )


def test_writes_a_module_with_values_as_literals(tmp_path):
    result = FilesWorkflowAuthoringProvider().create_workflow(
        project_root=tmp_path,
        request=_request(
            location='sftp://partner@sftp.example.com/out\'"""',
            credentials="password=${PARTNER_PASSWORD}\n\n",
            include="**/*.pdf, **/*.xlsx",
            schedule="0 6 * * *",
        ),
    )
    assert result["files"] == ["workflows/ingestion/docs/partner_files.py"]
    assert result["metadata"] == {"validate": {"workflows": result["files"]}}
    assert "Set secret: phlo secrets set PARTNER_PASSWORD" in result["next_steps"]
    source = (tmp_path / result["files"][0]).read_text()
    call = next(node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Call))
    arguments = {keyword.arg: ast.literal_eval(keyword.value) for keyword in call.keywords}
    assert arguments == {
        "name": "partner",
        "location": 'sftp://partner@sftp.example.com/out\'"""',
        "credentials": {"password": "${PARTNER_PASSWORD}"},
        "include": ["**/*.pdf", "**/*.xlsx"],
        "cron": "0 6 * * *",
    }
    with pytest.raises(FileExistsError):
        FilesWorkflowAuthoringProvider().create_workflow(project_root=tmp_path, request=_request())


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"domain": "Bad Domain"}, "Domain"),
        ({"table_name": "1st"}, "Source name"),
        ({"location": "ftp://host/x"}, "unsupported location scheme"),
        ({"credentials": "password=hunter2"}, "secret reference"),
        ({"credentials": "just-a-line"}, "name="),
    ],
)
def test_refuses_invalid_values_and_literal_credentials(tmp_path, values, message):
    with pytest.raises(Exception, match=message):
        FilesWorkflowAuthoringProvider().create_workflow(
            project_root=tmp_path, request=_request(**values)
        )
    assert not (tmp_path / "workflows").exists()


def test_refuses_another_contribution(tmp_path):
    with pytest.raises(ValueError, match="cannot author"):
        FilesWorkflowAuthoringProvider().create_workflow(
            project_root=tmp_path, request={"contribution_id": "sling.replication-source"}
        )


def test_authored_workflow_passes_shared_validation(tmp_path):
    from phlo.workflow_validation import check_workflow_file

    result = FilesWorkflowAuthoringProvider().create_workflow(
        project_root=tmp_path,
        request=_request(credentials="password=${PARTNER_PASSWORD_FOR_CHECK}"),
    )

    check = check_workflow_file(tmp_path / result["files"][0])

    assert check.valid, check.findings
    assert check.providers == ("files",)
    assert check.asset_keys == ("files_partner", "files_partner_content")
    # The secret and the folder can be added after the files are written.
    assert [finding.severity for finding in check.findings] == ["warning"]
    assert "PARTNER_PASSWORD_FOR_CHECK is not set" in check.findings[0].message
