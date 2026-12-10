"""Plugin classes that make phlo-fivetran an ingestion provider named ``fivetran``.

``FivetranIngestionProvider`` gives ``phlo.ingest.fivetran`` its decorator and
the Sources page its Fivetran form; ``FivetranAssetProvider`` hands the
declared connections to the orchestrator. Both are found through phlo's plugin
entry points, so nothing in phlo names Fivetran.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from phlo.capabilities import WorkflowWizardContribution
from phlo.capabilities.specs import AssetCheckSpec, AssetSpec, WorkflowAuthoringSpec
from phlo.capabilities.support import IngestionSupport
from phlo.plugins.base import (
    AssetProviderPlugin,
    IngestionProviderPlugin,
    IngestionWorkflow,
    PluginMetadata,
    WorkflowFinding,
)

_METADATA = PluginMetadata(
    name="fivetran",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Fivetran connections as phlo ingestion assets: start or record syncs",
)


class FivetranIngestionProvider(IngestionProviderPlugin):
    """The ``fivetran`` ingestion provider behind ``@phlo.ingest.fivetran``."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return static plugin metadata."""
        return _METADATA

    @property
    def ingestion_support(self) -> IngestionSupport:
        """Fivetran writes rows to its destination itself, so phlo never sees them."""
        from phlo_fivetran.decorator import FIVETRAN_INGESTION_SUPPORT

        return FIVETRAN_INGESTION_SUPPORT

    def get_decorator(self) -> Callable:
        """Return the ``fivetran`` decorator."""
        from phlo_fivetran.decorator import fivetran

        return fivetran

    def get_asset_retriever(self) -> Callable[[], list[Any]]:
        """Return the callable that lists registered Fivetran assets."""
        from phlo_fivetran.decorator import get_fivetran_assets

        return get_fivetran_assets

    def check_workflow(self, workflow: IngestionWorkflow) -> Iterable[WorkflowFinding]:
        """Warn about Fivetran secrets a workflow needs that are not set."""
        from phlo_fivetran.workflow_checks import check_fivetran_workflow

        return check_fivetran_workflow(workflow)

    def get_workflow_wizard_contributions(self) -> list[WorkflowWizardContribution]:
        """Return the Sources page form for a Fivetran connection."""
        from phlo_fivetran.authoring import get_workflow_wizard_contributions

        return get_workflow_wizard_contributions()

    def get_workflow_authoring_providers(self) -> list[WorkflowAuthoringSpec]:
        """Return the provider that writes Fivetran workflows."""
        from phlo_fivetran.authoring import get_workflow_authoring_providers

        return get_workflow_authoring_providers()


class FivetranAssetProvider(AssetProviderPlugin):
    """Hand every declared Fivetran connection to the orchestrator."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return static plugin metadata."""
        return _METADATA

    def get_assets(self) -> Iterable[AssetSpec]:
        """Return one asset per declared connection."""
        from phlo_fivetran.decorator import get_fivetran_assets

        return get_fivetran_assets()

    def get_checks(self) -> Iterable[AssetCheckSpec]:
        """Return no checks; a failed sync fails the asset itself."""
        return []

    def clear_registries(self) -> None:
        """Forget registered Fivetran assets."""
        from phlo_fivetran.decorator import clear_fivetran_assets

        clear_fivetran_assets()
