"""WAP launch location defaults and the report-following wait shared by orchestrators."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from phlo.orchestrators.wap import context
from phlo.orchestrators.wap.wait import RunEnded, wait_for_wap_outcome


def _wap(location):
    return SimpleNamespace(repository_location_name=location, strategy="branch")


def test_configured_location_wins(monkeypatch):
    monkeypatch.setattr(context, "load_wap_config", lambda: _wap("warehouse-code"))
    assert context.wap_location() == "warehouse-code"


def test_unset_location_is_the_active_orchestrators(monkeypatch):
    monkeypatch.setattr(context, "load_wap_config", lambda: _wap(None))
    monkeypatch.setattr(context, "_orchestrator_code_location", lambda: "airflow")
    targets = {"sandbox": SimpleNamespace(dagster_location="airflow", nessie_ref="main")}
    monkeypatch.setattr(context, "get_environment_targets", lambda: targets)
    monkeypatch.setattr(context, "get_default_environment", lambda: "sandbox")
    assert context.select_wap_target() == ("sandbox", targets["sandbox"])


def test_the_dagster_default_gives_way_to_the_active_orchestrator(monkeypatch):
    from phlo.config_schema import WapConfig

    monkeypatch.setattr(context, "_orchestrator_code_location", lambda: "airflow")
    assert context.wap_location(WapConfig(enabled=True)) == "airflow"
    explicit = WapConfig(
        enabled=True, repository_location_name="phlo_dagster.framework.definitions"
    )
    assert context.wap_location(explicit) == "phlo_dagster.framework.definitions"


def test_a_registered_orchestrator_is_read_without_discovering_again(monkeypatch):
    """Discovery would rebuild capability providers mid-promotion (catalogue identity)."""
    from phlo.plugins.discovery.registry import get_global_registry

    adapter = SimpleNamespace(code_location=lambda: "airflow")
    registry = get_global_registry()
    monkeypatch.setattr(registry, "get", lambda kind, name: adapter)
    monkeypatch.setattr("phlo.orchestrators.selection.active_orchestrator_name", lambda: "airflow")
    monkeypatch.setattr(
        "phlo.application.discovery.discover_capabilities",
        lambda **kw: pytest.fail("discovered again"),
    )
    assert context._orchestrator_code_location() == "airflow"


@pytest.mark.parametrize("discovered", [False, True])
def test_an_unregistered_orchestrator_is_discovered_without_building_assets_on_the_host(
    monkeypatch, discovered
):
    """The host CLI has not built assets; building them needs every engine installed there."""
    from phlo.application import discovery
    from phlo.plugins.discovery.registry import get_global_registry

    adapter = SimpleNamespace(code_location=lambda: "dagster")
    found: dict[str, object] = {}
    registry = get_global_registry()
    monkeypatch.setattr(registry, "get", lambda kind, name: found.get(name))
    monkeypatch.setattr("phlo.orchestrators.selection.active_orchestrator_name", lambda: "dagster")
    monkeypatch.setattr(discovery, "_last_discovery", ((), 0) if discovered else None)
    calls: list[str] = []

    def everything(**kwargs):
        calls.append("capabilities")
        found["dagster"] = adapter

    def orchestrators(plugin_type=None, auto_register=True, **kwargs):
        calls.append(plugin_type)
        found["dagster"] = adapter
        return {}

    monkeypatch.setattr(discovery, "discover_capabilities", everything)
    monkeypatch.setattr("phlo.plugins.discovery._plugin_loading.discover_plugins", orchestrators)

    assert context._orchestrator_code_location() == "dagster"
    assert calls == (["capabilities"] if discovered else ["orchestrator"])


def test_no_known_location_refuses_the_launch(monkeypatch):

    monkeypatch.setattr(context, "load_wap_config", lambda: _wap(None))
    monkeypatch.setattr(context, "_orchestrator_code_location", lambda: None)
    monkeypatch.setattr(
        context,
        "get_environment_targets",
        lambda: {"sandbox": SimpleNamespace(dagster_location="airflow", nessie_ref="main")},
    )
    monkeypatch.setattr(context, "get_default_environment", lambda: "sandbox")
    with pytest.raises(ValueError, match="cross-location"):
        context.select_wap_target()


@pytest.mark.parametrize(
    ("report", "ended", "published", "reason"),
    [
        ({"status": "promoted", "target_hash_after": "abc"}, None, True, "published"),
        (
            {"status": "promotion_blocked", "failure_reason": "approval_required"},
            None,
            False,
            "approval_required",
        ),
        (
            {"status": "launched"},
            RunEnded("airflow_run_failed", "failed"),
            False,
            "airflow_run_failed",
        ),
        ({"status": "launched"}, None, False, "wait_timeout"),
    ],
)
def test_wait_settles_on_the_report_or_the_orchestrator(
    monkeypatch, tmp_path, report, ended, published, reason
):
    from phlo.wap_evidence import WapEvidence

    monkeypatch.setattr(WapEvidence, "read_report", lambda self, logical: report)
    outcome = wait_for_wap_outcome(
        logical_run_id="airflow-1",
        run_id="airflow-batch-1",
        timeout_seconds=0,
        run_ended=lambda: ended,
        project_root=tmp_path,
        sleep=lambda seconds: None,
    )
    assert (outcome.published, outcome.reason_code) == (published, reason)


def test_a_second_discovery_keeps_the_providers_the_first_registered(monkeypatch):
    """Promotion compares a run's catalogue by identity, so discovery must not rebuild it."""
    from phlo.application import discovery
    from phlo.plugins.discovery.registry import get_global_registry

    runs: list[int] = []
    registry = get_global_registry()

    def discover(authentication):
        runs.append(1)
        # Discovery registers plugins, which moves the plugin registry's version.
        registry._version += 1
        return []

    monkeypatch.setattr(discovery, "_last_discovery", None)
    monkeypatch.setattr(discovery, "_discover_capabilities", discover)
    monkeypatch.setattr(registry, "_version", registry._version)
    discovery.discover_capabilities()
    discovery.discover_capabilities()
    assert runs == [1]


class _Nessie:
    pass


class _OtherCatalog:
    pass


@pytest.mark.parametrize(("loaded", "accepted"), [(_Nessie(), True), (_OtherCatalog(), False)])
def test_a_rebuilt_catalogue_still_matches_but_another_provider_does_not(
    monkeypatch, loaded, accepted
):
    launch_context = {"location": "loc", "environment": "dev"}
    # Discovery ran again since promotion loaded its catalogue: a new instance.
    monkeypatch.setattr(
        context, "resolve_capability", lambda kind: SimpleNamespace(provider=_Nessie())
    )
    monkeypatch.setattr(
        context,
        "resolve_wap_context",
        lambda environment, resolution: SimpleNamespace(to_dict=lambda: launch_context),
    )
    run = SimpleNamespace(tags={}, location="loc", asset_selection=None)
    binding = {"context": launch_context}

    if accepted:
        context.validate_wap_context(run, binding, loaded)
    else:
        with pytest.raises(ValueError, match="process catalogue"):
            context.validate_wap_context(run, binding, loaded)
