"""The orchestrator_read_model capability family: registration and the base adapter."""

from __future__ import annotations

from phlo.capabilities import OrchestratorReadModelSpec
from phlo.capabilities.orchestrator_reads import ALL_FEATURES, FEATURE_LAUNCH
from phlo.capabilities.registry import (
    clear_capabilities,
    get_capability_registry,
    register_capability,
)


def test_a_read_model_registers_under_its_orchestrator_name() -> None:
    class Model:
        features = frozenset({FEATURE_LAUNCH})

    clear_capabilities("orchestrator_read_model")
    try:
        register_capability(
            "orchestrator_read_model",
            OrchestratorReadModelSpec(name="example", provider=Model()),
        )
        [spec] = get_capability_registry().list("orchestrator_read_model")
        assert spec.name == "example"
        assert spec.provider.features <= ALL_FEATURES
    finally:
        clear_capabilities("orchestrator_read_model")


def test_adapters_promise_no_ref_tag_contract_by_default() -> None:
    from phlo.plugins.base import PluginMetadata
    from phlo.plugins.base.orchestrator import OrchestratorAdapterPlugin

    class Adapter(OrchestratorAdapterPlugin):
        @property
        def metadata(self) -> PluginMetadata:
            return PluginMetadata(name="example", version="0.1.0")

        def build_definitions(self, *, assets, checks, resources):
            return None

    adapter = Adapter()
    assert adapter.run_ref_tag_services() == frozenset()
    assert adapter.code_location() == "example"
