"""Characterise discovery failures and safe workflow file application."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from phlo.capabilities import WorkflowFilePreview

from phlo_api.errors import BackendUnavailableError
from phlo_api.observatory_api import observatory_workflow_wizard as wizard


@pytest.mark.parametrize("policy", ["fail-on-conflict", "skip-if-exists"])
@pytest.mark.parametrize("verify_only", [False, True])
@pytest.mark.parametrize(
    "state", ["missing", "matching", "different", "binary", "directory", "symlink"]
)
def test_apply_file_preserves_existing_destinations(tmp_path, policy, verify_only, state):
    workflows = tmp_path / "workflows"
    workflows.mkdir()
    target = workflows / "asset.py"
    sentinel = tmp_path / "outside.py"
    sentinel.write_text("outside", encoding="utf-8")
    if state == "matching":
        target.write_text("generated", encoding="utf-8")
    elif state == "different":
        target.write_text("original", encoding="utf-8")
    elif state == "binary":
        target.write_bytes(b"\xff\xfe")
    elif state == "directory":
        target.mkdir()
    elif state == "symlink":
        target.symlink_to(sentinel)
    preview = WorkflowFilePreview(path="workflows/asset.py", content="generated")
    if state == "matching":
        assert (
            wizard._apply_workflow_file(
                tmp_path, preview, conflict_policy=policy, verify_only=verify_only
            )
            == "matching"
        )
    elif state == "missing" and not verify_only:
        assert wizard._apply_workflow_file(tmp_path, preview, conflict_policy=policy) == "written"
        assert target.read_text(encoding="utf-8") == "generated"
    elif policy == "skip-if-exists" and not verify_only:
        assert wizard._apply_workflow_file(tmp_path, preview, conflict_policy=policy) == "skipped"
    else:
        with pytest.raises(HTTPException) as caught:
            wizard._apply_workflow_file(
                tmp_path, preview, conflict_policy=policy, verify_only=verify_only
            )
        assert caught.value.status_code == 409
        assert caught.value.detail == (
            "Applied workflow files changed after completion."
            if verify_only
            else "File conflicts: workflows/asset.py"
        )
    assert sentinel.read_text(encoding="utf-8") == "outside"
    if state == "missing" and verify_only:
        assert not target.exists()
    elif state == "different":
        assert target.read_text(encoding="utf-8") == "original"
    elif state == "binary":
        assert target.read_bytes() == b"\xff\xfe"
    elif state == "directory":
        assert target.is_dir()
    elif state == "symlink":
        assert target.is_symlink()


def test_discovery_keeps_first_ids_and_partial_loader_results(monkeypatch):
    from phlo.plugins import discovery

    def item(identifier, value):
        return SimpleNamespace(to_browser_dict=lambda: {"id": identifier, "value": value})

    def partial_loader():
        yield item("shared", "registry")
        yield item(None, "empty id")
        raise RuntimeError("provider unavailable after first contributions")

    plugins = {
        "partial": SimpleNamespace(get_workflow_wizard_contributions=partial_loader),
        "module": SimpleNamespace(),
        "absent": None,
    }
    registry = SimpleNamespace(
        list=lambda kind: list(plugins), get=lambda kind, name: plugins[name]
    )
    monkeypatch.setattr(discovery, "get_global_registry", lambda: registry)

    def discover(*, plugin_type, auto_register):
        assert auto_register
        if plugin_type == "broken":
            raise RuntimeError("discovery failed")

    monkeypatch.setattr(discovery, "discover_plugins", discover)
    monkeypatch.setattr(wizard, "WORKFLOW_WIZARD_PLUGIN_TYPES", ("broken", "working"))

    def import_module(name):
        if name == "missing":
            raise ImportError(name)
        return SimpleNamespace(
            get_workflow_wizard_contributions=lambda: [
                item("shared", "duplicate"),
                item("other", "module"),
            ]
        )

    monkeypatch.setattr(wizard.importlib, "import_module", import_module)
    assert wizard.list_workflow_wizard_contributions() == [
        {"id": "shared", "value": "registry"},
        {"id": None, "value": "empty id"},
        {"id": "other", "value": "module"},
    ]


def test_workflow_apply_is_rejected_before_reading_or_mutating_on_unsupported_platform(
    tmp_path, monkeypatch
):
    from phlo_api import errors

    request = wizard.ObservatoryWorkflowActionRequest(action_id="action", proposal_id="proposal")

    def must_not_load(*args, **kwargs):
        raise AssertionError("unsupported workflow apply must stop before proposal access")

    monkeypatch.setattr(wizard.os, "name", "nt")
    monkeypatch.setattr(wizard, "_load_verified_workflow_proposal", must_not_load)
    with pytest.raises(errors.UnsupportedCapabilityError) as caught:
        wizard.apply_workflow_action(tmp_path, request, "operator")

    assert caught.value.status_code == 501
    assert caught.value.code == "unsupported_capability"
    assert "Linux or WSL 2" in caught.value.message
    assert list(tmp_path.iterdir()) == []


def test_missing_plugin_module_is_ignored(monkeypatch):
    from phlo.plugins import discovery

    monkeypatch.setattr(discovery, "discover_plugins", lambda **kwargs: None)
    monkeypatch.setattr(
        discovery,
        "get_global_registry",
        lambda: SimpleNamespace(list=lambda kind: ["plugin"], get=lambda *args: SimpleNamespace()),
    )
    monkeypatch.setattr(wizard, "WORKFLOW_WIZARD_PLUGIN_TYPES", ("working",))

    def missing(name):
        raise ImportError(name)

    monkeypatch.setattr(wizard.importlib, "import_module", missing)
    assert wizard.list_workflow_wizard_contributions() == []


def _field(name):
    return {
        "name": name,
        "label": name,
        "field_type": "text",
        "required": True,
        "description": None,
        "default": None,
        "options": [],
        "secret": False,
    }


def _contribution(identifier, *, stage="source", fields=(), metadata=None):
    return {
        "id": identifier,
        "package": f"pkg-{identifier}",
        "stage": stage,
        "label": identifier.title(),
        "description": f"{identifier} source",
        "fields": [_field(name) for name in fields],
        "metadata": metadata or {},
    }


def test_source_kinds_come_only_from_installed_contributions(monkeypatch):
    target = ("domain", "table_name", "unique_key")
    contributions = [
        _contribution("authored", fields=(*target, "extra")),
        _contribution("upload", metadata={"browser_flow": "file-upload"}),
        _contribution("unauthored", fields=target),
        _contribution("no-target", fields=("domain",)),
        _contribution("transform", stage="transform", fields=target),
        _contribution("unknown-flow", fields=target, metadata={"browser_flow": "wizard"}),
    ]
    monkeypatch.setattr(wizard, "list_workflow_wizard_contributions", lambda: contributions)
    monkeypatch.setattr(
        wizard,
        "_authoring_providers_by_contribution",
        lambda: {"authored": "alpha", "no-target": "alpha", "unknown-flow": "alpha"},
    )

    kinds = wizard.list_source_kinds()

    assert [(kind["id"], kind["flow"], kind["provider"]) for kind in kinds] == [
        ("upload", "file-upload", None),
        ("authored", "fields", "alpha"),
    ]
    assert [field["name"] for field in kinds[1]["fields"]] == [*target, "extra"]


@pytest.mark.parametrize("branches", [True, False])
def test_a_kind_that_loads_onto_a_branch_needs_tables_with_branches(monkeypatch, branches):
    from phlo_api.api import v1_branch_workflows

    review = {
        "id": "review",
        "stage": "source",
        "metadata": {"browser_flow": "file-upload", "needs_branches": True},
    }
    monkeypatch.setattr(v1_branch_workflows, "tables_have_branches", lambda: branches)
    monkeypatch.setattr(wizard, "list_workflow_wizard_contributions", lambda: [review])
    monkeypatch.setattr(wizard, "_authoring_providers_by_contribution", dict)
    assert [kind["id"] for kind in wizard.list_source_kinds()] == (["review"] if branches else [])
    if not branches:
        with pytest.raises(BackendUnavailableError, match="have no branches"):
            wizard.file_upload_source_kind()


def test_source_kinds_are_empty_without_ingestion_packages(monkeypatch):
    monkeypatch.setattr(wizard, "list_workflow_wizard_contributions", list)
    monkeypatch.setattr(wizard, "_authoring_providers_by_contribution", dict)
    assert wizard.list_source_kinds() == []
    with pytest.raises(BackendUnavailableError, match="No installed ingestion package"):
        wizard.file_upload_source_kind()


def test_authoring_providers_map_every_declared_contribution(monkeypatch):
    from phlo.application import discovery
    from phlo.capabilities.registry import clear_capabilities, register_capability
    from phlo.capabilities.specs import WorkflowAuthoringSpec

    monkeypatch.setattr(discovery, "discover_capabilities", lambda: None)
    clear_capabilities("workflow_authoring")
    try:
        for name, metadata in (
            ("one", {"contribution_ids": ["a", "b"]}),
            ("two", {"contribution_id": "c"}),
            ("three", {"contribution_id": "a"}),
            ("four", {}),
        ):
            register_capability(
                "workflow_authoring",
                WorkflowAuthoringSpec(name=name, provider=SimpleNamespace(), metadata=metadata),
            )
        assert wizard._authoring_providers_by_contribution() == {
            "a": "one",
            "b": "one",
            "c": "two",
        }
    finally:
        clear_capabilities("workflow_authoring")


def test_file_upload_source_is_any_package_with_an_upload_flow_and_writer(monkeypatch) -> None:
    kinds = [
        {"id": "x.fields", "flow": "fields", "provider": "x"},
        {"id": "y.upload", "flow": "file-upload", "provider": None},
        {"id": "z.upload", "flow": "file-upload", "provider": "z"},
    ]
    monkeypatch.setattr(wizard, "list_source_kinds", lambda: kinds)
    assert wizard.file_upload_source_kind() == kinds[2]

    monkeypatch.setattr(wizard, "list_source_kinds", lambda: kinds[:2])
    with pytest.raises(BackendUnavailableError):
        wizard.file_upload_source_kind()


def test_render_dbt_helpers_reject_sql_injection() -> None:
    assert "user_id as id" in wizard._render_dbt_rename_columns("raw.users", ["user_id:id"])
    assert "cast(amount as decimal(10, 2)) as amount" in wizard._render_dbt_cast_columns(
        "raw.orders", ["amount:decimal(10, 2)"]
    )
    assert "where status = 'active'" in wizard._render_dbt_filter_rows(
        "raw.orders", "status = 'active'"
    )

    with pytest.raises(ValueError, match="Invalid SQL identifier"):
        wizard._render_dbt_rename_columns("raw.users", ["id; drop table users --:id"])
    with pytest.raises(ValueError, match="Invalid SQL type"):
        wizard._render_dbt_cast_columns("raw.orders", ["amount:int; drop table orders"])
    with pytest.raises(ValueError, match="Unsafe SQL expression"):
        wizard._render_dbt_filter_rows("raw.orders", "1 = 1; drop table orders --")
    with pytest.raises(ValueError, match="Invalid SQL identifier"):
        wizard._render_dbt_deduplicate("raw.orders", "id; --", "updated_at")
    with pytest.raises(ValueError, match="Unsafe SQL expression"):
        wizard._render_dbt_aggregate("raw.orders", "region", ["total:sum(amount); --"])
