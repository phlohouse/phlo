"""Plugin classes that make phlo-files an ingestion provider named ``files``.

``FilesIngestionProvider`` gives ``phlo.ingest.files`` its decorator;
``FilesAssetProvider`` hands the assets those declarations registered to the
orchestrator. Both are found through phlo's plugin entry points.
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
    name="files",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Files as a source: catalogue files, extract their text and rows, watch for changes",
)


class FilesIngestionProvider(IngestionProviderPlugin):
    """The ``files`` ingestion provider behind ``@phlo.ingest.files``."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return static plugin metadata."""
        return _METADATA

    @property
    def ingestion_support(self) -> IngestionSupport:
        """Files are parsed in Python and loaded as rows, so row policies apply in flight."""
        return IngestionSupport(policy_application="in_flight")

    def get_decorator(self) -> Callable:
        """Return the ``files`` decorator."""
        from phlo_files.decorator import files

        return files

    def check_workflow(self, workflow: IngestionWorkflow) -> Iterable[WorkflowFinding]:
        """Warn about missing secrets or folders a files source needs."""
        from phlo_files.workflow_checks import check_files_workflow

        return check_files_workflow(workflow)

    def get_asset_retriever(self) -> Callable[[], list[Any]]:
        """Return the callable that lists registered file assets."""
        from phlo_files.decorator import get_file_assets

        return get_file_assets

    def get_workflow_wizard_contributions(self) -> list[WorkflowWizardContribution]:
        """Return the Sources page form for a files source."""
        from phlo_files.authoring import get_workflow_wizard_contributions

        return get_workflow_wizard_contributions()

    def get_workflow_authoring_providers(self) -> list[WorkflowAuthoringSpec]:
        """Return the provider that writes files sources."""
        from phlo_files.authoring import get_workflow_authoring_providers

        return get_workflow_authoring_providers()


class FilesAssetProvider(AssetProviderPlugin):
    """Hand every registered files asset to the orchestrator."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return static plugin metadata."""
        return _METADATA

    def get_assets(self) -> Iterable[AssetSpec]:
        """Return the catalogue and content assets of every declared source."""
        from phlo_files.decorator import get_file_assets

        return get_file_assets()

    def get_checks(self) -> Iterable[AssetCheckSpec]:
        """Return no standalone checks; checks attach to the assets."""
        return []

    def clear_registries(self) -> None:
        """Forget registered file assets."""
        from phlo_files.decorator import clear_file_assets

        clear_file_assets()
