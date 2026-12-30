"""Characterise discovery failures and safe pipeline file application."""

from types import SimpleNamespace

import pytest

from phlo_api.errors import BackendUnavailableError
from phlo_api.observatory_api import observatory_pipeline_wizard as wizard


def test_discovery_keeps_first_ids_and_partial_loader_results(monkeypatch):
    from phlo.plugins import discovery

    def item(identifier, value):
        return SimpleNamespace(to_browser_dict=lambda: {"id": identifier, "value": value})

    def partial_loader():
        yield item("shared", "registry")
        yield item(None, "empty id")
        raise RuntimeError("provider unavailable after first contributions")

    plugins = {
        "partial": SimpleNamespace(get_pipeline_wizard_contributions=partial_loader),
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
    monkeypatch.setattr(wizard, "PIPELINE_WIZARD_PLUGIN_TYPES", ("broken", "working"))

    def import_module(name):
        if name == "missing":
            raise ImportError(name)
        return SimpleNamespace(
            get_pipeline_wizard_contributions=lambda: [
                item("shared", "duplicate"),
                item("other", "module"),
            ]
        )

    monkeypatch.setattr(wizard.importlib, "import_module", import_module)
    assert wizard.list_pipeline_wizard_contributions() == [
        {"id": "shared", "value": "registry"},
        {"id": None, "value": "empty id"},
        {"id": "other", "value": "module"},
    ]


def test_missing_plugin_module_is_ignored(monkeypatch):
    from phlo.plugins import discovery

    monkeypatch.setattr(discovery, "discover_plugins", lambda **kwargs: None)
    monkeypatch.setattr(
        discovery,
        "get_global_registry",
        lambda: SimpleNamespace(list=lambda kind: ["plugin"], get=lambda *args: SimpleNamespace()),
    )
    monkeypatch.setattr(wizard, "PIPELINE_WIZARD_PLUGIN_TYPES", ("working",))

    def missing(name):
        raise ImportError(name)

    monkeypatch.setattr(wizard.importlib, "import_module", missing)
    assert wizard.list_pipeline_wizard_contributions() == []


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
    monkeypatch.setattr(wizard, "list_pipeline_wizard_contributions", lambda: contributions)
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
    from phlo_api import table_branches

    review = {
        "id": "review",
        "stage": "source",
        "metadata": {"browser_flow": "file-upload", "needs_branches": True},
    }
    monkeypatch.setattr(table_branches, "tables_have_branches", lambda: branches)
    monkeypatch.setattr(wizard, "list_pipeline_wizard_contributions", lambda: [review])
    monkeypatch.setattr(wizard, "_authoring_providers_by_contribution", dict)
    assert [kind["id"] for kind in wizard.list_source_kinds()] == (["review"] if branches else [])
    if not branches:
        with pytest.raises(BackendUnavailableError, match="have no branches"):
            wizard.file_upload_source_kind()


def test_a_kind_says_which_page_of_its_package_goes_on_with_it(monkeypatch):
    contributions = [
        _contribution(
            "maps",
            metadata={"browser_flow": "page", "page": "/maps/new", "next": "You draw an area."},
        ),
        _contribution("lost", metadata={"browser_flow": "page"}),
    ]
    monkeypatch.setattr(wizard, "list_pipeline_wizard_contributions", lambda: contributions)
    monkeypatch.setattr(wizard, "_authoring_providers_by_contribution", dict)
    assert [(kind["id"], kind["page"], kind["next"]) for kind in wizard.list_source_kinds()] == [
        ("maps", "/maps/new", "You draw an area.")
    ]


def test_source_kinds_are_empty_without_ingestion_packages(monkeypatch):
    monkeypatch.setattr(wizard, "list_pipeline_wizard_contributions", list)
    monkeypatch.setattr(wizard, "_authoring_providers_by_contribution", dict)
    assert wizard.list_source_kinds() == []
    with pytest.raises(BackendUnavailableError, match="No installed ingestion package"):
        wizard.file_upload_source_kind()


def test_authoring_providers_map_every_declared_contribution(monkeypatch):
    from phlo.application import discovery
    from phlo.capabilities.registry import clear_capabilities, register_capability
    from phlo.capabilities.specs import PipelineAuthoringSpec

    monkeypatch.setattr(discovery, "discover_capabilities", lambda: None)
    clear_capabilities("pipeline_authoring")
    try:
        for name, metadata in (
            ("one", {"contribution_ids": ["a", "b"]}),
            ("two", {"contribution_id": "c"}),
            ("three", {"contribution_id": "a"}),
            ("four", {}),
        ):
            register_capability(
                "pipeline_authoring",
                PipelineAuthoringSpec(name=name, provider=SimpleNamespace(), metadata=metadata),
            )
        assert wizard._authoring_providers_by_contribution() == {
            "a": "one",
            "b": "one",
            "c": "two",
        }
    finally:
        clear_capabilities("pipeline_authoring")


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
